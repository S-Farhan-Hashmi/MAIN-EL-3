"""Prepare source-qualified groundwater history without conflating station networks."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import zipfile

import numpy as np
import pandas as pd
from source_dates import parse_nwdp_dates

ROOT=Path(__file__).resolve().parent
RAW=ROOT/'raw'; OUT=ROOT/'data'
BOUNDS=(12.72,12.97,77.29,77.57)
PREFIX='final_all_baseline_models/MAIN-EL-CLAUDE/MAIN-EL-CLAUDE/'
AS_OF=pd.Timestamp('2026-11-27')


def read_csv(path, **kwargs):
    return pd.read_csv(path,low_memory=False,**kwargs).rename(columns=lambda c:' '.join(c.split()))


def local(d):
    return d.lat.between(BOUNDS[0],BOUNDS[1]) & d.lon.between(BOUNDS[2],BOUNDS[3])


def name_key(s): return re.sub(r'[^a-z0-9]','',str(s).lower())


def audit_files():
    return pd.DataFrame([dict(file=p.name,bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(RAW.glob('*.csv'))])


def prepare_legacy(archive):
    # Read only the exact, relevant files; never extract the archive wholesale.
    with zipfile.ZipFile(archive) as z:
        o=pd.read_csv(z.open(PREFIX+'data/processed/groundwater/gw_tidy.csv'),dtype={'station_id':str},parse_dates=['date'])
        rain=pd.read_csv(z.open(PREFIX+'data/processed/groundwater/chirps_monthly_1981_2024.csv'),dtype={'station_id':str})
        test=pd.read_csv(z.open(PREFIX+'reports/groundwater_quantile_forecast/test_predictions.csv'),dtype={'station_id':str})
        classifier=pd.read_csv(z.open(PREFIX+'reports/groundwater_quantile_forecast/classifier_evaluation.csv'),dtype={'station_id':str})
    assert len(o)==440 and o.station_id.nunique()==8
    assert not o.duplicated(['station_id','date']).any()
    assert not o.is_imputed.any()
    o.to_csv(OUT/'original_groundwater_observations.csv',index=False)
    rain.to_csv(OUT/'original_chirps_v2_monthly.csv',index=False)
    test.to_csv(OUT/'original_v2_regression_test.csv',index=False)
    classifier.to_csv(OUT/'original_v2_stress_test.csv',index=False)
    return o


def prepare_cgwb(original):
    frames=[];counts=[]
    for f in sorted(RAW.glob('cgwb_*.csv')):
        if f.name.startswith('cgwb_tel_'):continue  # independent telemetry network
        d=read_csv(f)
        d=d.rename(columns={'Station':'station_name','Latitude':'lat','Longitude':'lon','District':'district','Basin':'basin','Groundwater Level Quarterly Manual (meter)':'depth_to_water_m'})
        d['date']=parse_nwdp_dates(d['Data Acquisition Time']).dt.normalize()
        for c in ['lat','lon','depth_to_water_m']:d[c]=pd.to_numeric(d[c],errors='coerce')
        d['file']=f.name;counts.append(dict(file=f.name,rows=len(d),date_min=d.date.min(),date_max=d.date.max()))
        frames.append(d[local(d)].copy())
    d=pd.concat(frames,ignore_index=True)
    d['station_key']=d.station_name.map(name_key)
    original=original.copy(); original['station_key']=original.station_name.map(name_key)
    ref=original.drop_duplicates('station_id')[['station_id','station_key','lat','lon','well_type']].rename(columns={'lat':'ref_lat','lon':'ref_lon'})
    d=d.merge(ref,on='station_key',how='left',validate='many_to_one')
    d['distance_to_original_m']=111000*np.hypot(d.lat-d.ref_lat,(d.lon-d.ref_lon)*np.cos(np.radians(d.lat)))
    match=d.station_id.notna()&d.distance_to_original_m.le(25)
    d['match_original']=match
    d['station_id']=d.station_id.where(match,'cgwb_'+d.station_key+'_'+d.lat.round(5).astype(str)+'_'+d.lon.round(5).astype(str))
    d['scope']=np.where(match,'original_8_wells','nearby_candidate_not_watershed_verified')
    d['network']='cgwb_quarterly';d['source']='official_CGWB_NWDP_quarterly'
    valid=d.date.notna()&d.depth_to_water_m.ge(0)&np.isfinite(d.depth_to_water_m)&d.date.le(AS_OF)
    rejected=d[~valid].copy();rejected['reason']='invalid_or_negative_depth_or_date'
    d=d[valid].copy()
    # Never silently resolve multiple distinct observations for the same station/date.
    conflicts=d.groupby(['station_id','date']).depth_to_water_m.transform('nunique').gt(1)
    c=d[conflicts].copy();c['reason']='conflicting_same_station_date';rejected=pd.concat([rejected,c],ignore_index=True)
    d=d[~conflicts].drop_duplicates(['station_id','date']).copy()
    key=['station_id','date']; merged=d[d.match_original].merge(original[key+['depth_to_water_m']],on=key,how='outer',suffixes=('_official','_original'),indicator=True)
    merged['difference_m']=merged.depth_to_water_m_official-merged.depth_to_water_m_original
    merged[['station_id','date','depth_to_water_m_official','depth_to_water_m_original','difference_m','_merge']].to_csv(OUT/'original_cgwb_overlap_audit.csv',index=False)
    if merged.loc[merged._merge.eq('both'),'difference_m'].abs().gt(.005).any():raise ValueError('Resolve changed legacy station readings before pooling')
    d.to_csv(OUT/'cgwb_local_official_measurements.csv',index=False)
    rejected.to_csv(OUT/'cgwb_rejected.csv',index=False)
    # Prefer official records for overlaps; keep original-only observations separately tagged.
    old=original.merge(d[key],on=key,how='left',indicator=True)
    old=old[old._merge.eq('left_only')].copy()
    old['network']='cgwb_quarterly';old['scope']='original_8_wells';old['source']='legacy_original_provenance_not_independently_verified';old['file']='original_archive'
    cols=['station_id','station_name','lat','lon','date','depth_to_water_m','well_type','scope','network','source','file']
    combined=pd.concat([d.reindex(columns=cols),old.reindex(columns=cols)],ignore_index=True)
    assert not combined.duplicated(key).any()
    combined.sort_values(key).to_csv(OUT/'quarterly_observations.csv',index=False)
    return combined,counts,dict(official_local=len(d),matched_original_stations=int(d[d.match_original].station_id.nunique()),
                                 overlapping_original_records=int(merged._merge.eq('both').sum()),original_only_records=int(merged._merge.eq('right_only').sum()),
                                 additional_official_original_records=int(merged._merge.eq('left_only').sum()),rejected=len(rejected))


def prepare_state():
    frames=[];counts=[]
    for f in sorted(RAW.glob('kgwa*.csv')):
        d=read_csv(f,dtype={'Station Code':str}).rename(columns={'Station Code':'code','Latitude':'lat','Longitude':'lon','District':'district','Block':'block','GP Name':'gp_name','Sub Basin':'sub_basin','Ground Water Level':'depth_to_water_m'})
        d['date']=parse_nwdp_dates(d['Monitoring Date'])
        for c in ['lat','lon','depth_to_water_m']:d[c]=pd.to_numeric(d[c],errors='coerce')
        d['file']=f.name;counts.append(dict(file=f.name,rows=len(d),date_min=d.date.min(),date_max=d.date.max()))
        frames.append(d[local(d)].copy())
    d=pd.concat(frames,ignore_index=True)
    d['code']=d.code.str.strip().str.zfill(6)
    d['station_id']='kgwa_manual_'+d.code
    d['scope']='nearby_candidate_not_watershed_verified';d['network']='kgwa_monthly_manual';d['source']='official_KGWA_NWDP_monthly'
    # A recurrent -0.05 value is not interpreted as a valid depth without documentation.
    outside=set(d.loc[~d.sub_basin.str.casefold().eq('arkavati'),'code'])
    # Some station metadata changed between releases. Exclude the entire ID
    # from the study pool pending reconciliation; retain its raw measurements.
    d['reason']=np.select([d.code.isin(outside),d.depth_to_water_m.lt(0),~np.isfinite(d.depth_to_water_m),d.date.isna()|d.date.gt(AS_OF)],
                          ['outside_reported_arkavati_subbasin','negative_depth_needs_source_verification','missing_depth','missing_or_future_date'],default='')
    valid=d[d.reason.eq('')].copy(); rejected=d[~d.reason.eq('')].copy()
    conflicts=valid.groupby(['station_id','date']).depth_to_water_m.transform('nunique').gt(1)
    c=valid[conflicts].copy();c['reason']='conflicting_same_station_date';rejected=pd.concat([rejected,c],ignore_index=True)
    valid=valid[~conflicts].drop_duplicates(['station_id','date']).copy()
    valid['station_name']=valid.code
    valid.to_csv(OUT/'kgwa_monthly_observations.csv',index=False)
    rejected.to_csv(OUT/'kgwa_monthly_rejected.csv',index=False)
    return valid,counts,dict(local_raw=len(d),local_ids=int(d.code.nunique()),valid=len(valid),valid_ids=int(valid.station_id.nunique()),
                            rejected=len(rejected),rejected_reasons=rejected.reason.value_counts().to_dict())


def prepare_telemetry(manual):
    frames=[];counts=[]
    for f in sorted(RAW.glob('telemetry_*_local.csv')):
        d=read_csv(f,dtype={'Station Code':str}).rename(columns={'Station Code':'code','Latitude':'lat','Longitude':'lon','District':'district','block_name':'block','GP Name':'gp_name','Sub Basin':'sub_basin','Ground Water Level':'depth_to_water_m'})
        d['date']=parse_nwdp_dates(d['Monitoring Date'])
        for c in ['lat','lon','depth_to_water_m']:d[c]=pd.to_numeric(d[c],errors='coerce')
        d['file']=f.name;counts.append(dict(file=f.name,rows=len(d),date_min=d.date.min(),date_max=d.date.max()))
        frames.append(d)
    d=pd.concat(frames,ignore_index=True);d['code']=d.code.str.strip().str.zfill(6)
    d['station_id']='kgwa_telemetry_'+d.code;d['station_name']=d.code;d['network']='kgwa_telemetry';d['source']='official_KGWA_NWDP_six_hourly'
    d['scope']='nearby_candidate_not_watershed_verified'
    bad=d.date.isna()|d.date.gt(AS_OF+pd.Timedelta(days=1))|~np.isfinite(d.depth_to_water_m)|d.depth_to_water_m.lt(0)|~local(d)
    rejected=d[bad].copy();rejected['reason']='missing_or_negative_depth_or_invalid_date_or_location'
    v=d[~bad].copy()
    conflicts=v.groupby(['station_id','date']).depth_to_water_m.transform('nunique').gt(1)
    c=v[conflicts].copy();c['reason']='conflicting_same_station_timestamp';rejected=pd.concat([rejected,c],ignore_index=True)
    v=v[~conflicts].drop_duplicates(['station_id','date']).copy()
    # Same KGWA code/coordinates are useful for studying modality disagreement,
    # but manual and telemetry observations stay separate modeling streams.
    m=manual.groupby('code').agg(manual_lat=('lat','median'),manual_lon=('lon','median')).reset_index()
    v=v.merge(m,on='code',how='left',validate='many_to_one')
    v['manual_distance_m']=111000*np.hypot(v.lat-v.manual_lat,(v.lon-v.manual_lon)*np.cos(np.radians(v.lat)))
    v['matched_manual_code_coordinate']=v.manual_distance_m.le(25)
    # Do not add a telemetry station whose manual record has conflicting basin metadata.
    excluded=set(pd.read_csv(OUT/'kgwa_monthly_rejected.csv',dtype={'code':str}).query("reason == 'outside_reported_arkavati_subbasin'").code)
    bad_basin=v.code.isin(excluded);c=v[bad_basin].copy();c['reason']='conflicting_manual_subbasin_metadata';rejected=pd.concat([rejected,c],ignore_index=True);v=v[~bad_basin].copy()
    v.to_csv(OUT/'kgwa_telemetry_valid.csv',index=False);rejected.to_csv(OUT/'kgwa_telemetry_rejected.csv',index=False)
    v['day']=v.date.dt.normalize()
    day=v.groupby(['station_id','code','day'],as_index=False).agg(depth_to_water_m=('depth_to_water_m','median'),n_samples=('depth_to_water_m','size'),lat=('lat','median'),lon=('lon','median'))
    day.to_csv(OUT/'kgwa_telemetry_daily.csv',index=False)
    day['date']=day.day.dt.to_period('M').dt.to_timestamp()
    month=day.groupby(['station_id','code','date'],as_index=False).agg(depth_to_water_m=('depth_to_water_m','median'),n_days=('day','size'),n_samples=('n_samples','sum'),first_day=('day','min'),last_day=('day','max'),lat=('lat','median'),lon=('lon','median'))
    month['day_span']=(month.last_day-month.first_day).dt.days
    month['qualifies']=month.n_days.ge(10)&month.day_span.ge(20)&month.date.lt(AS_OF.to_period('M').start_time)
    month['network']='kgwa_telemetry_monthly_median';month['scope']='nearby_candidate_not_watershed_verified'
    month.to_csv(OUT/'kgwa_telemetry_monthly_coverage.csv',index=False)
    qualified=month[month.qualifies].copy();qualified.to_csv(OUT/'kgwa_telemetry_monthly_observations.csv',index=False)
    # Audit modality agreement for shared months only; do not assume identical target semantics.
    audit=qualified.merge(manual[['code','date','depth_to_water_m']],on=['code','date'],suffixes=('_telemetry_monthly_median','_manual_point'),validate='one_to_one')
    audit['difference_m']=audit.depth_to_water_m_telemetry_monthly_median-audit.depth_to_water_m_manual_point
    audit.to_csv(OUT/'state_modalities_overlap.csv',index=False)
    return qualified,counts,dict(local_raw=len(d),valid_raw=len(v),valid_ids=int(v.station_id.nunique()),daily=len(day),
                                 qualified_months=len(qualified),qualified_station_ids=int(qualified.station_id.nunique()),
                                 overlap_manual_months=len(audit),rejected=len(rejected),rejected_reasons=rejected.reason.value_counts().to_dict())


def inventory(d):
    return d.groupby(['network','scope','station_id'],as_index=False).agg(lat=('lat','median'),lon=('lon','median'),observations=('date','size'),first=('date','min'),last=('date','max'),min_depth_m=('depth_to_water_m','min'),max_depth_m=('depth_to_water_m','max'))


def main():
    p=argparse.ArgumentParser();p.add_argument('--original-zip',type=Path,required=True);a=p.parse_args();OUT.mkdir(exist_ok=True)
    original=prepare_legacy(a.original_zip)
    q,c1,a1=prepare_cgwb(original);m,c2,a2=prepare_state();t,c3,a3=prepare_telemetry(m)
    pd.concat([inventory(q),inventory(m),inventory(t)],ignore_index=True).to_csv(OUT/'station_inventory.csv',index=False)
    pd.DataFrame(c1+c2+c3).to_csv(OUT/'source_coverage.csv',index=False)
    audit_files().to_csv(OUT/'source_hashes.csv',index=False)
    report=dict(bounds=BOUNDS,as_of=str(AS_OF.date()),scope_note='project well bounding box plus buffer; not verified watershed delineation',
                original_observations=len(original),quarterly=dict(n=len(q),stations=int(q.station_id.nunique()),**a1),
                state_monthly=a2,telemetry=a3,
                limitations=['Manual monthly and telemetry monthly medians remain separate networks. No extraction or rainfall values invented.',
                             'Additional stations are local candidates, not validated corridor membership.',
                             'CGWB official files advertised through 2025/2030 but actual observations stop earlier; empty releases recorded.',
                             'Negative depth values excluded pending unit/sentinel verification; missing targets not filled.'])
    (OUT/'data_audit.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
