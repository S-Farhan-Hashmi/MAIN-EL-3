"""Observed recent-depth screening, separate from the frozen V2/V3 forecast models.

No official groundwater-stress class is inferred from a water-level observation.
Each source/identity/coordinate series is separate. Historical thresholds use only
pre-2026 observations; current results have explicit freshness and support gates.
"""
from pathlib import Path
from collections import defaultdict
from datetime import date
import json, csv, argparse
import numpy as np
import pandas as pd
from shapely.geometry import shape, Point
from source_dates import parse_nwdp_dates

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'current_stress'
RAW=OUT/'raw'
POLYS={f['properties']['watershed_id']:shape(f['geometry']) for f in json.loads((ROOT.parent/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))['features']}
LOOKUP={}
def locate(lat,lon):
    k=(lat,lon)
    if k not in LOOKUP:
        matches=[wid for wid,p in POLYS.items() if p.covers(Point(lon,lat))]
        LOOKUP[k]=matches[0] if len(matches)==1 else None
    return LOOKUP[k]

def load_rows(path,source,name_col,lat_col,lon_col,date_col,value_col):
    df=pd.read_csv(path,dtype=str,encoding='utf-8-sig')
    df=pd.DataFrame({'name':df[name_col].str.strip(),'lat':pd.to_numeric(df[lat_col],errors='coerce'),
        'lon':pd.to_numeric(df[lon_col],errors='coerce'),'timestamp':parse_nwdp_dates(df[date_col]),
        'raw_value':pd.to_numeric(df[value_col],errors='coerce')})
    df=df.dropna(subset=['name','lat','lon','timestamp','raw_value'])
    df['watershed_id']=[locate(a,b) for a,b in zip(df.lat,df.lon)]
    df=df[df.watershed_id.notna()].copy()
    df['source']=source
    df['sensor_key']=[f'{source}:{n}:{a:.6f}:{b:.6f}' for n,a,b in zip(df.name,df.lat,df.lon)]
    df['file']=path.name
    return df

def collect():
    frames=[]
    # Separate the new standardized named series from the older station-code feed.
    # Even nearby coordinates do not establish a common measurement datum.
    for file in ('kgwa_normalized_2021_2025.csv','kgwa_normalized_2026.csv'):
        frames.append(load_rows(RAW/file,'KGWA standardized','Station','Latitude','Longitude','Data Acquisition Time','Groundwater Level Telemetry 6 Hourly (meter)'))
    for path in sorted((ROOT/'bbox_audit/state_telemetry_raw').glob('state_telemetry_*.csv')):
        if '2026' in path.name:continue
        frames.append(load_rows(path,'KGWA station code','Station Code','Latitude','Longitude','Monitoring Date','Ground Water Level'))
    # The earlier corridor extraction has a wider nearby box than the exact old audit.
    # Identical same-source duplicates are removed below; contradictory duplicates are withheld.
    for path in sorted((ROOT/'raw').glob('telemetry_*_local.csv')):
        if '2026' in path.name:continue
        frames.append(load_rows(path,'KGWA station code','Station Code','Latitude','Longitude','Monitoring Date','Ground Water Level'))
    for file in ('kgwa_legacy_state_2026_1.csv','kgwa_legacy_state_2026_2.csv'):
        frames.append(load_rows(RAW/file,'KGWA station code','Station Code','Latitude','Longitude','Monitoring Date','Ground Water Level'))
    frames.append(load_rows(ROOT/'bbox_audit/cgwb_six_hourly_coordinate_box.csv','CGWB signed telemetry','station_name','lat','lon','date','reported_value_m'))
    frames.append(load_rows(RAW/'cgwb_2026.csv','CGWB signed telemetry','Station','Latitude','Longitude','Data Acquisition Time','Groundwater Level Telemetry 6 Hourly (meter)'))
    data=pd.concat(frames,ignore_index=True)
    # Reconcile sub-metre coordinate rounding of the same legacy station code,
    # only if all variants are in the same watershed. Never join different codes.
    data['coordinate_variants']=1
    for _,g in data[data.source.eq('KGWA station code')].groupby('name'):
        coords=g[['lat','lon']].drop_duplicates()
        if len(coords)>1 and g.watershed_id.nunique()==1 and (coords.lat.max()-coords.lat.min())<=.00001 and (coords.lon.max()-coords.lon.min())<=.00001:
            last=g.sort_values('timestamp').iloc[-1]
            data.loc[g.index,'sensor_key']=last.sensor_key
            data.loc[g.index,'lat']=last.lat
            data.loc[g.index,'lon']=last.lon
            data.loc[g.index,'coordinate_variants']=len(coords)
    return data

def label(depth,p75,p90):
    return 'elevated' if depth>=p90 else 'watch' if depth>=p75 else 'within_range'

def finite(value):
    return None if value is None or not np.isfinite(value) else float(value)

def baseline_windows(rolling,month):
    # All reference observations and windows end before 2026.
    hist=rolling[(rolling.index.year<=2025)&(rolling.index.month==month)].dropna()
    years=[int(y) for y,n in hist.groupby(hist.index.year).size().items() if n>=15]
    return hist[hist.index.year.isin(years)],years

