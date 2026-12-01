"""Model-driven demonstration of current relative groundwater depth stress.

Reissues fixed 30-day forecasts to the current date, using only information at
the forecast origin. Extends the same temporal model family to the newly audited
standardized stations. Trains a separate spatial classifier on historical observed
relative depths; does not invent metres at unmonitored sites. Official stress
remains unverified. All model classes are research estimates only.
"""
from pathlib import Path
import json
import joblib
import numpy as np
import pandas as pd
from shapely.geometry import shape
from pyproj import Geod
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import balanced_accuracy_score, f1_score, accuracy_score
import telemetry_challenger as t
import refine_telemetry_challenger as r
from build_current_stress import collect, locate

ROOT=Path(__file__).resolve().parent; OUT=ROOT/'current_stress'
CLASSES=['normal','watch','elevated']; GEOD=Geod(ellps='WGS84')
FEATURES=['lat','lon','sin_month','cos_month','rain3_ratio','rain6_ratio','rain1_ratio','ahp_recharge','ahp_risk']
FIT_END=pd.Timestamp('2025-12-31')

def finite(x):return float(x) if pd.notna(x) and np.isfinite(x) else None

def classify(v,p75,p90):return 'elevated' if v>=p90 else 'watch' if v>=p75 else 'normal'

def rainfall_data():
    raw=pd.read_csv(ROOT/'data/chirps_v3_monthly.csv',parse_dates=['date'],dtype={'station_id':str})
    grid=raw.drop_duplicates(['grid_lat','grid_lon','date']).pivot(index='date',columns=['grid_lat','grid_lon'],values='rainfall_mm').sort_index()
    grid=grid.reindex(pd.date_range(grid.index.min(),grid.index.max(),freq='MS'))
    ratios={}
    for n in (1,3,6):
        total=grid.rolling(n,min_periods=n).sum();reference=total.loc['1991':'2020'].groupby(total.loc['1991':'2020'].index.month).median()
        ratios[n]=total/reference.reindex(total.index.month).set_axis(total.index)
    return raw,grid,ratios

def geom():
    geo=json.loads((ROOT.parent/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))
    gis=json.loads((ROOT.parent/'gis_snapshot.js').read_text(encoding='utf8').split('=',1)[1].strip().rstrip(';'))
    return {f['properties']['watershed_id']:shape(f['geometry']) for f in geo['features']},{s['watershed_id']:s for s in gis['scores']}

def nearest(lat,lon,grid):
    return min(grid.columns,key=lambda c:GEOD.inv(lon,lat,c[1],c[0])[2])

def spatial_features(lat,lon,month,wid,grid,ratios,scores):
    cell=nearest(lat,lon,grid); cutoff=month.to_period('M').start_time-pd.DateOffset(months=1)
    if cutoff not in grid.index:return None
    result=dict(lat=lat,lon=lon,sin_month=np.sin(month.month*2*np.pi/12),cos_month=np.cos(month.month*2*np.pi/12),
        ahp_recharge=scores[wid]['ahp_recharge_score'],ahp_risk=scores[wid]['integrated_risk_score'])
    for n,g in ratios.items():result[f'rain{n}_ratio']=g.at[cutoff,cell]
    if not all(np.isfinite(x) for x in result.values()):return None
    return result

def daily_clean(raw,observed):
    """Same-source observations only; validated historical sign convention."""
    stations={s['sensor_key']:s for s in observed['stations'] if s.get('sign_convention')}
    frames=[]
    for key,g in raw.groupby('sensor_key'):
        if key not in stations:continue
        sign=-1 if stations[key]['sign_convention'].startswith('negated') else 1
        h=g[g.raw_value.mul(sign).between(.1,200)].copy();h['depth']=h.raw_value*sign
        a=h.groupby('timestamp').depth.agg(['min','max','median']);a=a[(a['max']-a['min'])<=.05]
        d=a['median'].groupby(a.index.normalize()).agg(['median','size']);d=d[d['size']>=2].reset_index(names='day')
        if not len(d):continue
        s=stations[key];d=d.rename(columns={'median':'depth_m','size':'n_samples'});d['sensor_key']=key;d['sensor']=s['station_name'];d['source']=s['source'];d['lat']=s['lat'];d['lon']=s['lon'];d['watershed_id']=s['watershed_id'];frames.append(d)
    return pd.concat(frames,ignore_index=True)

