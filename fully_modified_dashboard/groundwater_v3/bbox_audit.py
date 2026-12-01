"""Exact geographic box groundwater search; no station-name selection.

Maintain distinct sensor/network identities. Signed CGWB telemetry values are
retained as reported, not converted to depth until datum/identity is confirmed.
"""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd
from source_dates import parse_nwdp_dates

ROOT=Path(__file__).resolve().parent;RAW=ROOT/'raw';DATA=ROOT/'data';OUT=ROOT/'bbox_audit'
BOUNDS=(12.74,12.95,77.30,77.55)


def in_box(d,lat='lat',lon='lon'):
    return pd.to_numeric(d[lat],errors='coerce').between(*BOUNDS[:2])&pd.to_numeric(d[lon],errors='coerce').between(*BOUNDS[2:])


def haversine(lat,lon,lat2,lon2):
    p1,p2=np.radians(lat),np.radians(lat2);dp=p2-p1;dl=np.radians(lon2-lon)
    a=np.sin(dp/2)**2+np.cos(p1)*np.cos(p2)*np.sin(dl/2)**2
    return 6371.0088*2*np.arcsin(np.sqrt(np.clip(a,0,1)))


def read_parts(files,network):
    chunks=[];manifest=[]
    for f in files:
        count=0;local_count=0
        for d in pd.read_csv(f,chunksize=150000,low_memory=False,dtype=str):
            d=d.rename(columns=lambda c:' '.join(c.split()));count+=len(d)
            z=d[in_box(d,'Latitude','Longitude')].copy();local_count+=len(z)
            if z.empty:continue
            z=z.rename(columns={'Latitude':'lat','Longitude':'lon','Station':'station_name','Station Code':'code','District':'district','Monitoring Date':'raw_date','Data Acquisition Time':'raw_date'})
            depth=[c for c in z if 'Groundwater Level' in c or c=='Ground Water Level']
            assert len(depth)==1,(f,depth)
            z=z.rename(columns={depth[0]:'reported_value_m'})
            z['lat']=pd.to_numeric(z.lat);z['lon']=pd.to_numeric(z.lon)
            z['reported_value_m']=pd.to_numeric(z.reported_value_m,errors='coerce');z['date']=parse_nwdp_dates(z.raw_date)
            if 'code' in z:
                z['code']=z.code.str.strip().str.zfill(6);z['station_name']=z.code
                z['station_key']=network+'__'+z.code
            else:
                z['station_key']=network+'__'+z.station_name+'__'+z.lat.round(6).astype(str)+'__'+z.lon.round(6).astype(str)
            z['network']=network;z['file']=f.name
            chunks.append(z)
        manifest.append(dict(network=network,file=f.name,rows_read=count,box_rows=local_count,sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    return (pd.concat(chunks,ignore_index=True) if chunks else pd.DataFrame()),manifest


def inventory(d):
    d=d.copy();d['numeric']=d.reported_value_m.notna();d['nonnegative']=d.reported_value_m.ge(0);d['negative']=d.reported_value_m.lt(0);d['nonnegative_date']=d.date.where(d.nonnegative)
    return d.groupby(['network','station_key','station_name'],as_index=False).agg(lat=('lat','median'),lon=('lon','median'),rows=('date','size'),numeric_rows=('numeric','sum'),nonnegative_rows=('nonnegative','sum'),negative_rows=('negative','sum'),first_report=('date','min'),last_report=('date','max'),last_nonnegative=('nonnegative_date','max'),district=('district','first'),minimum=('reported_value_m','min'),maximum=('reported_value_m','max'))


def main():
    OUT.mkdir(exist_ok=True)
    files={'cgwb_quarterly':sorted(f for f in RAW.glob('cgwb_*.csv') if not f.name.startswith('cgwb_tel_')),
           'cgwb_six_hourly':sorted(RAW.glob('cgwb_tel_*.csv')),
           'kgwa_manual_monthly':sorted(RAW.glob('kgwa_*.csv')),
           'kgwa_six_hourly':sorted((OUT/'state_telemetry_raw').glob('*.csv'))}
    inventories=[];manifest=[];data={}
    for network,paths in files.items():
        if not paths:raise ValueError(f'Missing source files for {network}')
        d,meta=read_parts(paths,network);data[network]=d;manifest.extend(meta)
        if len(d):d.to_csv(OUT/f'{network}_coordinate_box.csv',index=False);inventories.append(inventory(d))
    inv=pd.concat(inventories,ignore_index=True);inv.to_csv(OUT/'coordinate_box_station_inventory.csv',index=False)
    pd.DataFrame(manifest).to_csv(OUT/'source_audit.csv',index=False)

    original=pd.read_csv(DATA/'original_groundwater_observations.csv',dtype={'station_id':str},parse_dates=['date'])
    anchors=original.drop_duplicates('station_id')[['station_id','station_name','lat','lon','well_type']];anchors=anchors.merge(original.groupby('station_id').date.max().rename('last_original'),on='station_id')
    nearest=[]
    for a in anchors.itertuples():
        x=inv.copy();x['anchor_station_id']=a.station_id;x['anchor_name']=a.station_name;x['distance_km']=haversine(a.lat,a.lon,x.lat,x.lon);x['last_original']=a.last_original
        x['reported_after_original']=x.last_report.dt.normalize().gt(a.last_original.normalize())
        x['identity_status']=np.where(x.distance_km.le(.025),'coordinate_close_verify_sensor_identity',np.where(x.distance_km.le(.5),'nearby_unverified_identity','distinct_nearby_station'))
        nearest.append(x.sort_values('distance_km'))
    nr=pd.concat(nearest,ignore_index=True);nr.to_csv(OUT/'distance_from_original_wells.csv',index=False)
    nr[nr.anchor_name.isin(['Kengeri1','Hejjala'])&nr.reported_after_original].sort_values(['anchor_name','distance_km']).to_csv(OUT/'kengeri_hejjala_nearby_newer_candidates.csv',index=False)

    # Examine new CGWB telemetry against nearby old wells using coordinates only;
    # same calendar day differences are evidence against blindly concatenating.
    tel=data['cgwb_six_hourly'];review=[];daily=[]
    for t in inv[inv.network.eq('cgwb_six_hourly')].itertuples():
        a=anchors.copy();a['distance_km']=haversine(t.lat,t.lon,a.lat,a.lon);a=a.sort_values('distance_km').iloc[0]
        z=tel[tel.station_key.eq(t.station_key)].copy();z['day']=z.date.dt.normalize()
        y=z.groupby('day',as_index=False).reported_value_m.median()
        x=y.merge(original[original.station_id.eq(a.station_id)][['date','depth_to_water_m']],left_on='day',right_on='date')
        x['telemetry_station']=t.station_name;x['original_station']=a.station_name;x['distance_km']=a.distance_km
        x['negated_value_minus_manual_m']=-x.reported_value_m-x.depth_to_water_m
        daily.append(x)
        review.append(dict(telemetry_station=t.station_name,lat=t.lat,lon=t.lon,raw_rows=len(z),last_report=t.last_report,nearest_original=a.station_name,distance_km=a.distance_km,overlap_days=len(x),
                           mean_abs_difference_if_negated=float(x.negated_value_minus_manual_m.abs().mean()) if len(x) else None,
                           identity_status='candidate_only_no_merge',datum_status='signed_value_datum_unverified'))
    pd.DataFrame(review).to_csv(OUT/'cgwb_telemetry_identity_review.csv',index=False)
    if daily:pd.concat(daily,ignore_index=True).to_csv(OUT/'cgwb_telemetry_same_day_overlap.csv',index=False)
    # Rebuild exact-box state telemetry coverage using true ISO versus DD-MM
    # timestamp formats and reject conflicts rather than average them silently.
    state=data['kgwa_six_hourly'].copy()
    state['rejection_reason']=np.where(state.date.isna()|state.reported_value_m.isna()|state.reported_value_m.lt(0),'missing_or_negative_value_or_invalid_date','')
    valid=state[state.rejection_reason.eq('')].copy();reject=state[~state.rejection_reason.eq('')].copy()
    conflict=valid.groupby(['station_key','date']).reported_value_m.transform('nunique').gt(1)
    cc=valid[conflict].copy();cc['rejection_reason']='conflicting_same_timestamp';reject=pd.concat([reject,cc],ignore_index=True)
    valid=valid[~conflict].drop_duplicates(['station_key','date']).copy()
    valid.to_csv(OUT/'kgwa_six_hourly_valid_coordinate_box.csv',index=False);reject.to_csv(OUT/'kgwa_six_hourly_rejected_coordinate_box.csv',index=False)
    valid['day']=valid.date.dt.normalize()
    dday=valid.groupby(['station_key','code','day'],as_index=False).agg(reported_depth_m=('reported_value_m','median'),n_samples=('reported_value_m','size'),lat=('lat','median'),lon=('lon','median'))
    dday['month']=dday.day.dt.to_period('M').dt.start_time
    mm=dday.groupby(['station_key','code','month'],as_index=False).agg(reported_depth_m=('reported_depth_m','median'),days=('day','size'),first_day=('day','min'),last_day=('day','max'),n_samples=('n_samples','sum'))
    mm['span_days']=(mm.last_day-mm.first_day).dt.days;mm['qualifies']=mm.days.ge(10)&mm.span_days.ge(20)&mm.month.lt('2026-11-01')
    dday.to_csv(OUT/'kgwa_six_hourly_daily_coordinate_box.csv',index=False);mm.to_csv(OUT/'kgwa_six_hourly_monthly_coverage_coordinate_box.csv',index=False)
    # A state telemetry W-prefixed ID directly matches a legacy CGWB station
    # identifier, without using any station name. Keep its sensor observations
    # separate until agency and datum details are confirmed.
    id_matches=valid[valid.code.str.startswith('W')].copy()
    id_matches['original_station_id']=id_matches.code.str.removeprefix('W');id_matches=id_matches.merge(anchors[['station_id','station_name','lat','lon','last_original']],left_on='original_station_id',right_on='station_id',suffixes=('','_original'),how='inner',validate='many_to_one')
    id_matches['distance_km']=haversine(id_matches.lat,id_matches.lon,id_matches.lat_original,id_matches.lon_original)
    ids=[];overlap=[];cross_stats=[]
    if len(id_matches):
        for sid,g in id_matches.groupby('original_station_id'):
            ids.append(dict(original_id=sid,reported_state_code=g.code.iloc[0],original_station_name=g.station_name_original.iloc[0],distance_km=float(g.distance_km.max()),valid_rows=len(g),first=g.date.min(),last=g.date.max(),
                            evidence='identical_numeric_id_after_W_prefix_and_coordinates; sensor/datum not independently verified'))
            # Compare state depth and nearest CGWB telemetry on shared days.
            q=g.groupby(g.date.dt.normalize()).reported_value_m.median().rename('state_depth_m').reset_index().rename(columns={'date':'day'})
            candidates=inv[inv.network.eq('cgwb_six_hourly')].copy();candidates['dist']=haversine(g.lat.iloc[0],g.lon.iloc[0],candidates.lat,candidates.lon)
            if len(candidates) and candidates.dist.min()<=.5:
                t=candidates.loc[candidates.dist.idxmin()];z=tel[tel.station_key.eq(t.station_key)].groupby(tel.loc[tel.station_key.eq(t.station_key),'date'].dt.normalize()).reported_value_m.median().rename('cgwb_signed_m').reset_index().rename(columns={'date':'day'})
                x=q.merge(z,on='day');x['station_id']=sid;x['cgwb_sensor']=t.station_name;x['state_sensor']=g.code.iloc[0];x['difference_if_negated_m']=x.state_depth_m+x.cgwb_signed_m;overlap.append(x)
        pd.DataFrame(ids).to_csv(OUT/'direct_original_id_matches.csv',index=False)
        id_matches.to_csv(OUT/'direct_original_id_telemetry_observations.csv',index=False)
        if overlap:
            compared=pd.concat(overlap,ignore_index=True);compared.to_csv(OUT/'cross_network_telemetry_same_day.csv',index=False)
            for sid,g in compared.groupby('station_id'):
                cross_stats.append(dict(original_station_id=sid,overlap_days=len(g),mean_abs_difference_m=float(g.difference_if_negated_m.abs().mean()),max_abs_difference_m=float(g.difference_if_negated_m.abs().max()),correlation=float(g.state_depth_m.corr(-g.cgwb_signed_m))))
    # Signed levels align extremely closely with positive state measurements at
    # the same-ID Bang Uni site. Exclude ambiguous nonnegative CGWB readings;
    # keep an explicit separate sensor ID and evidence grade. The Thal sensor's
    # datum is only provisionally supported by four manual overlap dates.
    proposed=tel[tel.reported_value_m.lt(0)&tel.date.notna()].copy();proposed['candidate_depth_m']=-proposed.reported_value_m
    proposed['normalization_evidence']=np.where(proposed.station_name.eq('Bang Uni Ars Ls_1'),'cross_network_same_ID_overlap_supports_negation','provisional_negation_manual_overlap_only')
    proposed['use']='separate_sensor_candidate_not_merged_into_manual_history';proposed.to_csv(OUT/'cgwb_telemetry_candidate_depths.csv',index=False)
    proposed['day']=proposed.date.dt.normalize();cd=proposed.groupby(['station_key','station_name','day'],as_index=False).agg(candidate_depth_m=('candidate_depth_m','median'),n_samples=('candidate_depth_m','size'))
    cd['month']=cd.day.dt.to_period('M').dt.start_time
    cm=cd.groupby(['station_key','station_name','month'],as_index=False).agg(candidate_depth_m=('candidate_depth_m','median'),days=('day','size'),first_day=('day','min'),last_day=('day','max'),n_samples=('n_samples','sum'))
    cm['span_days']=(cm.last_day-cm.first_day).dt.days;cm['qualifies']=cm.days.ge(10)&cm.span_days.ge(20)&cm.month.lt('2026-11-01')
    cd.to_csv(OUT/'cgwb_telemetry_candidate_daily.csv',index=False);cm.to_csv(OUT/'cgwb_telemetry_candidate_monthly_coverage.csv',index=False)
    a=dict(bounds=BOUNDS,study_scope='coordinate rectangle, not watershed boundary',network_summary=inv.groupby('network').agg(station_keys=('station_key','nunique'),raw_rows=('rows','sum')).to_dict('index'),
           cgwb_new_telemetry_candidates=review,direct_original_id_matches=ids,cross_network_overlap=cross_stats,cgwb_candidate_normalized_rows=len(proposed),qualified_cgwb_candidate_months=int(cm.qualifies.sum()),valid_state_telemetry_rows=len(valid),qualified_state_telemetry_months=int(mm.qualifies.sum()),state_telemetry_query='district prefilter, no station-name or basin filter; exact numeric coordinates applied thereafter',
           note='Raw reports are not automatically usable depth targets. Original station identities and CGWB telemetry sign conventions require verification. Missing/suspicious values remain raw.')
    (OUT/'audit.json').write_text(json.dumps(a,indent=2,default=str),encoding='utf-8');print(json.dumps(a,indent=2,default=str))
    print(nr[nr.anchor_name.isin(['Kengeri1','Hejjala'])&nr.reported_after_original].sort_values(['anchor_name','distance_km']).groupby('anchor_name').head(6)[['anchor_name','network','station_name','distance_km','rows','last_report','last_nonnegative']].to_string(index=False))


if __name__=='__main__':main()