def screen(g,asof):
    row=g.iloc[0];key=row.sensor_key
    source=row.source
    g=g[g.timestamp.le(asof+pd.Timedelta(days=1)-pd.Timedelta(microseconds=1))].copy()
    identity={'sensor_key':key,'station_name':row['name'],'source':source,'lat':float(row.lat),'lon':float(row.lon),'watershed_id':row.watershed_id}
    result={**identity,'status':'unknown','class':'unknown','raw_rows':int(len(g)),
            'latest_raw_day':str(g.timestamp.max().date()) if len(g) else None,
            'coordinate_variants':int(row.get('coordinate_variants',1)),
            'latest_day':None,'age_days':None,'latest_depth_m':None,'current_median_m':None,
            'recent_observed_days':0,'reference_years':[],'baseline_windows':0,
            'p75_m':None,'p90_m':None,'stability':'not_assessed','baseline_sign_share':None,
            'sign_convention':None,'valid_daily_days':0,'rejected_rows':0}
    # 0, repeated +/-0.05 and out-of-screen-range values are withheld. The upper
    # guard is deliberately broad (200m) rather than a regional physical limit.
    h=g[g.raw_value.abs().between(.1,200)].copy()
    old=h[h.timestamp.lt(pd.Timestamp('2026-01-01'))]
    if not len(old):
        result['reason']='No valid pre-2026 history for this exact sensor identity.'
        return result,[]
    if source=='KGWA station code': sign=1
    elif source=='CGWB signed telemetry': sign=-1
    else: sign=1 if (old.raw_value>0).mean()>=.5 else -1
    sign_share=float((old.raw_value*sign>0).mean())
    recent_raw=h[h.timestamp.ge(pd.Timestamp('2026-01-01'))]
    year_share=float((recent_raw.raw_value*sign>0).mean()) if len(recent_raw) else 0
    result['baseline_sign_share']=sign_share
    if sign_share<.95 or len(recent_raw) and year_share<.95:
        result['reason']='Historical and/or 2026 reported signs are inconsistent; depth convention is not defensible.'
        return result,[]
    result['sign_convention']='positive depth convention' if sign==1 else 'negated signed level; provisional depth magnitude'
    h=h[h.raw_value*sign>0].copy();h['depth_m']=h.raw_value*sign
    # Keep same timestamp only if all duplicates agree. No cross-network splicing.
    bytime=h.groupby('timestamp').depth_m.agg(['min','max','median'])
    bytime=bytime[(bytime['max']-bytime['min'])<=.05]
    daily=bytime['median'].groupby(bytime.index.normalize()).agg(['median','size'])
    daily=daily[daily['size']>=2]['median'].sort_index()
    result['valid_daily_days']=int(len(daily)); result['rejected_rows']=int(len(g)-len(h))
    if daily.empty:
        result['reason']='No day contains at least two agreeing valid readings.'
        return result,[]
    latest=daily.index[-1]
    age=int((asof-latest).days)
    result.update(latest_day=latest.date().isoformat(),age_days=age,latest_depth_m=float(daily.iloc[-1]))
    current=daily[daily.index>=latest-pd.Timedelta(days=6)]
    result['recent_observed_days']=int(len(current))
    if age>7:
        result['reason']='Latest qualified daily observation is older than seven days.'
        return result,[]
    if len(current)<3:
        result['reason']='Fewer than three qualified daily observations in the latest seven-day window.'
        return result,[]
    med=float(current.median());result['current_median_m']=med
    rolling=daily.reindex(pd.date_range(daily.index[0],latest,freq='D')).rolling(7,min_periods=3).median()
    hist,years=baseline_windows(rolling,latest.month)
    result.update(reference_years=years,baseline_windows=int(len(hist)))
    if len(years)<2 or len(hist)<40:
        result['reason']='Insufficient same-calendar-month pre-2026 history (requires two years and 40 qualified rolling windows).'
        return result,[]
    p75,p90=map(float,np.quantile(hist,[.75,.90]))
    result.update(p75_m=p75,p90_m=p90)
    if p90-p75<.02:
        result['reason']='Reference thresholds are effectively tied; class discrimination is not reliable.'
        return result,[]
    cls=label(med,p75,p90)
    # Leave each reference year out: a change in class is explicit uncertainty,
    # not permission to promote a potentially unstable research signal.
    loo=[]
    for yr in years:
        alternative=hist[hist.index.year!=yr]
        q1,q2=np.quantile(alternative,[.75,.90])
        loo.append(label(med,q1,q2))
    result['stability']='stable' if all(x==cls for x in loo) else 'threshold_sensitive'
    result['candidate_class']=cls
    if result['stability']=='stable':
        result.update(status='available_research_screen',**{'class':cls},reason='Fresh measured seven-day median compared with frozen same-month historical thresholds; stable under reference-year omission. Not an official stress assessment.')
    else:
        result.update(status='threshold_sensitive',reason='The same measurement changes class when a reference year is omitted; show the candidate only as uncertain.')
    # Evaluate the stability of the threshold screen on held-out measured windows
    # in 2026. This is not predictive accuracy or independent hydrological validation.
    checks=[]
    for month in range(1,13):
        b,ys=baseline_windows(rolling,month)
        if len(ys)<2 or len(b)<40:continue
        q1,q2=np.quantile(b,[.75,.90]);hold=rolling[(rolling.index.year==2026)&(rolling.index.month==month)].dropna()
        if q2-q1<.02 or hold.empty:continue
        for t,value in hold.items():
            full=label(value,q1,q2);alts=[]
            for y in ys:
                v1,v2=np.quantile(b[b.index.year!=y],[.75,.90]);alts.append(label(value,v1,v2))
            checks.append({'sensor_key':key,'date':str(t.date()),'class':full,'stable':all(x==full for x in alts)})
    result['holdout_windows']=len(checks)
    result['holdout_stability_fraction']=float(np.mean([x['stable'] for x in checks])) if checks else None
    return result,checks

