"""Apply the legacy-preserving stress extension to a V2 forecast handoff.

Users supply an existing V2-generated handoff. This utility does not generate
new groundwater levels and prevents old target dates being labeled live.
"""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
from stress_fallback_v3 import OUT,ROOT,tail_prob


def apply(frame,thresholds,as_of):
    as_of=pd.Timestamp(as_of)
    d=frame.copy();d['origin_date']=pd.to_datetime(d.origin_date);d['target_date']=pd.to_datetime(d.target_date)
    required={'station_id','season','origin_date','target_date','q10','q50','q90'}
    if not required.issubset(d):raise ValueError('Missing required V2 forecast handoff fields')
    if d.duplicated(['station_id','season','origin_date','target_date']).any():raise ValueError('Duplicate handoff forecasts')
    d=d.merge(thresholds,on=['station_id','season'],how='left',validate='many_to_one')
    rows=[]
    for r in d.itertuples():
        available=(pd.notna(r.origin_date) and pd.notna(r.target_date) and r.origin_date<=as_of<r.target_date and (as_of-r.origin_date).days<=400 and len([q for q in (r.q10,r.q50,r.q90) if np.isfinite(q)])==3)
        if not available:
            rows.append(dict(stress_label_v3='unknown',p_critical_v3=np.nan,p_watch_v3=np.nan,stress_extension_status='stale_or_invalid_forecast'));continue
        old=getattr(r,'forecast_label_raw','unknown')
        if old in ('safe','watch','critical'):
            rows.append(dict(stress_label_v3=old,p_critical_v3=getattr(r,'p_critical',np.nan),p_watch_v3=getattr(r,'p_watch',np.nan),stress_extension_status='legacy_supported_raw'));continue
        cutoff=pd.to_datetime(getattr(r,'threshold_cutoff',None),errors='coerce')
        if pd.isna(cutoff) or cutoff>r.origin_date:
            rows.append(dict(stress_label_v3='unknown',p_critical_v3=np.nan,p_watch_v3=np.nan,stress_extension_status='threshold_unavailable_at_origin'));continue
        pc=tail_prob(r.critical_v3,r.q10,r.q50,r.q90);pw=tail_prob(r.watch_v3,r.q10,r.q50,r.q90)
        label='unknown' if not np.isfinite(pc) else ('critical' if pc>=.5 else ('watch' if pw>=.5 or pc>=.2 else 'safe'))
        rows.append(dict(stress_label_v3=label,p_critical_v3=pc,p_watch_v3=pw,stress_extension_status='limited_fallback_evidence' if label!='unknown' else 'insufficient_history'))
    return pd.concat([d.reset_index(drop=True),pd.DataFrame(rows)],axis=1)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--handoff',type=Path,required=True);p.add_argument('--as-of',required=True);p.add_argument('--out',type=Path,default=ROOT/'stress_fallback_results/stress_handoff_extended.csv');a=p.parse_args()
    frame=pd.read_csv(a.handoff,dtype={'station_id':str});th=pd.read_csv(OUT/'thresholds_frozen_pre2021_extended.csv',dtype={'station_id':str})
    result=apply(frame,th,a.as_of);a.out.parent.mkdir(exist_ok=True,parents=True);result.to_csv(a.out,index=False);print(result.stress_extension_status.value_counts().to_dict())
