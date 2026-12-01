"""Regional groundwater model challenger; prediction domain never expands.

Existing V3 corridor targets are retained verbatim for a same-row test. Public
statewide historical records provide nearby, same-district training examples.
Spatial holdout excludes each entire target watershed and nearby regional wells.
No 2024/25 holdout labels participate in candidate selection.
"""
from pathlib import Path
import json, math, sys, hashlib
import joblib
import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds
from rasterio.warp import transform
from shapely.geometry import Point
from sklearn.ensemble import RandomForestClassifier, ExtraTreesClassifier, HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, confusion_matrix
from threadpoolctl import threadpool_limits
import build_model_stress as b
from source_dates import parse_nwdp_dates

ROOT=Path(__file__).resolve().parent; OUT=ROOT/'regional_v4'; BOUNDS=(77.02,12.4,77.88,13.25)
CLASSES=b.CLASSES; TARGET=pd.Timestamp('2026-11-29'); POLY,SCORES=b.geom()
DISTRICTS={'bengaluruurban','bengalururural','bangaloreurban','bangalorerural','ramanagara','ramanagaram','bengalurusouth'}

def read_observations():
    frames=[]; audits=[]
    for file in ('kgwa_1971_2020.csv','kgwa_2021_2025.csv','cgwb_1991_2020.csv','cgwb_2021_2025.csv'):
        raw=pd.read_csv(ROOT/'raw'/file,low_memory=False,dtype=str);raw.columns=[' '.join(x.split()) for x in raw.columns];raw['lat']=pd.to_numeric(raw.Latitude,errors='coerce');raw['lon']=pd.to_numeric(raw.Longitude,errors='coerce');district=raw.District.str.lower().str.replace(r'[^a-z]','',regex=True)
        mask=raw.lat.between(BOUNDS[1],BOUNDS[3])&raw.lon.between(BOUNDS[0],BOUNDS[2])&district.isin(DISTRICTS);d=raw[mask].copy()
        d['zone']=[b.locate(a,c) for a,c in zip(d.lat,d.lon)];d=d[d.zone.isna()].copy()
        if file.startswith('kgwa'):
            d['sensor']='kgwa_regional:'+d['Station Code'].str.strip().str.zfill(6)+':'+d.lat.round(5).astype(str)+':'+d.lon.round(5).astype(str);d['date']=parse_nwdp_dates(d['Monitoring Date']);d['depth']=pd.to_numeric(d['Ground Water Level'],errors='coerce');d['network']='KGWA manual'
        else:
            d['sensor']='cgwb_regional:'+d.Station.str.lower().str.replace(r'[^a-z0-9]','',regex=True)+':'+d.lat.round(5).astype(str)+':'+d.lon.round(5).astype(str);d['date']=parse_nwdp_dates(d['Data Acquisition Time']);d['depth']=pd.to_numeric(d['Groundwater Level Quarterly Manual (meter)'],errors='coerce');d['network']='CGWB quarterly'
        d=d[d.date.notna()&d.depth.between(.1,200)&d.date.lt('2026')].copy();d['date']=d.date.dt.normalize();audits.append(dict(file=file,raw_rows=len(raw),regional_filtered_rows=len(d),regional_stations=d.sensor.nunique()));frames.append(d[['sensor','network','District','lat','lon','date','depth']])
    d=pd.concat(frames,ignore_index=True);conflict=d.groupby(['sensor','date']).depth.transform('nunique').gt(1);d=d[~conflict].drop_duplicates(['sensor','date']);d['month']=d.date.dt.to_period('M').dt.to_timestamp();d=d.groupby(['sensor','network','month'],as_index=False).agg(lat=('lat','median'),lon=('lon','median'),depth=('depth','median'),district=('District','first'))
    d['season']=d.month.map(b.t.season_group);rows=[]
    for (_,season),g in d.groupby(['sensor','season']):
        g=g.sort_values('month')
        for a in g.itertuples():
            if a.month.year<2006:continue
            ref=g[(g.month.dt.year<a.month.year)&(g.month<a.month)]
            if len(ref)<5 or ref.month.dt.year.nunique()<2:continue
            p75,p90=ref.depth.quantile([.75,.90]);
            if p90-p75<.02:continue
            rows.append(dict(sensor=a.sensor,watershed_id='outside_training_region',date=a.month,lat=a.lat,lon=a.lon,label=b.classify(a.depth,p75,p90),reference_n=len(ref),relative_depth_index=float(np.clip(.75+.15*(a.depth-p75)/(p90-p75),0,1.25)),district=a.district,network=a.network))
    return pd.DataFrame(rows),audits

