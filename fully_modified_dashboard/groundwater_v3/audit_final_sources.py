"""Cross-check user's third data source against existing quarterly observations.

The atlas date field is a seasonal round date; exact day may differ from the
individual NWDP acquisition date. Match by coordinate-and-round, never append
same-round duplicates. Quarantine records with conflicting identities/values.
"""
from pathlib import Path
import json
import re
import numpy as np
import pandas as pd
from bbox_audit import haversine,in_box
from seasonal_v3 import SEASON

ROOT=Path(__file__).resolve().parent;OUT=ROOT/'final_sources';RAW=OUT/'raw';DATA=ROOT/'data'


def key(s):return re.sub('[^a-z0-9]','',str(s).lower())


def load_and_audit():
    a=pd.read_csv(RAW/'living_atlas_coordinate_box_raw.csv',parse_dates=['date']);a=a.rename(columns={'long':'lon','dwl_mbgl':'atlas_depth_m','village':'atlas_name','date':'round_date'})
    a['year']=a.round_date.dt.year;a['nominal_season']=a.round_date.dt.month.map(SEASON)
    assert in_box(a).all() and a.objectid.is_unique and a.atlas_depth_m.notna().all()
    assert (abs(a.geometry_lon-a.lon)<1e-5).all() and (abs(a.geometry_lat-a.lat)<1e-5).all()
    original=pd.read_csv(DATA/'quarterly_observations.csv',dtype={'station_id':str},parse_dates=['date']);original['year']=original.date.dt.year;original['nominal_season']=original.date.dt.month.map(SEASON)
    ref=original.groupby('station_id',as_index=False).agg(station_name=('station_name','first'),lat=('lat','median'),lon=('lon','median'),scope=('scope','first'),old_last=('date','max'))
    rows=[]
    for r in a.itertuples():
        s=ref.copy();s['distance_km']=haversine(r.lat,r.lon,s.lat,s.lon);s=s.sort_values('distance_km');near=s[s.distance_km.le(.025)]
        row=r._asdict();row.update(station_id=None,existing_station_name=None,distance_m=float(s.distance_km.iloc[0]*1000),status='no_unique_coordinate_match',old_last=None,matched_round_rows=0,depth_difference_m=np.nan,old_depth_m=np.nan,old_date=None)
        if len(near)!=1:rows.append(row);continue
        z=near.iloc[0];row.update(station_id=z.station_id,existing_station_name=z.station_name,scope=z.scope,old_last=z.old_last,distance_m=float(z.distance_km*1000),name_consistent=key(z.station_name)==key(r.atlas_name))
        g=original[(original.station_id.eq(z.station_id))&(original.year.eq(r.year))&original.nominal_season.eq(r.nominal_season)]
        other_ids=s[s.distance_km.le(1.)&s.station_id.ne(z.station_id)].station_id
        other=original[original.station_id.isin(other_ids)&original.year.eq(r.year)&original.nominal_season.eq(r.nominal_season)]
        identical_near=other[(other.depth_to_water_m-r.atlas_depth_m).abs().le(.01)]
        row['nearby_other_exact_value_ids']='|'.join(identical_near.station_id.unique())
        if g.empty:
            row['status']='possible_new_round' if identical_near.empty else 'possible_cross_station_misassignment'
        else:
            residual=(g.depth_to_water_m-r.atlas_depth_m).abs();v=g.loc[residual.idxmin()];diff=float(r.atlas_depth_m-v.depth_to_water_m)
            row.update(matched_round_rows=len(g),depth_difference_m=diff,old_depth_m=v.depth_to_water_m,old_date=v.date)
            row['status']='same_round_exact_or_rounded' if abs(diff)<=.055 else 'same_round_conflicting_value'
            if row['status']=='same_round_conflicting_value' and not identical_near.empty:row['status']='possible_cross_station_misassignment'
        rows.append(row)
    result=pd.DataFrame(rows);result.to_csv(OUT/'atlas_round_overlap_audit.csv',index=False)
    # Historical evidence of station linkage: same site and repeat agreement.
    checks=[]
    for name,g in result.groupby(['atlas_name','lat','lon'],dropna=False):
        common=g[g.matched_round_rows.gt(0)];good=int(common.status.eq('same_round_exact_or_rounded').sum());n=len(common)
        checks.append(dict(atlas_name=name[0],lat=name[1],lon=name[2],atlas_rows=len(g),station_id=g.station_id.iloc[0],existing_station_name=g.existing_station_name.iloc[0],
                           overlapping_rounds=n,agreeing_rounds=good,agreement=(good/n if n else np.nan),new_rounds=int(g.status.eq('possible_new_round').sum()),
                           cross_station_match_count=int(g.status.eq('possible_cross_station_misassignment').sum()),source_last=g.round_date.max()))
    check=pd.DataFrame(checks);check.to_csv(OUT/'station_link_evidence.csv',index=False)
    result=result.merge(check[['atlas_name','lat','lon','overlapping_rounds','agreeing_rounds','agreement','cross_station_match_count']],on=['atlas_name','lat','lon'],validate='many_to_one')
    new=result[result.status.eq('possible_new_round')].copy()
    # Only use corroborated identity for a provisional new-season record, never
    # treat the atlas round date as an actual acquisition timestamp.
    eligible=(new.agreeing_rounds.ge(3)&new.agreement.ge(.8)&new.cross_station_match_count.eq(0))
    new['disposition']=np.where(eligible,'source_qualified_provisional_seasonal_reference','hold_for_primary_record_verification')
    new['date_basis']='published_season_round_not_confirmed_measurement_day'
    new['after_existing_latest_round']=new.round_date.dt.to_period('M').gt(pd.to_datetime(new.old_last).dt.to_period('M'))
    new.to_csv(OUT/'atlas_new_round_candidates.csv',index=False)
    return a,result,check,new


