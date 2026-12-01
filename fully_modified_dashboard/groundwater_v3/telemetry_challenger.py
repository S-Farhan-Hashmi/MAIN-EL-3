"""Origin-causal 30/90-day telemetry forecasts and project stress proxies.

Retains the original seasonal hybrid. Does not splice sensors into manual well
histories, fabricate missing dates, or count the corroborating duplicate Bang
Uni state sensor as another independent target. Fixed-horizon targets are
observed daily medians; forecast origins overlap and are not independent trials.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor,HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.metrics import mean_absolute_error,mean_squared_error,r2_score,f1_score,precision_score,recall_score,brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from seasonal_v3 import rain_table,RAIN_FEATURES

ROOT=Path(__file__).resolve().parent;BBOX=ROOT/'bbox_audit';DATA=ROOT/'data';OUT=ROOT/'telemetry_results'
AS_OF=pd.Timestamp('2026-11-27');HORIZONS=(30,90)
FIT_END=pd.Timestamp('2025-06-30');TEST_START=pd.Timestamp('2026-01-01')
FOLDS=[('2024-04-01','2024-07-01'),('2024-07-01','2024-10-01'),('2024-10-01','2025-01-01'),('2025-01-01','2025-04-01')]
CORE=['Bang Uni Ars Ls_1','Thalaghattapurapz_1'];PROXIES=['010316','011116'];FOCUS=CORE+PROXIES
BASE=['depth_now','recent7_med','recent30_med','recent90_med','hist_med','hist_iqr','hist_n','recent30_n','prev_gap',
      'lag7','lag14','lag30','lag60','lag90','delta7','delta30','delta90','slope30','slope90',
      'depth_anomaly','seasonal_naive','seasonal_delta','target_sin','target_cos','origin_sin','origin_cos',
      'lat','lon','is_cgwb']
RAIN=BASE+RAIN_FEATURES
RISK=RAIN+['watch_threshold','critical_threshold','distance_to_critical','distance_to_watch']
BASELINES=['persistence','seasonal_naive','seasonal_delta','trend30']
ML=['ridge_history','ridge_rain','hgb_history','hgb_rain','hgb_history_blend','hgb_rain_blend']
POLICIES=[('baseline',n) for n in BASELINES]+[(s,n) for s in ('pooled','network') for n in ML]
RISK_POLICIES=['persistence','regression_median','logistic','hgb']


def load_daily():
    c=pd.read_csv(BBOX/'cgwb_telemetry_candidate_daily.csv',parse_dates=['day'])
    coord=pd.read_csv(BBOX/'cgwb_telemetry_identity_review.csv').set_index('telemetry_station')
    c['lat']=c.station_name.map(coord.lat);c['lon']=c.station_name.map(coord.lon)
    c=c.rename(columns={'candidate_depth_m':'depth_m','station_name':'sensor'});c['network']='cgwb';c['is_cgwb']=1
    c['evidence']=np.where(c.sensor.eq(CORE[0]),'strong_cross_network_sign_and_id_evidence_manual_datum_unverified','provisional_sign_and_coordinate_link_manual_datum_unverified')
    c['anchor_hint']=np.where(c.sensor.eq(CORE[0]),'Bang Uni Ars Ls','Thalaghattapurapz')
    # CHIRPS cell at original reported location is used for the corroborated Bang
    # sensor (CGWB coordinates are rounded). Thal has identical coordinates.
    c['rain_station_id']=np.where(c.sensor.eq(CORE[0]),'124510077304001','125210077322001')
    c['rain_reference_lat']=np.where(c.sensor.eq(CORE[0]),12.7528,12.8694)
    c['rain_reference_lon']=np.where(c.sensor.eq(CORE[0]),77.5111,77.5389)
    k=pd.read_csv(BBOX/'kgwa_six_hourly_daily_coordinate_box.csv',dtype={'code':str},parse_dates=['day'])
    # The corroborating W-prefixed sensor is not an independent training series.
    k=k[~k.code.str.startswith('W')].copy()
    k=k.rename(columns={'reported_depth_m':'depth_m','code':'sensor'});k['network']='kgwa';k['is_cgwb']=0
    k['evidence']='separate_state_monitoring_station_not_a_replacement_for_original_well'
    k['anchor_hint']=k.sensor.map({'010316':'near Kengeri1 (4.36 km)','011116':'near Hejjala (5.10 km)'}).fillna('additional local sensor')
    k['rain_station_id']='kgwa_manual_'+k.sensor;k['rain_reference_lat']=k.lat;k['rain_reference_lon']=k.lon
    cols=['station_key','sensor','network','is_cgwb','evidence','anchor_hint','day','depth_m','n_samples','lat','lon','rain_station_id','rain_reference_lat','rain_reference_lon']
    d=pd.concat([c[cols],k[cols]],ignore_index=True).sort_values(['sensor','day']).reset_index(drop=True)
    assert d.depth_m.ge(0).all() and not d.duplicated(['sensor','day']).any()
    d['gap_days']=d.groupby('sensor').day.diff().dt.days;d['depth_change_m']=d.groupby('sensor').depth_m.diff()
    d['flag_one_day_jump_gt3m']=d.gap_days.eq(1)&d.depth_change_m.abs().gt(3)
    # Record repeated levels for sensor QC, but do not erase targets based on future outcomes.
    d['unchanged_from_previous_day']=d.gap_days.eq(1)&d.depth_change_m.abs().lt(.001)
    return d


def rain_inputs(data):
    rain=pd.read_csv(DATA/'chirps_v3_monthly.csv',dtype={'station_id':str},parse_dates=['date'])
    cells=rain.drop_duplicates('station_id').set_index('station_id')[['grid_lat','grid_lon']]
    mapping=data.groupby(['sensor','rain_station_id'],as_index=False).agg(rain_lat=('rain_reference_lat','median'),rain_lon=('rain_reference_lon','median'))
    mapping=mapping.merge(cells,left_on='rain_station_id',right_index=True,how='left',validate='many_to_one')
    mapping['cell_contains_reference']=((mapping.rain_lat-mapping.grid_lat).abs().le(.02501)&(mapping.rain_lon-mapping.grid_lon).abs().le(.02501))
    if not mapping.cell_contains_reference.all():raise ValueError('Unverified CHIRPS cell mapping: '+mapping[~mapping.cell_contains_reference].to_string())
    mapping['reference']='same verified CHIRPS grid cell; not a point rain gauge'
    mapping.to_csv(OUT/'rainfall_cell_mapping.csv',index=False)
    return rain_table(rain)


def close_observation(x,date,origin,tol=7):
    """Nearest actual observation to a historical date; no interpolation."""
    z=x[(x.index>=date-pd.Timedelta(days=tol))&(x.index<=date+pd.Timedelta(days=tol))&(x.index<=origin)]
    if z.empty:return np.nan
    i=np.argmin(abs(z.index-date));return float(z.iloc[i])


def get_features(g,origin,horizon,rains):
    # g includes ONLY existing history through issue day.
    assert len(g) and g.day.max()==origin and g.day.le(origin).all()
    x=g.set_index('day').depth_m.sort_index();last=g.iloc[-1];now=float(x.iloc[-1]);target=origin+pd.Timedelta(days=horizon)
    windows={n:x[x.index>=origin-pd.Timedelta(days=n-1)] for n in (7,30,90)}
    if len(x)<14 or len(windows[30])<7:return None
    lag={n:x.get(origin-pd.Timedelta(days=n),np.nan) for n in (7,14,30,60,90)}
    def slope(n):
        z=windows[n];days=(z.index-z.index[0]).days
        return float(np.polyfit(days,z,1)[0]) if len(z)>=5 and np.ptp(days)>0 else np.nan
    old_target=target-pd.DateOffset(years=1);old_origin=origin-pd.DateOffset(years=1)
    a=close_observation(x,old_target,origin);b=close_observation(x,old_origin,origin)
    scale=max(.5,float(x.quantile(.75)-x.quantile(.25)))
    trend=slope(30)
    # Cap extrapolated change using the issue-time historical spread only.
    trend_pred=max(0.,now+float(np.clip(trend*horizon,-2*scale,2*scale))) if np.isfinite(trend) else now
    f=dict(depth_now=now,recent7_med=float(windows[7].median()),recent30_med=float(windows[30].median()),recent90_med=float(windows[90].median()),
           hist_med=float(x.median()),hist_iqr=scale,hist_n=len(x),recent30_n=len(windows[30]),prev_gap=(origin-x.index[-2]).days,
           **{f'lag{n}':v for n,v in lag.items()},delta7=now-lag[7],delta30=now-lag[30],delta90=now-lag[90],slope30=trend,slope90=slope(90),
           depth_anomaly=now-float(x.median()),seasonal_naive=a,seasonal_delta=a-b if np.isfinite(a) and np.isfinite(b) else np.nan,
           target_sin=np.sin(2*np.pi*target.dayofyear/365.25),target_cos=np.cos(2*np.pi*target.dayofyear/365.25),
           origin_sin=np.sin(2*np.pi*origin.dayofyear/365.25),origin_cos=np.cos(2*np.pi*origin.dayofyear/365.25),
           lat=last.lat,lon=last.lon,is_cgwb=last.is_cgwb,trend_pred=trend_pred)
    cutoff=origin.to_period('M').start_time-pd.DateOffset(months=2);f['rainfall_latest_month']=cutoff
    f.update(dict.fromkeys(RAIN_FEATURES,np.nan));r=rains[last.rain_station_id]
    if cutoff in r.index:f.update(r.loc[cutoff,RAIN_FEATURES].to_dict())
    return f


def make_pairs(d,rains,horizon):
    out=[]
    for sensor,g in d.groupby('sensor'):
        g=g.sort_values('day').reset_index(drop=True);lookup=g.set_index('day').depth_m
        for i,a in enumerate(g.itertuples()):
            target=a.day+pd.Timedelta(days=horizon)
            if target not in lookup.index:continue
            f=get_features(g.iloc[:i+1],a.day,horizon,rains)
            if f is None:continue
            out.append(dict(f,sensor=sensor,network=a.network,origin_date=a.day,target_date=target,horizon_days=horizon,
                            actual_depth_m=float(lookup.loc[target]),evidence=a.evidence,anchor_hint=a.anchor_hint))
    return pd.DataFrame(out).sort_values(['origin_date','sensor']).reset_index(drop=True)


def fit_scope(d,scope,network):
    return d if scope=='pooled' else d[d.network.eq(network)]


def fit_reg(name,d):
    if name in BASELINES:return None
    cols=RAIN if 'rain' in name else BASE
    y=(d.actual_depth_m-d.depth_now)/d.hist_iqr
    if name.startswith('ridge'):model=make_pipeline(SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True),StandardScaler(),Ridge(alpha=30.))
    else:model=make_pipeline(SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True),HistGradientBoostingRegressor(loss='absolute_error',max_iter=90,learning_rate=.065,max_leaf_nodes=8,min_samples_leaf=20,l2_regularization=4,early_stopping=False,random_state=42))
    return model.fit(d[cols],y)


def pred_reg(name,m,d):
    if name=='persistence':p=d.depth_now
    elif name=='seasonal_naive':p=d.seasonal_naive.fillna(d.depth_now)
    elif name=='seasonal_delta':p=d.depth_now+d.seasonal_delta.fillna(0)
    elif name=='trend30':p=d.trend_pred
    else:
        cols=RAIN if 'rain' in name else BASE
        delta=m.predict(d[cols])*d.hist_iqr.to_numpy()
        p=d.depth_now.to_numpy()+(.5 if name.endswith('blend') else 1.)*delta
    return np.maximum(np.asarray(p,dtype=float),0.)


def ensemble_predictions(train,val):
    """Return all policies on identical rows; network-fit fallback explicit."""
    results={}
    for n in BASELINES:results[('baseline',n)]=pred_reg(n,None,val)
    for scope in ('pooled','network'):
        pred={n:np.zeros(len(val)) for n in ML}
        for network in val.network.unique():
            mask=val.network.eq(network).to_numpy();a=fit_scope(train,scope,network);b=val[mask]
            if len(a)<60:a=train
            for n in ML:
                base=n.removesuffix('_blend');m=fit_reg(base,a) # small fixed candidate library
                pred[n][mask]=pred_reg(n,m,b)
        results.update({(scope,n):p for n,p in pred.items()})
    return results


def metrics(y,p):
    return dict(n=len(y),mae_m=float(mean_absolute_error(y,p)),rmse_m=float(np.sqrt(mean_squared_error(y,p))),r2=float(r2_score(y,p)) if len(y)>1 else np.nan)


def season_group(date):return 'dry' if date.month<=5 else ('monsoon' if date.month<=9 else 'post_monsoon')


def threshold_table(d,cutoff):
    d=d[d.day.le(cutoff)].copy();d['season']=d.day.map(season_group);rows=[]
    for sensor,g in d.groupby('sensor'):
        n_months=g.day.dt.to_period('M').nunique();span=(g.day.max()-g.day.min()).days
        for s in ('dry','monsoon','post_monsoon'):
            z=g[g.season.eq(s)];n=len(z);months=z.day.dt.to_period('M').nunique();years=z.day.dt.year.nunique()
            if len(g)<120 or n_months<6 or span<150:q=[np.nan,np.nan];rule='unknown_insufficient_history'
            elif n>=60 and months>=3 and years>=2:
                q=np.quantile(z.depth_m,[.75,.90]);rule='station_season_training_only'
            else:
                q=np.quantile(g.depth_m,[.75,.90]);rule='limited_station_history_fallback'
            rows.append(dict(sensor=sensor,season=s,watch_threshold=q[0],critical_threshold=q[1],rule=rule,history_days=len(g),season_days=n,threshold_cutoff=cutoff))
    return pd.DataFrame(rows)


def add_labels(d,th):
    x=d.copy();x['season']=x.target_date.map(season_group);x=x.merge(th,on=['sensor','season'],how='left',validate='many_to_one')
    x['distance_to_critical']=x.depth_now-x.critical_threshold;x['distance_to_watch']=x.depth_now-x.watch_threshold
    x['actual_critical']=np.where(x.critical_threshold.notna(),x.actual_depth_m.ge(x.critical_threshold).astype(float),np.nan) if 'actual_depth_m' in x else np.nan
    return x


def fit_risk(name,d):
    if name in RISK_POLICIES[:2]:return None
    z=d[d.actual_critical.notna()]
    if len(z)<50 or z.actual_critical.nunique()<2:return None
    if name=='logistic':m=make_pipeline(SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True),StandardScaler(),LogisticRegression(C=.2,class_weight='balanced',max_iter=2000))
    else:m=make_pipeline(SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True),HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=7,min_samples_leaf=20,l2_regularization=4,class_weight='balanced',random_state=42))
    return m.fit(z[RISK],z.actual_critical)


def pred_risk(name,m,d,point):
    if name=='persistence' or m is None and name in ('logistic','hgb'):p=d.depth_now.ge(d.critical_threshold).astype(float).to_numpy()
    elif name=='regression_median':p=(point>=d.critical_threshold.to_numpy()).astype(float)
    else:p=m.predict_proba(d[RISK])[:,1]
    return np.where(d.critical_threshold.notna(),p,np.nan)


def risk_metrics(y,p,t):
    known=np.isfinite(y)&np.isfinite(p);a=np.asarray(y)[known];b=np.asarray(p)[known]
    if not len(a):return dict(n=0,n_total=len(y),coverage=0.,critical_n=0,f1=np.nan,precision=np.nan,recall=np.nan,brier=np.nan,fp=0,fn=0)
    pred=b>=t;critical=int(a.sum())
    return dict(n=len(a),n_total=len(y),coverage=float(known.mean()),critical_n=critical,
                f1=float(f1_score(a,pred,zero_division=0)) if critical else np.nan,
                precision=float(precision_score(a,pred,zero_division=0)) if critical else np.nan,
                recall=float(recall_score(a,pred,zero_division=0)) if critical else np.nan,
                brier=float(brier_score_loss(a,b)),fp=int(((a==0)&pred).sum()),fn=int(((a==1)&~pred).sum()))


def col(scope,name):return scope+'__'+name


def calibrate_interval(cal,point):
    res=np.abs(cal.actual_depth_m.to_numpy()-point)
    if len(res)<20:return np.nan
    q=min(1.,np.ceil((len(res)+1)*.8)/len(res));return float(np.quantile(res,q,method='higher'))


def bootstrap_by_month(z,seed=42):
    """Paired month-block resampling, descriptive because adjacent horizons overlap."""
    e=(z.selected_depth_m-z.actual_depth_m).abs()-(z.persistence_depth_m-z.actual_depth_m).abs()
    group=z.target_date.dt.to_period('M');blocks=[e[group.eq(x)].to_numpy() for x in group.unique()]
    if len(blocks)<3:return dict(month_blocks=len(blocks),difference_mae_m=float(e.mean()),ci_low=np.nan,ci_high=np.nan)
    rng=np.random.default_rng(seed);boot=[np.concatenate([blocks[i] for i in rng.integers(len(blocks),size=len(blocks))]).mean() for _ in range(1000)]
    return dict(month_blocks=len(blocks),difference_mae_m=float(e.mean()),ci_low=float(np.quantile(boot,.025)),ci_high=float(np.quantile(boot,.975)))


def evaluate_horizon(d,rains,h):
    p=make_pairs(d,rains,h);p.to_csv(OUT/f'pairs_{h}d.csv',index=False)
    # All selection outcomes must predate the final model-training cutoff.
    folds=[]
    for start,end in FOLDS:
        a=p[p.target_date.lt(start)];b=p[p.origin_date.ge(start)&p.origin_date.lt(end)&p.target_date.le(FIT_END)]
        if len(a)<60 or b.empty:continue
        th=threshold_table(d,pd.Timestamp(start)-pd.Timedelta(days=1));ba=add_labels(b,th);aa=add_labels(a,th)
        ba['validation_fold']=start
        for (s,n),pred in ensemble_predictions(a,b).items():ba[col(s,n)]=pred
        for name in ('logistic','hgb'):
            m=fit_risk(name,aa);ba['risk_'+name]=pred_risk(name,m,ba,np.zeros(len(ba)))
        folds.append(ba)
    dev=pd.concat(folds,ignore_index=True);dev.to_csv(OUT/f'development_predictions_{h}d.csv',index=False)
    regsel=[];risk_sel=[];policies={}
    # Select independently per location and fixed horizon, never using 2026 targets.
    for sensor in FOCUS:
        z=dev[dev.sensor.eq(sensor)].copy()
        if z.empty:continue
        for scope,n in POLICIES:regsel.append(dict(sensor=sensor,horizon=h,scope=scope,model=n,**metrics(z.actual_depth_m,z[col(scope,n)])))
        best=min((a for a in regsel if a['sensor']==sensor),key=lambda a:a['mae_m'])
        rpred=z[col(best['scope'],best['model'])].to_numpy()
        for n in RISK_POLICIES:
            if n in ('logistic','hgb'):prob=z['risk_'+n].to_numpy()
            else:prob=pred_risk(n,None,z,rpred)
            for t in ([.5] if n in RISK_POLICIES[:2] else [.25,.35,.45,.55,.65,.75]):
                risk_sel.append(dict(sensor=sensor,horizon=h,model=n,threshold=t,**risk_metrics(z.actual_critical.to_numpy(),prob,t)))
        eligible=[a for a in risk_sel if a['sensor']==sensor and a['critical_n']>=5 and np.isfinite(a['f1'])]
        cs=max(eligible,key=lambda a:(a['f1'],a['recall'])) if eligible else next(a for a in risk_sel if a['sensor']==sensor and a['model']=='persistence')
        policies[sensor]=dict(regression=best,stress=cs)
    pd.DataFrame(regsel).to_csv(OUT/f'regression_selection_{h}d.csv',index=False);pd.DataFrame(risk_sel).to_csv(OUT/f'stress_selection_{h}d.csv',index=False)

    train=p[p.target_date.le(FIT_END)];cal=p[p.origin_date.gt(FIT_END)&p.origin_date.lt('2025-10-01')&p.target_date.lt(TEST_START)]
    test=p[p.origin_date.ge(TEST_START)&p.sensor.isin(FOCUS)]
    assert train.target_date.max()<cal.origin_date.min() and cal.target_date.max()<test.origin_date.min()
    th=threshold_table(d,FIT_END);th.to_csv(OUT/f'frozen_stress_thresholds_{h}d.csv',index=False)
    atrain=add_labels(train,th);c=add_labels(cal,th);t=add_labels(test,th)
    output=[];scores=[];risks=[];boot=[];bundles={}
    for sensor,policy in policies.items():
        z=t[t.sensor.eq(sensor)].copy();cz=c[c.sensor.eq(sensor)].copy()
        if z.empty:continue
        reg=policy['regression'];scope=reg['scope'];name=reg['model'];network=z.network.iloc[0]
        a=fit_scope(train,scope,network) if scope!='baseline' else train
        if len(a)<60:a=train
        m=fit_reg(name.removesuffix('_blend'),a) # base model for shrinkage
        pred=pred_reg(name,m,z);cp=pred_reg(name,m,cz) if len(cz) else np.array([])
        radius=calibrate_interval(cz,cp);z['selected_depth_m']=pred;z['persistence_depth_m']=z.depth_now
        z['q10']=np.maximum(pred-radius,0);z['q90']=pred+radius;z['q50']=pred
        rpolicy=policy['stress'];cm=fit_risk(rpolicy['model'],atrain)
        risk=pred_risk(rpolicy['model'],cm,z,pred);z['selected_p_critical']=risk
        z['stress_label']=np.where(~np.isfinite(risk),'unknown',np.where(risk>=rpolicy['threshold'],'critical',np.where(pred>=z.watch_threshold,'watch','safe')))
        z['regression_model']=name;z['regression_training_scope']=scope;z['stress_model']=rpolicy['model']
        z['stress_probability_threshold']=rpolicy['threshold'];z['calibration_n']=len(cz);z['interval_radius_m']=radius
        for n in BASELINES:
            baseline=pred_reg(n,None,z);scores.append(dict(sensor=sensor,horizon=h,model=n,**metrics(z.actual_depth_m,baseline)))
        score=dict(sensor=sensor,horizon=h,model='selected',selected_model=name,scope=scope,**metrics(z.actual_depth_m,pred),
                   coverage=float(z.actual_depth_m.between(z.q10,z.q90).mean()) if np.isfinite(radius) else np.nan,
                   interval_width_m=float((z.q90-z.q10).mean()) if np.isfinite(radius) else np.nan,calibration_n=len(cz))
        scores.append(score);boot.append(dict(sensor=sensor,horizon=h,**bootstrap_by_month(z)))
        for n,pr,threshold in [('persistence',pred_risk('persistence',None,z,pred),.5),('selected',risk,rpolicy['threshold'])]:
            risks.append(dict(sensor=sensor,horizon=h,model=n,selected_model=rpolicy['model'] if n=='selected' else n,threshold=threshold,**risk_metrics(z.actual_critical.to_numpy(),pr,threshold)))
        output.append(z);bundles[sensor]=dict(regression=m,regression_name=name,regression_scope=scope,interval_radius_m=radius,classification=cm,classification_name=rpolicy['model'],classification_threshold=rpolicy['threshold'],train_targets_end=str(FIT_END.date()),calibration_n=len(cz))
    results=pd.DataFrame(scores);rs=pd.DataFrame(risks);pd.concat(output,ignore_index=True).to_csv(OUT/f'test_predictions_{h}d.csv',index=False)
    results.to_csv(OUT/f'test_regression_metrics_{h}d.csv',index=False);rs.to_csv(OUT/f'test_stress_metrics_{h}d.csv',index=False);pd.DataFrame(boot).to_csv(OUT/f'error_month_block_bootstrap_{h}d.csv',index=False)
    joblib.dump(dict(horizon=h,policies=bundles,thresholds=th,model_fit_cutoff=str(FIT_END.date()),test_start=str(TEST_START.date())),OUT/f'telemetry_challenger_{h}d.joblib')
    print(f'\n{h}-day fixed-horizon test: {len(test)} rows',flush=True);print(results[results.model.isin(['persistence','selected'])].to_string(index=False),flush=True);print(rs.to_string(index=False),flush=True)
    return results,rs


def latest_challenger(data,rain,h,as_of):
    b=joblib.load(OUT/f'telemetry_challenger_{h}d.joblib');rows=[]
    # Keep published policy fixed (fit through June 2025), only actual origin history updates.
    for sensor,policy in b['policies'].items():
        g=data[data.sensor.eq(sensor)&data.day.lt(as_of.normalize())].sort_values('day');last=g.iloc[-1];origin=last.day;target=origin+pd.Timedelta(days=h)
        age=(as_of.normalize()-origin).days;f=get_features(g,origin,h,rain);valid=age<=7 and target>as_of and f is not None
        status='candidate_fresh_research_only' if valid else ('stale_origin' if age>7 else 'insufficient_history_or_expired_target')
        r=dict(sensor=sensor,network=last.network,anchor_hint=last.anchor_hint,evidence=last.evidence,lat=last.lat,lon=last.lon,
               origin_date=origin,target_date=target,horizon_days=h,origin_age_days=age,forecast_status=status,as_of=as_of,
               model_version='telemetry_challenger_research',regression_name=policy['regression_name'],classification_name=policy['classification_name'],
               observed_origin_depth_m=last.depth_m,q10=np.nan,q50=np.nan,q90=np.nan,p_critical=np.nan,stress_label='unknown')
        if valid:
            x=add_labels(pd.DataFrame([dict(f,sensor=sensor,target_date=target)]),b['thresholds'])
            point=pred_reg(policy['regression_name'],policy['regression'],x);prob=pred_risk(policy['classification_name'],policy['classification'],x,point)[0]
            rad=policy['interval_radius_m'];r.update(q50=point[0],q10=max(0,point[0]-rad) if np.isfinite(rad) else np.nan,q90=point[0]+rad if np.isfinite(rad) else np.nan,p_critical=prob,
                stress_label='unknown' if not np.isfinite(prob) else ('critical' if prob>=policy['classification_threshold'] else ('watch' if point[0]>=x.watch_threshold.iloc[0] else 'safe')))
        rows.append(r)
    return pd.DataFrame(rows)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--as-of',default=str(AS_OF.date()));a=ap.parse_args();as_of=pd.Timestamp(a.as_of)
    OUT.mkdir(exist_ok=True);d=load_daily();rain=rain_inputs(d);d.to_csv(OUT/'telemetry_daily_model_ready.csv',index=False)
    inventory=d.groupby(['sensor','network','evidence','anchor_hint'],as_index=False).agg(daily_rows=('day','size'),first_day=('day','min'),last_day=('day','max'),min_depth=('depth_m','min'),max_depth=('depth_m','max'),largest_gap_days=('gap_days','max'),one_day_jumps_gt3m=('flag_one_day_jump_gt3m','sum'),unchanged_day_pairs=('unchanged_from_previous_day','sum'),single_sample_days=('n_samples',lambda x:int(x.eq(1).sum())))
    inventory.to_csv(OUT/'daily_data_audit.csv',index=False)
    reg=[];cls=[];latest=[]
    for h in HORIZONS:
        x,y=evaluate_horizon(d,rain,h);reg.append(x);cls.append(y);latest.append(latest_challenger(d,rain,h,as_of))
    pd.concat(reg).to_csv(OUT/'combined_regression_metrics.csv',index=False);pd.concat(cls).to_csv(OUT/'combined_stress_metrics.csv',index=False);pd.concat(latest).to_csv(OUT/'latest_telemetry_challenger.csv',index=False)
    audit=dict(source_daily_rows=len(d),source_sensor_ids=int(d.sensor.nunique()),focus=FOCUS,horizons=HORIZONS,train_cutoff=str(FIT_END.date()),calibration_origins='2025-07-01 to 2025-09-30, targets before 2026',test_origins='2026-01-01 onwards',note='Separate telemetry daily median target; no manual series splicing, no historical V2 benchmark changes. Model selection on 2024–2025 expanding folds; 2026 test results exclude unobserved target days. Serial dependence and long outages limit generalization.')
    (OUT/'audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')


if __name__=='__main__':main()