class Features:
    def __init__(self):
        raw=pd.read_csv(OUT/'regional_chirps_monthly.csv',parse_dates=['date']);g=raw.pivot(index='date',columns=['grid_lat','grid_lon'],values='rainfall_mm').sort_index();g=g.reindex(pd.date_range(g.index.min(),g.index.max(),freq='MS'));self.grid=g;self.cells=np.array(g.columns.to_list());self.static_cache={}
        self.climate={}
        for n in (1,3,6,12):
            total=g.rolling(n,min_periods=n).sum();ref=total.loc['2006':'2020'].groupby(total.loc['2006':'2020'].index.month).median();self.climate[n]=(total,total/ref.reindex(total.index.month).set_axis(total.index))
        self.dem={k:rasterio.open(OUT/f'dem_n{k}.tif') for k in (12,13) if (OUT/f'dem_n{k}.tif').exists()}; self.land=rasterio.open(OUT/'worldcover_2021.tif') if (OUT/'worldcover_2021.tif').exists() else None
        self.soil={p:rasterio.open(OUT/f'soil_{p}_5_15cm.tif') for p in ('sand','clay') if (OUT/f'soil_{p}_5_15cm.tif').exists()}
        self.columns=['lat','lon','sin_month','cos_month']+[f'rain{n}_{s}' for n in (1,3,6,12) for s in ('mm','ratio')]
        if len(self.dem)==2:self.columns+=['elevation_m','terrain_relief_m','terrain_sd_m']
        if self.land:self.columns+=['built_fraction','crop_fraction','tree_fraction','water_fraction','vegetation_fraction']
        self.columns += [p+'_gkg' for p in self.soil]
    def static(self,lat,lon):
        key=(round(lat,5),round(lon,5))
        if key in self.static_cache:return self.static_cache[key]
        a={};d=self.dem.get(int(lat));delta=.009
        if d is not None and len(self.dem)==2:
            w=from_bounds(lon-delta,lat-delta,lon+delta,lat+delta,d.transform);v=d.read(1,window=w,masked=True,boundless=True);vals=v.compressed();a.update(elevation_m=float(next(d.sample([(lon,lat)]))[0]),terrain_relief_m=float(np.ptp(vals)) if len(vals) else np.nan,terrain_sd_m=float(np.std(vals)) if len(vals) else np.nan)
        if self.land:
            d=self.land;w=from_bounds(lon-delta,lat-delta,lon+delta,lat+delta,d.transform);v=d.read(1,window=w,masked=True,boundless=True).compressed();v=v[v>0]
            for name,types in [('built_fraction',[50]),('crop_fraction',[40]),('tree_fraction',[10]),('water_fraction',[80,90]),('vegetation_fraction',[10,20,30])]:a[name]=float(np.isin(v,types).mean()) if len(v) else np.nan
        for p,d in self.soil.items():
            xs,ys=transform('EPSG:4326',d.crs,[lon],[lat]);v=next(d.sample([(xs[0],ys[0])],masked=True))[0];a[p+'_gkg']=float(v) if not np.ma.is_masked(v) and 0<=v<=1000 else np.nan
        self.static_cache[key]=a;return a
    def at(self,lat,lon,month):
        j=np.argmin((self.cells[:,0]-lat)**2+(self.cells[:,1]-lon)**2*.95);cell=tuple(self.cells[j]);cutoff=month.to_period('M').start_time-pd.DateOffset(months=1)
        if cutoff not in self.grid.index:return None
        x=dict(lat=lat,lon=lon,sin_month=np.sin(month.month*2*np.pi/12),cos_month=np.cos(month.month*2*np.pi/12))
        for n,(m,r) in self.climate.items():x[f'rain{n}_mm']=m.at[cutoff,cell];x[f'rain{n}_ratio']=r.at[cutoff,cell]
        x.update(self.static(lat,lon));return x if all(k in x and np.isfinite(x[k]) for k in self.columns) else None

def enrich(d,f):
    rows=[]
    for a in d.itertuples(index=False):
        x=f.at(a.lat,a.lon,a.date)
        if x is not None:rows.append(dict(x,sensor=a.sensor,watershed_id=a.watershed_id,date=a.date,label=a.label,relative_depth_index=a.relative_depth_index,reference_n=a.reference_n))
    return pd.DataFrame(rows)