def acre_audit(a):
    b=pd.read_csv(RAW/'acrekey_premonsoon_wells.csv');geo=json.loads((RAW/'acrekey_premonsoon_wells.geojson').read_text())
    b=b.rename(columns={'latitude':'lat','longitude':'lon','cgwb_station_name':'atlas_name'});local=b[in_box(b)].copy()
    rows=[]
    for r in local.itertuples():
        for year in (2014,2019,2024,2025):
            val=getattr(r,f'pre_monsoon_may_{year}_mbgl');
            if not np.isfinite(val):continue
            z=a[a.lat.eq(r.lat)&a.lon.eq(r.lon)&a.year.eq(year)&a.nominal_season.eq('May')]
            rows.append(dict(atlas_name=r.atlas_name,lat=r.lat,lon=r.lon,year=year,acre_depth_m=val,atlas_rows=len(z),atlas_depth_m=z.atlas_depth_m.iloc[0] if len(z)==1 else np.nan,
                             matches_atlas=bool(len(z)==1 and abs(z.atlas_depth_m.iloc[0]-val)<=.005)))
    pd.DataFrame(rows).to_csv(OUT/'acrekey_exact_box_overlap.csv',index=False)
    local.to_csv(OUT/'acrekey_exact_box_wells.csv',index=False)
    return dict(csv_wells=len(b),geojson_features=len(geo.get('features',[])),box_wells=len(local),box_reported_measurements=len(rows),matching_atlas_rows=sum(x['matches_atlas'] for x in rows))


def main():
    a,result,sites,new=load_and_audit();acre=acre_audit(a)
    manifest=json.loads((OUT/'source_manifest.json').read_text());newest=new[new.after_existing_latest_round].copy();newest.to_csv(OUT/'after_latest_manual_round_candidates.csv',index=False)
    telemetry=pd.read_csv(ROOT/'bbox_audit/cgwb_six_hourly_coordinate_box.csv')
    datum=telemetry.groupby('station_name',as_index=False).agg(reported_RL_MSL=('RL_MSL','first'),distinct_RL_MSL_values=('RL_MSL','nunique'),records=('RL_MSL','size'))
    datum['use']='reference metadata only; elevation and measurement datum not independently verified; do not infer hydraulic head'
    datum.to_csv(OUT/'telemetry_reference_level_metadata.csv',index=False)
    report=dict(nw_dp_verified_same_snapshots=bool(all(x.get('already_used_snapshot',False) for x in manifest['user_resources'][:2])),
                atlas_rows=len(a),atlas_coordinate_sites=len(sites),statuses=result.status.value_counts().to_dict(),
                acrekey=acre,provisional_new_rounds=int(new.disposition.eq('source_qualified_provisional_seasonal_reference').sum()),
                newest_round_candidates=newest[['atlas_name','existing_station_name','round_date','atlas_depth_m','disposition']].to_dict('records'),
                telemetry_reference_level_metadata=datum.to_dict('records'),
                note='Preserve original manual tables; comparable round is a potential duplicate, not a fresh acquisition. Do not treat a secondary republished date as an exact observed timestamp. No change to historical test denominator.')
    (OUT/'audit.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8');print(json.dumps(report,indent=2,default=str));print(sites.to_string(index=False));print(new[['atlas_name','round_date','atlas_depth_m','disposition','after_existing_latest_round']].to_string(index=False))


if __name__=='__main__':main()