def training_rows(raw,grid,ratios,poly,scores,daily):
    sources=[]
    for f in ('quarterly_observations.csv','kgwa_monthly_observations.csv'):
        d=pd.read_csv(ROOT/'data'/f,parse_dates=['date'],dtype={'station_id':str})[['station_id','lat','lon','date','depth_to_water_m','network']]
        d['sensor']=d.network+':'+d.station_id;d['watershed_id']=[locate(a,b) for a,b in zip(d.lat,d.lon)];sources.append(d.rename(columns={'depth_to_water_m':'depth'}))
    # Daily sensors enter the spatial model as monthly medians, not thousands
    # of correlated six-hourly samples. Networks/datum remain separate.
    dd=daily[daily.day.le(FIT_END)].copy();dd['date']=dd.day.dt.to_period('M').dt.to_timestamp()
    dd=dd.groupby(['sensor_key','lat','lon','watershed_id','date'],as_index=False).depth_m.agg(['median','size']).reset_index();dd=dd[dd['size']>=7].rename(columns={'sensor_key':'sensor','median':'depth'});sources.append(dd)
    data=pd.concat(sources,ignore_index=True);data=data[data.watershed_id.notna()&data.date.le(FIT_END)&data.depth.between(.1,200)]
    data['month']=data.date.dt.to_period('M').dt.to_timestamp();data=data.groupby(['sensor','watershed_id','month'],as_index=False).agg(depth=('depth','median'),lat=('lat','median'),lon=('lon','median'))
    data['season']=data.month.map(t.season_group);rows=[]
    for (_,season),g in data.groupby(['sensor','season']):
        g=g.sort_values('month')
        for row in g.itertuples():
            ref=g[(g.month<row.month)&(g.month.dt.year<row.month.year)]
            if len(ref)<5 or ref.month.dt.year.nunique()<2:continue
            p75,p90=ref.depth.quantile([.75,.9]);
            if p90-p75<.02:continue
            x=spatial_features(row.lat,row.lon,row.month,row.watershed_id,grid,ratios,scores)
            if x is not None:rows.append(dict(x,sensor=row.sensor,watershed_id=row.watershed_id,date=row.month,label=classify(row.depth,p75,p90),reference_n=len(ref),relative_depth_index=float(np.clip(.75+.15*(row.depth-p75)/(p90-p75),0,1.25))))
    return pd.DataFrame(rows)

def model(name):
    if name=='logistic':return make_pipeline(StandardScaler(),LogisticRegression(C=.3,class_weight='balanced',max_iter=2000,random_state=42))
    return RandomForestClassifier(n_estimators=160,max_depth=5,min_samples_leaf=12,class_weight='balanced_subsample',random_state=42,n_jobs=2)

def weights(d):
    # Avoid domination by one long monthly time series.
    w=1/d.groupby('sensor').sensor.transform('size');return w/w.mean()

def fit(name,d):
    m=model(name);w=weights(d)
    if name=='logistic':m.fit(d[FEATURES],d.label,logisticregression__sample_weight=w)
    else:m.fit(d[FEATURES],d.label,sample_weight=w)
    return m

def metrics(y,p):return dict(n=len(y),accuracy=float(accuracy_score(y,p)),macro_f1=float(f1_score(y,p,labels=CLASSES,average='macro',zero_division=0)),balanced_accuracy=float(balanced_accuracy_score(y,p)))

def spatial_validate(d,name,train_end,start,end):
    rows=[]
    hold=d[d.date.between(start,end)]
    for wid,g in hold.groupby('watershed_id'):
        train=d[d.watershed_id.ne(wid)&d.date.le(train_end)]
        if len(train)<30 or train.label.nunique()!=3:continue
        m=fit(name,train);p=m.predict(g[FEATURES]);base=train.label.mode().iloc[0]
        for a,b in zip(g.itertuples(),p):rows.append(dict(sensor=a.sensor,watershed_id=wid,date=str(a.date.date()),actual=a.label,predicted=b,majority_baseline=base))
    return pd.DataFrame(rows)