def fit(name,d,cols):
    w=1/d.groupby('sensor').sensor.transform('size');w=w/w.mean()
    classw=d.label.map(1/d.label.value_counts());w_bal=w*classw;w_bal=w_bal/w_bal.mean()
    if name=='logistic':m=make_pipeline(StandardScaler(),LogisticRegression(C=.15,max_iter=1500,class_weight='balanced',random_state=42));m.fit(d[cols],d.label,logisticregression__sample_weight=w)
    elif name=='forest':m=RandomForestClassifier(n_estimators=100,max_depth=8,min_samples_leaf=12,class_weight='balanced_subsample',random_state=42,n_jobs=2);m.fit(d[cols],d.label,sample_weight=w)
    elif name=='extra_trees':m=ExtraTreesClassifier(n_estimators=100,max_depth=8,min_samples_leaf=12,class_weight='balanced',random_state=42,n_jobs=2);m.fit(d[cols],d.label,sample_weight=w)
    elif name=='gradient_boost':m=HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=15,min_samples_leaf=25,l2_regularization=3,random_state=42);m.fit(d[cols],d.label,sample_weight=w_bal)
    elif name=='depth_index_regression':m=HistGradientBoostingRegressor(max_iter=100,max_leaf_nodes=15,min_samples_leaf=25,l2_regularization=3,loss='absolute_error',random_state=42);m.fit(d[cols],d.relative_depth_index,sample_weight=w_bal)
    else:raise ValueError(name)
    return m

def predict(name,m,d,cols):
    if name=='depth_index_regression':
        q=m.predict(d[cols]);p=np.array([b.classify(v,.75,.90) for v in q]);return p,q
    return m.predict(d[cols]),None

def metric(y,p):return dict(n=len(y),accuracy=float(accuracy_score(y,p)),macro_f1=float(f1_score(y,p,labels=CLASSES,average='macro',zero_division=0)),balanced_accuracy=float(balanced_accuracy_score(y,p)),confusion_matrix=confusion_matrix(y,p,labels=CLASSES).tolist())

def folds(d,hold,cutoff,name,cols):
    out=[]
    for wid,g in hold.groupby('watershed_id'):
        # Exclude target watershed and nearby external sites within ~5 km of
        # its boundary, not just the individual target station.
        poly=POLY[wid].buffer(.045);a=d[d.watershed_id.ne(wid)&d.date.le(cutoff)].copy();near=a[a.watershed_id.eq('outside_training_region')][['lat','lon']].drop_duplicates();bad={(x.lat,x.lon) for x in near.itertuples() if poly.covers(Point(x.lon,x.lat))};mask=np.array([(x,y) in bad for x,y in zip(a.lat,a.lon)]);a=a[~mask]
        m=fit(name,a,cols);p,_=predict(name,m,g,cols)
        for r,v in zip(g.itertuples(),p):out.append(dict(sensor=r.sensor,watershed_id=wid,date=str(r.date.date()),actual=r.label,predicted=v))
    return pd.DataFrame(out)

