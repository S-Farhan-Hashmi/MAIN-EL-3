"""Expand measured lake station history without altering original identities."""
from pathlib import Path
from difflib import SequenceMatcher
import json, re, sys, math
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent; BASE=ROOT.parent; V3=BASE/'lake_v3';V2=BASE/'lake_v2';OUT=ROOT/'results';sys.path.insert(0,str(BASE/'groundwater_v3'))
from source_dates import parse_nwdp_dates

BOUNDS=(12.4,13.25,77.02,77.88)
CHEM=['bod_mgl','cod_mgl','do_mgl','ph','nitrate_n','conductivity','temperature_c']
def key(s):return re.sub(r'[^a-z0-9]','',str(s).lower())
def dist(a,b,c,d):return 111.2*math.hypot(a-c,(b-d)*math.cos(math.radians(a)))
def code(s):return str(s).strip().removesuffix('.0')
def is_lake(s):
    s=str(s).lower();return any(x in s for x in ('lake','tank','kere','reservoir')) and not any(x in s for x in ('river','bridge','nala','inlet','outlet','channel'))
def inside(a,b):return BOUNDS[0]<=a<=BOUNDS[1] and BOUNDS[2]<=b<=BOUNDS[3]
def close_to(a,b,coords,km=.35):return any(dist(a,b,c,d)<=km for c,d in coords)
def similarity(s,t):return SequenceMatcher(None,key(s),key(t)).ratio()

