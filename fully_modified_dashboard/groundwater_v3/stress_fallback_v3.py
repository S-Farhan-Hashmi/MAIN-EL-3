"""Retain V2 fixed labels where available, extend coverage using train-only history.

This is a threshold/coverage extension, not an independently verified stress
classifier. A label assigned with fallback has different evidence strength.
Use V2 raw probabilities/labels for supported groups to avoid degrading them.
"""
import json
import numpy as np
import pandas as pd
from seasonal_v3 import ROOT,DATA,panel,cls_metrics

OUT=ROOT/'stress_fallback_results'


def compute_thresholds(training):
    rows=[]
    for sid,g in training.groupby('station_id'):
        overall=g.depth.to_numpy()
        for season in ('Jan','May','Aug','Nov'):
            a=g[g.season.eq(season)].depth.to_numpy();n=len(a)
            if n>=8:
                q=np.quantile(a,[.75,.9]);rule='legacy_station_season';grade='standard'
            elif len(overall)>=8 and n>=3:
                w=n/(n+4.);q=w*np.quantile(a,[.75,.9])+(1-w)*np.quantile(overall,[.75,.9]);rule='shrinkage_station_season';grade='limited'
            elif len(overall)>=12:
                q=np.quantile(overall,[.75,.9]);rule='station_all_season_fallback';grade='limited'
            else:q=[np.nan,np.nan];rule='unknown_insufficient_history';grade='unknown'
            rows.append(dict(station_id=sid,season=season,watch_v3=q[0],critical_v3=q[1],threshold_rule=rule,evidence_grade=grade,n_season=n,n_station=len(overall)))
    return pd.DataFrame(rows)


def tail_prob(depth,lo,mid,hi):
    if not np.isfinite([depth,lo,mid,hi]).all():return np.nan
    lo,mid,hi=sorted([lo,mid,hi]);lo=min(lo,mid-1e-6);hi=max(hi,mid+1e-6)
    xs=np.array([2*lo-mid,lo,mid,hi,2*hi-mid]);ys=np.array([0,.1,.5,.9,1.])
    return float(1-np.interp(depth,xs,ys))


def label(depth,watch,crit):
    if not np.isfinite(watch) or not np.isfinite(crit):return 'unknown'
    if depth>=crit:return 'critical'
    if depth>=watch:return 'watch'
    return 'safe'


def score(z,model,ref,pred):
    a=z[ref];p=z[pred];k=a.ne('unknown')&p.ne('unknown');n=int(k.sum())
    y=a.eq('critical').astype(float).where(k,np.nan).to_numpy();f=p.eq('critical').astype(float).where(k,np.nan).to_numpy()
    m=cls_metrics(y,f,.5);m['brier']=np.nan
    return dict(model=model,n_total=len(z),**m)


def main():
    OUT.mkdir(exist_ok=True)
    raw=pd.read_csv(DATA/'quarterly_observations.csv',dtype={'station_id':str},parse_dates=['date'])
    p=panel(raw[raw.scope.eq('original_8_wells')]);train=p[p.available_date.lt('2013-01-01')]
    th=compute_thresholds(train);th['threshold_cutoff']='2012-12-31';th.to_csv(OUT/'thresholds_frozen_pre2013.csv',index=False)
    # If the original training-era history is insufficient, use only the
    # historical calibration-era observations available before the 2021 test.
    # Keep this as a separately flagged, lower-evidence threshold extension.
    recent=compute_thresholds(p[p.available_date.lt('2021-01-01')]);recent['threshold_cutoff']='2020-12-31'
    recent['threshold_rule']='pre2021_'+recent.threshold_rule;recent['evidence_grade']=np.where(recent.critical_v3.notna(),'limited','unknown')
    supported=th[th.critical_v3.notna()].copy();remaining=recent.merge(supported[['station_id','season']],on=['station_id','season'],how='left',indicator=True)
    remaining=remaining[remaining._merge.eq('left_only')].drop(columns='_merge')
    th=pd.concat([supported,remaining],ignore_index=True);th.to_csv(OUT/'thresholds_frozen_pre2021_extended.csv',index=False)
    d=pd.read_csv(DATA/'original_v2_stress_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
    d=d.merge(th,on=['station_id','season'],how='left',validate='many_to_one')
    known=d.actual_label.ne('unknown')
    # Preserve original reference thresholds and decisions exactly for supported groups.
    d.loc[known,'watch_v3']=d.loc[known,'watch_threshold_m'];d.loc[known,'critical_v3']=d.loc[known,'critical_threshold_m']
    d.loc[known,'threshold_rule']='legacy_station_season';d.loc[known,'evidence_grade']='standard'
    d.loc[known,'threshold_cutoff']='2012-12-31'
    d['reference_v3']=[label(r.target_depth_m,r.watch_v3,r.critical_v3) for r in d.itertuples()]
    assert d.loc[known,'reference_v3'].eq(d.loc[known,'actual_label']).all()
    d['persistence_v3']=[label(r.depth_now,r.watch_v3,r.critical_v3) for r in d.itertuples()]
    d['p_critical_v3']=[tail_prob(r.critical_v3,r.q10,r.q50,r.q90) for r in d.itertuples()]
    d['p_watch_v3']=[tail_prob(r.watch_v3,r.q10,r.q50,r.q90) for r in d.itertuples()]
    def forecast(r):
        if not np.isfinite(r.p_critical_v3):return 'unknown'
        if r.p_critical_v3>=.5:return 'critical'
        if r.p_watch_v3>=.5 or r.p_critical_v3>=.2:return 'watch'
        return 'safe'
    d['forecast_v3']=[forecast(r) for r in d.itertuples()]
    d.loc[known,'forecast_v3']=d.loc[known,'forecast_label_raw']
    d.loc[known,'p_critical_v3']=d.loc[known,'p_critical'];d.loc[known,'p_watch_v3']=d.loc[known,'p_watch']
    scores=[]
    for scope,z in [('identical_V2_known_labels',d[known]),('newly_supported_labels_only',d[~known]),('expanded_proxy_labels',d)]:
        for name,ref,pr in [('v2_hysteresis','actual_label','forecast_label'),('v2_raw','actual_label','forecast_label_raw'),('v3_raw_with_fallback','reference_v3','forecast_v3'),('persistence_same_extended_labels','reference_v3','persistence_v3')]:
            scores.append(dict(scope=scope,**score(z,name,ref,pr)))
    pd.DataFrame(scores).to_csv(OUT/'same_label_and_coverage_metrics.csv',index=False);d.to_csv(OUT/'predictions.csv',index=False)
    audit=dict(n_total=len(d),legacy_known=int(known.sum()),extended_known=int(d.reference_v3.ne('unknown').sum()),
               new_labels=int((~known&d.reference_v3.ne('unknown')).sum()),legacy_critical=int(d.actual_label.eq('critical').sum()),
               extended_critical=int(d.reference_v3.eq('critical').sum()),new_critical=int((~known&d.reference_v3.eq('critical')).sum()),
               notes=['Frozen pre-2013 estimates retained where supported; pre-2021 calibration-period history extends only unsupported groups. Known V2 labels and pre-hysteresis decisions preserved exactly.',
                      'Fallback labels use limited evidence and are not official groundwater stress categories.',
                      'Raw vs hysteresis was compared after observing the old test; validate prospectively before deployment.'])
    (OUT/'audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8');print(json.dumps(audit,indent=2));print(pd.DataFrame(scores).to_string(index=False))


if __name__=='__main__':main()