def main():
    OUT.mkdir(exist_ok=True);baseline=json.loads((ROOT/'current_stress/model_stress_summary.json').read_text(encoding='utf8'));obs=json.loads((ROOT/'current_stress/current_stress_summary.json').read_text(encoding='utf8'));raw,grid,ratios=b.rainfall_data();daily=b.daily_clean(b.collect(),obs);old=b.training_rows(raw,grid,ratios,POLY,SCORES,daily)
    reg,audit=read_observations();print('Regional raw qualified labels',len(reg),'stations',reg.sensor.nunique(),flush=True);feat=Features();local=enrich(old,feat);outside=enrich(reg,feat);d=pd.concat([local,outside],ignore_index=True);print('Training rows',len(d),'local',len(local),'outside',len(outside),'stations',d.sensor.nunique(),'features',feat.columns,flush=True)
    if len(outside)<len(local):raise ValueError('Regional expansion did not add enough qualified labels')
    # Freeze development dates, target watershed folds and candidate library.
    dev=local[local.date.between('2021-01-01','2023-12-31')];oldtest=pd.read_csv(ROOT/'current_stress/model_spatial_holdout.csv',parse_dates=['date']);test=local.merge(oldtest[['sensor','watershed_id','date']],on=['sensor','watershed_id','date'],how='inner',validate='one_to_one')
    names=['logistic','forest','extra_trees','gradient_boost','depth_index_regression'];development={}
    with threadpool_limits(limits=2):
        for name in names:
            p=folds(d,dev,'2020-12-31',name,feat.columns);development[name]=metric(p.actual,p.predicted);print('Development',name,development[name]['macro_f1'],flush=True)
        chosen=max(names,key=lambda n:development[n]['macro_f1']);new=folds(d,test,'2023-12-31',chosen,feat.columns)
        final=fit(chosen,d,feat.columns)
    joined=new.merge(oldtest.assign(date=oldtest.date.dt.strftime('%Y-%m-%d'))[['sensor','watershed_id','date','actual','predicted','majority_baseline']],on=['sensor','watershed_id','date','actual'],suffixes=('_regional','_v3'),validate='one_to_one');mnew=metric(joined.actual,joined.predicted_regional);mold=metric(joined.actual,joined.predicted_v3);majority=metric(joined.actual,joined.majority_baseline)
    # Objective promotion on identical holdout keys, without treating accuracy
    # alone as success under imbalance. This comparison is retrospective.
    promote=bool(mnew['macro_f1']>mold['macro_f1']+.005 and mnew['balanced_accuracy']>=mold['balanced_accuracy']);print('Holdout',chosen,mnew,'previous',mold,'promote',promote,flush=True)
    joblib.dump(dict(model=final,features=feat.columns,name=chosen,cutoff='2025-12-31'),OUT/'regional_spatial_model.joblib');joined.to_csv(OUT/'matched_corridor_holdout.csv',index=False);d.to_csv(OUT/'training_labels.csv',index=False)
    zones={};for_pred=[]
    for wid,p in POLY.items():
        c=p.centroid;x=feat.at(c.y,c.x,TARGET)
        if x is None:raise ValueError('Missing regional feature for '+wid)
        q=pd.DataFrame([x]);pred,score=predict(chosen,final,q,feat.columns);pred=pred[0];probs={k:float(v) for k,v in zip(final.classes_,final.predict_proba(q[feat.columns])[0])} if hasattr(final,'predict_proba') else None;original=baseline['zones'][wid];local_prediction=original['local_forecast'];zones[wid]={**original,'class':original['class'] if local_prediction else str(pred),'basis':'local_model_nowcast' if local_prediction else 'regional_spatial_model','model':original['model'] if local_prediction else chosen,'spatial_class':str(pred),'spatial_scores':probs,'predicted_depth_index':float(score[0]) if score is not None else None,'regional_features':{k:float(v) for k,v in x.items()},'previous_spatial_class':original['spatial_class'],'confidence':'provisional local model' if local_prediction else 'regional research estimate; not verified'}
    counts={'watersheds':18,'local_based':sum(z['basis']=='local_model_nowcast' for z in zones.values()),'spatial_based':sum(z['basis']!='local_model_nowcast' for z in zones.values()),**{k:sum(z['class']==k for z in zones.values()) for k in CLASSES}}
    sources={'rainfall':'CHIRPS v3 monthly COG, regional exact grid windows 2005–2026','land_cover':'ESA WorldCover 2021 v200, 1 km neighbourhood fractions' if feat.land else None,'terrain':'Copernicus DEM GLO-30, 1 km neighbourhood elevation/relief' if len(feat.dem)==2 else None,'soil':'ISRIC SoilGrids 5–15 cm clay/sand' if feat.soil else None,'groundwater':'NWDP CGWB quarterly and KGWA monthly pre-2026 archives; no newly fabricated stress labels.'}
    summary={'as_of':str(TARGET.date()),'rainfall_through':str((feat.grid.index.max()+pd.offsets.MonthEnd()).date()),'training_bounds':dict(lat_min=BOUNDS[1],lat_max=BOUNDS[3],lon_min=BOUNDS[0],lon_max=BOUNDS[2]),'training_districts':sorted(reg.district.unique().tolist()),'region_selection':'Nearby Bengaluru Urban/Rural and Ramanagara districts approximating comparable regional hard-rock settings; not site-level aquifer equivalence. No outside predictions exposed.', 'model':chosen,'promoted':promote,'regional_label_rows':len(outside),'regional_stations':int(outside.sensor.nunique()),'local_label_rows':len(local),'all_label_rows':len(d),'station_series':int(d.sensor.nunique()),'training_features':feat.columns,'development':development,'matched_test':mnew,'previous_matched_test':mold,'majority_baseline':majority,'matched_test_rows':len(joined),'original_test_rows':len(oldtest),'test_watersheds':int(joined.watershed_id.nunique()),'source_audit':audit,'sources':sources,'zones':zones,'counts':counts,'limitations':'Dated demonstration of relative groundwater stress, not official groundwater resource stress. Class scores uncalibrated. Regional hydrogeologic similarity approximated by proximity and district selection, not independently mapped at well scale. 2021 land cover is a static spatial feature, not historical land use. Holdout uses earlier time and excluded watershed; previously viewed V3 test is retrospective, not a new independent prospective validation.'}
    (OUT/'regional_summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False),encoding='utf8');pd.DataFrame([dict(watershed_id=k,**{a:v[a] for a in ('class','basis','model','spatial_class','previous_spatial_class','confidence','official_stress')}) for k,v in zones.items()]).to_csv(OUT/'corridor_regional_predictions.csv',index=False);print('SUMMARY',counts,'labels',len(d),'stations',d.sensor.nunique(),flush=True)

if __name__=='__main__':main()