def main():
    OUT.mkdir(exist_ok=True);base=pd.read_csv(V3/'data/v3_model_ready_observations.csv',parse_dates=['date']);coords=base.groupby('lake_id')[['lat','lon']].median().to_dict('index');existing=list((a['lat'],a['lon']) for a in coords.values());known=set(coords)
    oldraw=pd.read_csv(V3/'data/raw_kspcb_extracted.csv',dtype={'station_code':str},parse_dates=['date']);newraw=pd.read_csv(ROOT/'new_reports_extracted.csv',dtype={'station_code':str},parse_dates=['date']);raw=pd.concat([oldraw,newraw],ignore_index=True);raw['code']=raw.station_code.map(code);raw['lat_raw']=pd.to_numeric(raw.lat_raw,errors='coerce');raw['lon_raw']=pd.to_numeric(raw.lon_raw,errors='coerce')
    matched=pd.read_csv(V3/'data/measured_kspcb_matched.csv',dtype={'station_code':str},parse_dates=['date']);matched['code']=matched.station_code.map(code)
    codes={};rejected=[];rows=[]
    for c,g in matched.groupby('code'):
        if c.isdigit() and g.lake_id.nunique()==1:codes[c]=(g.lake_id.iloc[0],g.lake_name.astype(str).tolist())
    # Newly linked reports are historical records of established monitoring stations.
    for a in newraw.itertuples(index=False):
        c=code(a.station_code)
        if c not in codes or not pd.notna(a.bod_mgl) or not 0<a.bod_mgl<=1000:continue
        lid,names=codes[c]
        if not any(similarity(a.lake_name,n)>=.65 for n in names):continue
        coord=coords[lid]
        if pd.notna(a.lat_raw) and pd.notna(a.lon_raw):
            try:
                if dist(float(a.lat_raw),float(a.lon_raw),coord['lat'],coord['lon'])>1:continue
            except (ValueError,TypeError):continue
        rows.append(dict(lake_id=lid,date=a.date,**coord,source='KSPCB_measured_pdf',match_method='new_2023_report_verified_station_code_name',sample_count=1,source_pdf=a.source_pdf,**{k:getattr(a,k) for k in CHEM}))
    # Establish additional source-native monitoring identities only when at least
    # two independently dated coordinate reports support one consistent location.
    new_coord=[];extra_meta=[]
    for c,g in raw.groupby('code'):
        if c in codes or not c.isdigit():continue
        verified=g[g.lat_raw.between(BOUNDS[0],BOUNDS[1])&g.lon_raw.between(BOUNDS[2],BOUNDS[3])].copy()
        if verified.date.nunique()<2:continue
        lat,lon=verified[['lat_raw','lon_raw']].median();names=verified.lake_name.astype(str).tolist()
        if not all(dist(lat,lon,a,b)<=.4 for a,b in zip(verified.lat_raw,verified.lon_raw)) or not all(is_lake(n) for n in names):continue
        if close_to(lat,lon,existing+new_coord):continue
        ref=names[0]
        if not all(similarity(ref,n)>=.65 for n in names):continue
        lid='regional_kspcb_'+c;new_coord.append((lat,lon));extra_meta.append(dict(lake_id=lid,station_code=c,lat=lat,lon=lon,reference_name=ref,coordinate_report_months=verified.date.nunique()))
        for a in g.itertuples(index=False):
            if not pd.notna(a.bod_mgl) or not 0<a.bod_mgl<=1000 or similarity(a.lake_name,ref)<.65:continue
            rows.append(dict(lake_id=lid,date=a.date,lat=lat,lon=lon,source='KSPCB_measured_pdf',match_method='regional_source_station_code_two_coordinate_reports',sample_count=1,source_pdf=a.source_pdf,**{k:getattr(a,k) for k in CHEM}))
    records=pd.DataFrame(rows);conflict=records.groupby(['lake_id','date']).bod_mgl.transform('nunique').gt(1);records=records[~conflict].drop_duplicates(['lake_id','date']);records=records.merge(base[['lake_id','date']],on=['lake_id','date'],how='left',indicator=True);records=records[records._merge.eq('left_only')].drop(columns='_merge')
    # Add independent historical regional CPCB stations; exclude any nearby
    # known/KSPCB station to avoid duplicate water bodies and spatial leakage.
    c=[]
    for f in ('cpcb_ka_historical.csv','cpcb_ka_2021_2025.csv'):
        d=pd.read_csv(V2/'external'/f,low_memory=False);d=d.rename(columns={'Station':'station','Latitude':'lat','Longitude':'lon','Biochemical Oxygen Demand (mg/L)':'bod_mgl','Chemical Oxygen Demand (mg/L)':'cod_mgl'});d=d[d.lat.between(BOUNDS[0],BOUNDS[1])&d.lon.between(BOUNDS[2],BOUNDS[3])&d.station.map(is_lake)].copy();d['date']=parse_nwdp_dates(d['Data Acquisition Time']);d['bod_mgl']=pd.to_numeric(d.bod_mgl,errors='coerce');d['cod_mgl']=pd.to_numeric(d.cod_mgl,errors='coerce');d=d[d.date.notna()&d.bod_mgl.between(.001,1000)&d.date.lt('2024')];d['lake_id']=['regional_cpcb_'+key(n)+'_'+str(round(a,4))+'_'+str(round(b,4)) for n,a,b in zip(d.station,d.lat,d.lon)];d['source_pdf']=f;c.append(d)
    c=pd.concat(c,ignore_index=True);regional=[]
    for lid,g in c.groupby('lake_id'):
        lat,lon=g[['lat','lon']].median()
        if close_to(lat,lon,existing+new_coord):continue
        g=g.copy();g['date']=g.date.dt.to_period('M').dt.to_timestamp()
        if g.date.nunique()<6:continue
        new_coord.append((lat,lon))
        for date,h in g.groupby('date'):
            regional.append(dict(lake_id=lid,date=date,lat=lat,lon=lon,source='CPCB_measured_historical',match_method='regional_independent_named_station_coordinates',sample_count=len(h),source_pdf=';'.join(sorted(set(h.source_pdf))),bod_mgl=h.bod_mgl.median(),cod_mgl=h.cod_mgl.median()))
    extra=pd.concat([records,pd.DataFrame(regional)],ignore_index=True)
    for k in CHEM:extra[k]=pd.to_numeric(extra.get(k),errors='coerce')
    for k,r in [('do_mgl',(0,25)),('ph',(0,14)),('temperature_c',(0,50))]:extra.loc[~extra[k].between(*r),k]=np.nan
    for k in ['cod_mgl','nitrate_n','conductivity']:extra.loc[extra[k].lt(0),k]=np.nan
    for k,l in [('bod_mgl','log_bod_mgl'),('cod_mgl','log_cod_mgl'),('nitrate_n','log_nitrate_n'),('conductivity','log_conductivity')]:extra[l]=np.log10(extra[k].where(extra[k]>0))
    corridor=set(base.loc[base.is_corridor,'lake_id']);extra['is_corridor']=extra.lake_id.isin(corridor);extra['corridor_flag']=extra.lake_id.isin(corridor|{'byramangalatank_cpcb'}).astype(int)
    final=pd.concat([base,extra[base.columns]],ignore_index=True).sort_values(['lake_id','date']);assert not final.duplicated(['lake_id','date']).any() and final.bod_mgl.gt(0).all();final.to_csv(OUT/'measured_training_v4.csv',index=False);extra.to_csv(OUT/'added_verified_observations.csv',index=False);pd.DataFrame(extra_meta).to_csv(OUT/'regional_kspcb_station_audit.csv',index=False)
    final[final.lake_id.isin(known)].to_csv(OUT/'original_lake_observations.csv',index=False)
    audit=dict(initial_rows=len(base),initial_stations=len(known),added_rows=len(extra),added_known_station_rows=int(extra.lake_id.isin(known).sum()),added_regional_station_rows=int((~extra.lake_id.isin(known)).sum()),added_regional_stations=int(extra.loc[~extra.lake_id.isin(known),'lake_id'].nunique()),total_rows=len(final),total_station_series=int(final.lake_id.nunique()),latest_measurement=str(final.date.max().date()),added_by_source=extra.groupby('source').size().to_dict(),new_report_rows_extracted=len(newraw),new_report_months=int(newraw.date.nunique()))
    (OUT/'data_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf8');print(json.dumps(audit,indent=2),flush=True)

if __name__=='__main__':main()