def manual_audit(asof):
    path=RAW/'kgwa_manual_2026.csv'
    data=load_rows(path,'KGWA monthly manual','Station Code','Latitude','Longitude','Monitoring Date','Ground Water \nLevel')
    data=data[data.timestamp.le(asof)]
    rows=[]
    for key,g in data.groupby('sensor_key'):
        g=g.sort_values('timestamp');latest=g.iloc[-1];valid=g[g.raw_value.gt(.05)&g.raw_value.le(200)]
        last=valid.iloc[-1] if len(valid) else None
        rows.append({'sensor_key':key,'watershed_id':latest.watershed_id,'latest_report_date':str(latest.timestamp.date()),
            'latest_report_value_m':float(latest.raw_value),'latest_qualified_positive_date':str(last.timestamp.date()) if last is not None else None,
            'qualified_within_45_days':bool(last is not None and (asof-last.timestamp.normalize()).days<=45),
            'invalid_minus_005_rows':int(np.isclose(g.raw_value,-.05).sum())})
    return rows

def main(asof):
    data=collect();asof=pd.Timestamp(asof)
    stations=[];checks=[]
    for key,g in data.groupby('sensor_key',sort=True):
        r,c=screen(g,asof);stations.append(r);checks.extend(c)
    levels={'within_range':0,'watch':1,'elevated':2}
    zones={}
    for wid in POLYS:
        all_sites=[s for s in stations if s['watershed_id']==wid]
        eligible=[s for s in all_sites if s['status']=='available_research_screen']
        worst=max(eligible,key=lambda s:levels[s['class']]) if eligible else None
        zones[wid]={'class':worst['class'] if worst else 'unknown','screened_sites':len(eligible),
            'uncertain_sites':sum(s['status']=='threshold_sensitive' for s in all_sites),
            'candidate_sites':len(all_sites),'evidence_sensor_keys':[s['sensor_key'] for s in eligible],
            'strongest_sensor_key':worst['sensor_key'] if worst else None,'official_stress':'unknown'}
    manual=manual_audit(asof)
    out={'as_of':str(asof.date()),'baseline_cutoff':'2025-12-31','method':'Observed seven-day median compared to same-month frozen P75/P90 historical depth proxy. Requires <=7 day age, >=3 days of >=2 observations, >=2 reference years and >=40 windows, consistent sign and stable leave-one-year-out class. No official/operational stress claim.',
        'stations':stations,'zones':zones,'manual_audit':manual,
        'counts':{'candidate_sensor_series':len(stations),'screened_sensor_series':sum(s['status']=='available_research_screen' for s in stations),
                  'screened_watersheds':sum(z['class']!='unknown' for z in zones.values()),
                  'uncertain_watersheds':sum(z['class']=='unknown' and z['uncertain_sites']>0 for z in zones.values()),
                  'holdout_windows':len(checks),'holdout_stable_fraction':float(np.mean([x['stable'] for x in checks])) if checks else None,
                  'manual_mapped_stations':len(manual),'manual_recent_qualified':sum(r['qualified_within_45_days'] for r in manual),
                  'manual_minus_005_rows':sum(r['invalid_minus_005_rows'] for r in manual)},
        'limitations':'The threshold classes are relative site-level depth indicators, not extraction/resource assessment, dry-well risk, a predicted stress class or an official watershed designation. Network identities and sign conventions remain separate; rolling windows overlap and the holdout stability check is descriptive.'}
    (OUT/'current_stress_summary.json').write_text(json.dumps(out,indent=2,allow_nan=False),encoding='utf8')
    pd.DataFrame(stations).to_csv(OUT/'current_stress_by_sensor.csv',index=False)
    pd.DataFrame(checks).to_csv(OUT/'holdout_threshold_stability.csv',index=False)
    pd.DataFrame(manual).to_csv(OUT/'manual_monthly_audit.csv',index=False)
    print(json.dumps(out['counts'],indent=2))
    for s in stations:
        print(s['station_name'],s['watershed_id'],s['source'],s['latest_day'],s['class'],s['status'],s['reason'])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--as-of',default='2026-11-29');a=p.parse_args();main(a.as_of)