def temporal_existing(asof,raw,grid,obs):
    """Frozen refined model routes, forecast origin on/before target minus 30 days."""
    d=t.load_daily();rain=t.rain_inputs(d);bundle=joblib.load(r.OUT/'refined_telemetry_30d.joblib');original=joblib.load(t.OUT/'telemetry_challenger_30d.joblib');th=pd.read_csv(t.OUT/'frozen_stress_thresholds_30d.csv',dtype={'sensor':str});rows=[]
    cutoff=asof-pd.Timedelta(days=30)
    for sensor,route in bundle['routes'].items():
        g=d[d.sensor.eq(sensor)&d.day.le(cutoff)].sort_values('day')
        if g.empty:continue
        origin=g.day.max();target=origin+pd.Timedelta(days=30)
        if (asof-target).days>7:continue
        f=t.get_features(g,origin,30,rain)
        if f is None:continue
        q50=float(r.prediction(route['scope'],route['name'],route['model'],pd.DataFrame([f]))[0]);radius=route['intervals'][t.season_group(target)]['radius_m']
        a=th[(th.sensor==sensor)&(th.season==t.season_group(target))]
        if a.empty or a[['watch_threshold','critical_threshold']].isna().any(axis=None):continue
        a=a.iloc[0];p75,p90=float(a.watch_threshold),float(a.critical_threshold);last=g.iloc[-1];wid=locate(last.lat,last.lon)
        if wid is None:continue
        policy=original['policies'][sensor];challenger=float(t.pred_reg(policy['regression_name'],policy['regression'],pd.DataFrame([f]))[0]);
        rows.append(dict(sensor=sensor,watershed_id=wid,source='existing_refined_hybrid',model=route['name'],origin_date=str(origin.date()),target_date=str(target.date()),q50_m=q50,q10_m=finite(max(0,q50-radius)),q90_m=finite(q50+radius),p75_m=p75,p90_m=p90,threshold_rule=a.rule,**{'class':classify(q50,p75,p90)},interval_crosses_class=classify(max(0,q50-radius),p75,p90)!=classify(q50+radius,p75,p90),challenger_model=policy['regression_name'],challenger_depth_m=challenger,challenger_class=classify(challenger,p75,p90),lat=float(last.lat),lon=float(last.lon)))
    return rows

def standardized_extension(daily,raw,asof,observed):
    """Fit the existing ridge/persistence temporal family on new signed series."""
    valid={s['sensor_key']:s for s in observed['stations'] if s['source']=='KGWA standardized' and s['status']=='available_research_screen'}
    d=daily[daily.sensor_key.isin(valid)].copy();d['network']='kgwa';d['is_cgwb']=0;d['evidence']='same_source_standardized_sign_screen';d['anchor_hint']='new standardized sensor';d['rain_station_id']='';rain=t.rain_table(raw)
    for key,g in d.groupby('sensor_key'):
        a=g.iloc[0];cells=raw[['station_id','grid_lat','grid_lon']].drop_duplicates('station_id');distance=(cells.grid_lat-a.lat)**2+(cells.grid_lon-a.lon)**2*.95;d.loc[g.index,'rain_station_id']=cells.loc[distance.idxmin(),'station_id']
    pairs=t.make_pairs(d[d.day.lt(asof)],rain,30);train=pairs[pairs.target_date.lt('2025-01-01')];dev=pairs[pairs.target_date.between('2025-01-01','2025-12-31')];test=pairs[pairs.target_date.ge('2026-01-01')];m=t.fit_reg('ridge_rain',train);routes={};rows=[];audit=[]
    for sensor,g in dev.groupby('sensor'):
        p=t.pred_reg('ridge_rain',m,g);base=t.pred_reg('persistence',None,g);mae=lambda a,b:float(np.mean(abs(a-b)));m1,m0=mae(g.actual_depth_m,p),mae(g.actual_depth_m,base);name='ridge_rain' if m1<.98*m0 else 'persistence';routes[sensor]=name
    final=t.fit_reg('ridge_rain',pairs[pairs.target_date.le(FIT_END)])
    for sensor,name in routes.items():
        z=test[test.sensor.eq(sensor)];pred=t.pred_reg(name,final,z);err=abs(z.actual_depth_m-pred);devs=dev[dev.sensor.eq(sensor)];e=abs(devs.actual_depth_m-t.pred_reg(name,m,devs));radius=float(np.quantile(e,.8));audit.append(dict(sensor=sensor,model=name,development_n=len(devs),test_n=len(z),test_mae=float(err.mean()),persistence_test_mae=float(abs(z.actual_depth_m-z.depth_now).mean()),interval_radius_m=radius))
        g=d[d.sensor.eq(sensor)&d.day.le(asof-pd.Timedelta(days=30))].sort_values('day');origin=g.day.max();target=origin+pd.Timedelta(days=30)
        if (asof-target).days>7:continue
        x=t.get_features(g,origin,30,rain)
        if x is None:continue
        a=g.iloc[-1];hist=g[g.day.le(FIT_END)&g.day.dt.month.eq(target.month)];p75,p90=map(float,hist.depth_m.quantile([.75,.9]));q=float(t.pred_reg(name,final,pd.DataFrame([x]))[0]);challenger=float(t.pred_reg('ridge_rain',final,pd.DataFrame([x]))[0]);rows.append(dict(sensor=sensor,watershed_id=a.watershed_id,source='new_standardized_temporal_extension',model=name,origin_date=str(origin.date()),target_date=str(target.date()),q50_m=q,q10_m=max(0,q-radius),q90_m=q+radius,p75_m=p75,p90_m=p90,threshold_rule='same_month_prior_daily_depth',**{'class':classify(q,p75,p90)},interval_crosses_class=classify(max(0,q-radius),p75,p90)!=classify(q+radius,p75,p90),challenger_model='ridge_rain',challenger_depth_m=challenger,challenger_class=classify(challenger,p75,p90),lat=float(a.lat),lon=float(a.lon)))
    joblib.dump({'model':final,'routes':routes,'cutoff':'2025-12-31'},OUT/'standardized_temporal_30d.joblib');return rows,audit

def main():
    obs=json.loads((OUT/'current_stress_summary.json').read_text(encoding='utf8'));asof=pd.Timestamp(obs['as_of']);raw,grid,ratios=rainfall_data();poly,scores=geom();daily=daily_clean(collect(),obs)
    d=training_rows(raw,grid,ratios,poly,scores,daily);print('Spatial labels',len(d),'stations',d.sensor.nunique(),'watersheds',d.watershed_id.nunique(),flush=True)
    dev={};dev_scores={}
    for name in ('logistic','forest'):
        dev[name]=spatial_validate(d,name,'2020-12-31','2021-01-01','2023-12-31');dev_scores[name]=metrics(dev[name].actual,dev[name].predicted)
    selected=max(dev_scores,key=lambda n:dev_scores[n]['macro_f1']);test=spatial_validate(d,selected,'2023-12-31','2024-01-01','2025-12-31');validation=metrics(test.actual,test.predicted);baseline=metrics(test.actual,test.majority_baseline);print('Spatial',selected,validation,'majority',baseline,flush=True)
    final=fit(selected,d);joblib.dump({'model':final,'features':FEATURES,'cutoff':'2025-12-31','selected':selected},OUT/'spatial_stress_classifier.joblib');test.to_csv(OUT/'model_spatial_holdout.csv',index=False);d.to_csv(OUT/'model_spatial_labels.csv',index=False)
    local=temporal_existing(asof,raw,grid,obs);new,audit=standardized_extension(daily,raw,asof,obs);local+=new
    zones={};risk={c:i for i,c in enumerate(CLASSES)}
    for wid,p in poly.items():
        c=p.centroid;x=spatial_features(c.y,c.x,asof,wid,grid,ratios,scores);frame=pd.DataFrame([x]);pred=str(final.predict(frame[FEATURES])[0]);probs={str(k):float(v) for k,v in zip(final.classes_,final.predict_proba(frame[FEATURES])[0])}
        anchors=[a for a in local if a['watershed_id']==wid];best=max(anchors,key=lambda a:risk[a['class']]) if anchors else None
        zones[wid]={'class':best['class'] if best else pred,'basis':'local_model_nowcast' if best else 'spatial_classifier','model':best['model'] if best else selected,'local_forecast':best,'local_forecasts':anchors,'spatial_class':pred,'spatial_scores':probs,'official_stress':'unknown','observed_signal':obs['zones'][wid]['class'],'features':x,'confidence':'provisional local model' if best else 'low — spatial model extrapolation'}
    out={'as_of':str(asof.date()),'rainfall_through':str((grid.index.max()+pd.offsets.MonthEnd()).date()),'model_family':'Frozen hybrid 30-day nowcasts + standardized temporal extension + trained spatial classifier', 'spatial_model':selected,'spatial_train_rows':len(d),'spatial_train_stations':int(d.sensor.nunique()),'spatial_train_watersheds':int(d.watershed_id.nunique()),'spatial_development':dev_scores,'spatial_holdout':validation,'spatial_baseline':baseline,'spatial_holdout_watersheds':int(test.watershed_id.nunique()),'temporal_extension_metrics':audit,'local_forecasts':local,'zones':zones,'counts':{'watersheds':len(zones),'local_based':sum(z['basis']=='local_model_nowcast' for z in zones.values()),'spatial_based':sum(z['basis']=='spatial_classifier' for z in zones.values()),**{c:sum(z['class']==c for z in zones.values()) for c in CLASSES}},'limitations':'Forecast labels are relative depth research targets, not official stress. Local forecasts are sensor-specific, spatial classifier predicts relative class not metres; uncalibrated class scores; historical and geographic holdout is not independent prospective validation.'}
    (OUT/'model_stress_summary.json').write_text(json.dumps(out,indent=2,allow_nan=False),encoding='utf8');pd.DataFrame(local).to_csv(OUT/'model_local_nowcasts.csv',index=False);pd.DataFrame([dict(watershed_id=k,**{a:v[a] for a in ('class','basis','model','spatial_class','observed_signal','confidence','official_stress')}) for k,v in zones.items()]).to_csv(OUT/'model_stress_by_watershed.csv',index=False);print(out['counts'],flush=True)

if __name__=='__main__':main()
