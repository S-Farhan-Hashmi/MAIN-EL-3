"""Expanded seasonal groundwater regression and stress study with CHIRPS v3.

Original V2 test keys are retained exactly. Data from additional candidate
stations may improve training but do not enlarge the original test denominator.
The new model uses only previous observations and nominal next-season features;
realized next measurement intervals are audit fields, never predictors.
"""
from pathlib import Path
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor,HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge,ElasticNet,LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_absolute_error,mean_squared_error,r2_score,f1_score,precision_score,recall_score,brier_score_loss

ROOT=Path(__file__).resolve().parent;DATA=ROOT/'data';OUT=ROOT/'seasonal_results'
SEASON={1:'Jan',2:'Jan',3:'May',4:'May',5:'May',6:'Aug',7:'Aug',8:'Aug',9:'Nov',10:'Nov',11:'Nov',12:'Jan'}
NEXT={'Jan':'May','May':'Aug','Aug':'Nov','Nov':'Jan'}
MONTH={'Jan':1,'May':5,'Aug':8,'Nov':11}
RAIN_FEATURES=['rain1','rain3','rain6','rain12','rain3_anomaly','rain12_anomaly','rain3_z']
BASE_FEATURES=['depth_now','prev_depth','prev2_depth','change1','change2','days_since_prev','history_med','history_iqr','history_n',
               'recent_med','recent_trend_per_year','next_season_med','next_season_n','next_season_anomaly','seasonal_change_med',
               'season_sin','season_cos','lat','lon']
FEATURES=BASE_FEATURES+RAIN_FEATURES
STRESS_FEATURES=FEATURES+['watch_threshold','critical_threshold','distance_to_critical','distance_to_watch']
REG=['persistence','seasonal_naive','seasonal_shrink','station_drift','ridge_delta','elastic_delta','hgb_delta','hgb_direct','hgb_delta_no_rain']
CLASS=['persistence','reg_median','logistic','hgb']


def panel(d):
    d=d.copy();d['season']=d.date.dt.month.map(SEASON);d['year']=d.date.dt.year
    a=d.groupby(['station_id','year','season'],as_index=False).agg(obs_date=('date','min'),available_date=('date','max'),
        depth=('depth_to_water_m','mean'),lat=('lat','median'),lon=('lon','median'),scope=('scope','first'),n_samples=('date','size'))
    assert not a.duplicated(['station_id','obs_date']).any()
    return a.sort_values(['station_id','obs_date'])


def rain_table(rain):
    """Compute complete month windows and origin-only seasonal anomalies."""
    result={}
    for sid,g in rain.groupby('station_id'):
        x=g.set_index('date').rainfall_mm.sort_index()
        x=x.reindex(pd.date_range(x.index.min(),x.index.max(),freq='MS'))
        a=pd.DataFrame(index=x.index)
        for k in (1,3,6,12):a[f'rain{k}']=x.rolling(k,min_periods=k).sum()
        for k in (3,12):
            z=a[f'rain{k}'];group=z.groupby(z.index.month)
            # Historical mean and SD strictly before this monthly window.
            hist_mean=group.transform(lambda y:y.shift(1).expanding(min_periods=5).mean())
            hist_sd=group.transform(lambda y:y.shift(1).expanding(min_periods=5).std())
            a[f'rain{k}_anomaly']=z-hist_mean
            if k==3:a['rain3_z']=(z-hist_mean)/hist_sd.where(hist_sd.gt(1e-6))
        result[sid]=a
    return result


def history_thresholds(g,season):
    """Adaptive, project-defined depth thresholds; insufficient history remains unknown."""
    if len(g)<8:return np.nan,np.nan,'unknown_insufficient_history'
    allq=np.quantile(g.depth,[.75,.90]);z=g[g.season.eq(season)].depth
    if len(z)<3:return float(allq[0]),float(allq[1]),'station_history_fallback'
    w=len(z)/(len(z)+4);q=w*np.quantile(z,[.75,.90])+(1-w)*allq
    return float(q[0]),float(q[1]),'season_shrinkage'


def thresholds_features(f,watch,critical):
    f['watch_threshold']=watch;f['critical_threshold']=critical
    f['distance_to_critical']=f['depth_now']-critical;f['distance_to_watch']=f['depth_now']-watch
    return f


def features(g,rains):
    g=g.sort_values('obs_date');last=g.iloc[-1];issue=last.available_date;sid=last.station_id
    # A season aggregate becomes available only after its last constituent date.
    assert g.available_date.le(issue).all()
    nxt=NEXT[last.season];m=MONTH[nxt];depth=last.depth
    prev=g.depth.iloc[-2] if len(g)>1 else np.nan;prev2=g.depth.iloc[-3] if len(g)>2 else np.nan
    recent=g.tail(4);days=(recent.obs_date-recent.obs_date.iloc[0]).dt.days.to_numpy()/365.25
    slope=float(np.polyfit(days,recent.depth,1)[0]) if len(recent)>1 and np.ptp(days)>0 else np.nan
    same=g[g.season.eq(nxt)].depth
    tr=g.assign(prior_season=g.season.shift(),prior_depth=g.depth.shift(),prior_date=g.obs_date.shift())
    dr=tr[(tr.prior_season.eq(last.season))&tr.season.eq(nxt)&(tr.obs_date-tr.prior_date).dt.days.le(365)]
    all_drift=tr[(tr.obs_date-tr.prior_date).dt.days.le(365)]
    drift=(dr.depth-dr.prior_depth).median() if len(dr) else (all_drift.depth-all_drift.prior_depth).median()
    nextmed=float(same.median()) if len(same) else float(g.depth.median())
    f=dict(depth_now=depth,prev_depth=prev,prev2_depth=prev2,change1=depth-prev,change2=prev-prev2,
           days_since_prev=(last.obs_date-g.iloc[-2].obs_date).days if len(g)>1 else np.nan,
           history_med=float(g.depth.median()),history_iqr=float(g.depth.quantile(.75)-g.depth.quantile(.25)),history_n=len(g),
           recent_med=float(recent.depth.median()),recent_trend_per_year=slope,next_season_med=nextmed,next_season_n=len(same),
           next_season_anomaly=depth-nextmed,seasonal_change_med=drift if np.isfinite(drift) else 0.,
           seasonal_naive_value=float(same.iloc[-1]) if len(same) else depth,
           season_sin=np.sin(2*np.pi*m/12),season_cos=np.cos(2*np.pi*m/12),lat=last.lat,lon=last.lon,nominal_next_season=nxt)
    f.update({c:np.nan for c in RAIN_FEATURES})
    # CHIRPS final release typically occurs in the third week of the next month.
    # Use only months ending at least one full calendar month before issue.
    cutoff=issue.to_period('M').start_time-pd.DateOffset(months=2)
    if sid in rains and cutoff in rains[sid].index:f.update(rains[sid].loc[cutoff,RAIN_FEATURES].to_dict())
    f['rainfall_latest_month']=cutoff
    watch,critical,rule=history_thresholds(g,nxt)
    f=thresholds_features(f,watch,critical);f['stress_threshold_rule']=rule
    return f


def make_pairs(p,rains):
    rows=[]
    for sid,g in p.groupby('station_id'):
        g=g.sort_values('obs_date').reset_index(drop=True)
        for i in range(1,len(g)):
            a,b=g.iloc[i-1],g.iloc[i]
            if a.available_date>=b.obs_date:continue
            f=features(g.iloc[:i],rains)
            threshold=f['critical_threshold']
            rows.append(dict(f,station_id=sid,scope=a.scope,origin_date=a.obs_date,issue_date=a.available_date,
                             target_date=b.obs_date,target_available_date=b.available_date,target_season=b.season,
                             horizon_days=(b.obs_date-a.obs_date).days,origin_season=a.season,target_depth_m=b.depth,
                             actual_critical=float(b.depth>=threshold) if np.isfinite(threshold) else np.nan))
    return pd.DataFrame(rows).sort_values(['target_date','station_id']).reset_index(drop=True)


def imp():return SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)


def fit_reg(name,d):
    if name in REG[:4]:return None
    if name=='ridge_delta':model=make_pipeline(imp(),StandardScaler(),Ridge(alpha=22.))
    elif name=='elastic_delta':model=make_pipeline(imp(),StandardScaler(),ElasticNet(alpha=.06,l1_ratio=.25,max_iter=6000))
    else:model=make_pipeline(imp(),HistGradientBoostingRegressor(loss='absolute_error',max_iter=100,learning_rate=.055,max_leaf_nodes=8,min_samples_leaf=15,l2_regularization=3,random_state=42))
    residual='delta' in name;cols=BASE_FEATURES if name.endswith('no_rain') else FEATURES
    y=d.target_depth_m-(d.depth_now if residual else 0.)
    return model.fit(d[cols],y)


def predict_reg(name,m,d):
    if name=='persistence':p=d.depth_now
    elif name=='seasonal_naive':p=d.seasonal_naive_value
    elif name=='seasonal_shrink':p=(d.next_season_n*d.next_season_med+4*d.depth_now)/(d.next_season_n+4)
    elif name=='station_drift':p=d.depth_now+d.seasonal_change_med
    else:
        cols=BASE_FEATURES if name.endswith('no_rain') else FEATURES
        p=m.predict(d[cols])+(d.depth_now if 'delta' in name else 0.)
    return np.maximum(np.asarray(p),0.)


def fit_tails(d):
    result=[]
    for q in (.1,.9):
        m=make_pipeline(imp(),HistGradientBoostingRegressor(loss='quantile',quantile=q,max_iter=100,learning_rate=.055,max_leaf_nodes=8,min_samples_leaf=15,l2_regularization=3,random_state=42))
        m.fit(d[FEATURES],d.target_depth_m-d.depth_now);result.append(m)
    return result


def raw_intervals(models,d,median):
    a,b=[m.predict(d[FEATURES])+d.depth_now.to_numpy() for m in models]
    return np.maximum(np.minimum(np.minimum(a,b),median),0),np.maximum(np.maximum(a,b),median)


def fit_cls(name,d):
    if name in CLASS[:2]:return None
    z=d[d.actual_critical.notna()]
    if name=='logistic':m=make_pipeline(imp(),StandardScaler(),LogisticRegression(C=.3,class_weight='balanced',max_iter=2000))
    else:m=make_pipeline(imp(),HistGradientBoostingClassifier(max_iter=70,max_leaf_nodes=7,min_samples_leaf=15,l2_regularization=4,class_weight='balanced',random_state=42))
    return m.fit(z[STRESS_FEATURES],z.actual_critical)


def predict_cls(name,m,d,reg):
    if name=='persistence':p=(d.depth_now>=d.critical_threshold).astype(float).to_numpy()
    elif name=='reg_median':p=(reg>=d.critical_threshold.to_numpy()).astype(float)
    else:p=m.predict_proba(d[STRESS_FEATURES])[:,1]
    return np.where(d.critical_threshold.notna(),p,np.nan)


def reg_metrics(y,p):
    return dict(n=len(y),mae_m=float(mean_absolute_error(y,p)),rmse_m=float(np.sqrt(mean_squared_error(y,p))),r2=float(r2_score(y,p)))


def cls_metrics(y,p,threshold):
    k=np.isfinite(y)&np.isfinite(p);y=np.asarray(y)[k];p=np.asarray(p)[k];flag=p>=threshold
    if not len(y):return dict(n=0,coverage=0.,critical_n=0,f1=np.nan,precision=np.nan,recall=np.nan,brier=np.nan)
    return dict(n=int(k.sum()),coverage=float(k.mean()),critical_n=int(y.sum()),f1=float(f1_score(y,flag,zero_division=0)),
                precision=float(precision_score(y,flag,zero_division=0)),recall=float(recall_score(y,flag,zero_division=0)),brier=float(brier_score_loss(y,p)))


def select_data(p,scope):
    d=p[p.horizon_days.le(365)]
    return d[d.scope.eq('original_8_wells')] if scope=='original' else d


def main():
    OUT.mkdir(exist_ok=True)
    d=pd.read_csv(DATA/'quarterly_observations.csv',dtype={'station_id':str},parse_dates=['date'])
    rain=pd.read_csv(DATA/'chirps_v3_monthly.csv',dtype={'station_id':str},parse_dates=['date'])
    assert not rain.duplicated(['station_id','date']).any() and rain.rainfall_mm.ge(0).all()
    p=make_pairs(panel(d),rain_table(rain));p.to_csv(OUT/'seasonal_pairs.csv',index=False)
    orig=p.scope.eq('original_8_wells');valid=p.horizon_days.le(365)
    # Model choice does not depend on old test labels. Preserve a separate 2018–20 interval calibration.
    tr=p[p.target_available_date.lt('2013-01-01')];dev=p[p.target_date.ge('2013-01-01')&p.target_available_date.lt('2018-01-01')&orig&valid];cal=p[p.target_date.ge('2018-01-01')&p.target_available_date.lt('2021-01-01')&orig&valid]
    # Exact V2 records and targets; not all possible new-network observations.
    legacy=pd.read_csv(DATA/'original_v2_regression_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
    te=legacy[['station_id','origin_date','target_date','target_depth_m','q50','q10','q90']].rename(columns={'target_depth_m':'v2_actual','q50':'v2_q50','q10':'v2_q10','q90':'v2_q90'}).merge(p,on=['station_id','origin_date','target_date'],how='left',validate='one_to_one')
    if te.target_depth_m.isna().any() or not np.allclose(te.v2_actual,te.target_depth_m,atol=.005):raise ValueError('Failed to reproduce original held-out targets')
    assert len(te)==47 and te.horizon_days.le(365).sum()==44
    assert dev.target_date.max()<cal.target_date.min()<te.target_date.min()
    reg_scores=[];dev_preds={}
    for scope in ('original','expanded'):
        t=select_data(tr,scope)
        for name in REG:
            pred=predict_reg(name,fit_reg(name,t),dev)
            reg_scores.append(dict(scope=scope,model=name,train_n=len(t),**reg_metrics(dev.target_depth_m,pred)))
            dev_preds[(scope,name)]=pred
    selected=min(reg_scores,key=lambda x:x['mae_m']);rs,rn=selected['scope'],selected['model']
    pd.DataFrame(reg_scores).to_csv(OUT/'regression_selection_2013_2017.csv',index=False)
    rdev=dev_preds[(rs,rn)]
    cls_scores=[]
    for scope in ('original','expanded'):
        t=select_data(tr,scope)
        for name in CLASS:
            prob=predict_cls(name,fit_cls(name,t),dev,rdev)
            for threshold in ([.5] if name in CLASS[:2] else np.arange(.2,.81,.05)):
                m=cls_metrics(dev.actual_critical.to_numpy(),prob,threshold)
                cls_scores.append(dict(scope=scope,model=name,threshold=float(threshold),**m))
    # Select highest development F1; use recall as tie breaker.
    cs=max(cls_scores,key=lambda x:(x['f1'],x['recall']));c_scope,cname,ct=cs['scope'],cs['model'],cs['threshold']
    pd.DataFrame(cls_scores).to_csv(OUT/'stress_selection_2013_2017.csv',index=False)

    # Final retrospective fit through 2017; calibration retained out of model fit.
    full_train=p[p.target_available_date.lt('2018-01-01')]
    rtrain=select_data(full_train,rs);m=fit_reg(rn,rtrain);pm=predict_reg(rn,m,te);pc=predict_reg(rn,m,cal)
    tails=fit_tails(rtrain);lo_cal,hi_cal=raw_intervals(tails,cal,pc)
    nonconform=np.maximum.reduce([lo_cal-cal.target_depth_m.to_numpy(),cal.target_depth_m.to_numpy()-hi_cal,np.zeros(len(cal))])
    radius=float(np.quantile(nonconform,min(1,np.ceil((len(cal)+1)*.8)/len(cal)),method='higher'))
    lo,hi=raw_intervals(tails,te,pm);te['v3_q50']=pm;te['v3_q10']=np.maximum(lo-radius,0);te['v3_q90']=hi+radius
    scores=[]
    for label,mask in [('all_original_47',np.ones(len(te),dtype=bool)),('primary_le365_44',te.horizon_days.le(365))]:
        z=te[mask]
        for label_m,pred in [('v2_quantile',z.v2_q50),('persistence',z.depth_now),('v3_selected',z.v3_q50)]:
            scores.append(dict(scope=label,model=label_m,**reg_metrics(z.target_depth_m,pred)))
        for label_m in ('v2','v3'):
            a,b=z[f'{label_m}_q10'],z[f'{label_m}_q90'];scores.append(dict(scope=label,model=label_m+'_interval',n=len(z),coverage=float(z.target_depth_m.between(a,b).mean()),mean_width_m=float((b-a).mean())))
    # Candidate scores on identical test rows are diagnostics, never selection.
    for scope in ('original','expanded'):
        for name in REG:
            x=predict_reg(name,fit_reg(name,select_data(full_train,scope)),te)
            te[f'{scope}__{name}']=x
    pd.DataFrame(scores).to_csv(OUT/'same_row_regression_metrics.csv',index=False)

    c=fit_cls(cname,select_data(full_train,c_scope));p_adapt=predict_cls(cname,c,te,pm)
    te['adaptive_p_critical']=p_adapt
    te['adaptive_stress_label']=np.where(~np.isfinite(p_adapt),'unknown',np.where(p_adapt>=ct,'critical',np.where(te.v3_q50.ge(te.watch_threshold),'watch','safe')))
    ca=[]
    for mask,label in [(np.ones(len(te),dtype=bool),'all_47_adaptive'),(te.target_season.eq(te.nominal_next_season)&te.horizon_days.le(365),'nominal_season_aligned_adaptive')]:
        z=te[mask];pred=z.v3_q50.to_numpy()
        for name in CLASS:
            model=fit_cls(name,select_data(full_train,c_scope));prob=predict_cls(name,model,z,pred)
            val=max((a for a in cls_scores if a['scope']==c_scope and a['model']==name),key=lambda a:(a['f1'],a['recall']))
            ca.append(dict(scope=label,model=name,threshold=val['threshold'],selected=name==cname,**cls_metrics(z.actual_critical.to_numpy(),prob,val['threshold'])))
    pd.DataFrame(ca).to_csv(OUT/'adaptive_stress_metrics.csv',index=False)

    # Same-label comparison: use the reference's frozen V2 thresholds, not new
    # dynamic labels. Their season is the retrospective specified target season;
    # the stricter aligned subset is reported as well.
    old=pd.read_csv(DATA/'original_v2_stress_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
    old=old[['station_id','origin_date','target_date','actual_label','forecast_label_raw','forecast_label','persistence_label','watch_threshold_m','critical_threshold_m','p_critical']].rename(columns={'p_critical':'v2_p_critical'})
    te=te.merge(old,on=['station_id','origin_date','target_date'],validate='one_to_one')
    comparison=te.copy();comparison['watch_threshold']=te.watch_threshold_m;comparison['critical_threshold']=te.critical_threshold_m
    comparison['distance_to_critical']=comparison.depth_now-comparison.critical_threshold;comparison['distance_to_watch']=comparison.depth_now-comparison.watch_threshold
    te['matched_v2_p_critical']=predict_cls(cname,c,comparison,pm)
    sc=[]
    for mask,label in [(te.actual_label.ne('unknown'),'fixed_V2_known_21'),(te.actual_label.ne('unknown')&te.target_season.eq(te.nominal_next_season)&te.horizon_days.le(365),'fixed_V2_known_nominal_aligned')]:
        z=te[mask];y=z.actual_label.eq('critical').astype(float).to_numpy()
        for n,prob,t in [('v2_raw',z.forecast_label_raw.eq('critical').astype(float).to_numpy(),.5),('v2_hysteresis',z.forecast_label.eq('critical').astype(float).to_numpy(),.5),('persistence',z.persistence_label.eq('critical').astype(float).to_numpy(),.5),('v3_selected',z.matched_v2_p_critical.to_numpy(),ct)]:
            result=cls_metrics(y,prob,t)
            if n in ('v2_raw','v2_hysteresis','persistence'):result['brier']=np.nan # hard labels, not probability calibration
            sc.append(dict(scope=label,model=n,threshold=t,**result))
    pd.DataFrame(sc).to_csv(OUT/'same_label_stress_metrics.csv',index=False)
    te.to_csv(OUT/'same_row_predictions.csv',index=False)
    bundle=dict(regression_name=rn,regression_scope=rs,regression=m,quantile_models=tails,conformal_radius_m=radius,
                classification_name=cname,classification_scope=c_scope,classification=c,critical_threshold=ct,features=FEATURES,
                training_last_target=str(rtrain.target_available_date.max().date()),note='Retrospective test model. Do not present as a live forecast.')
    joblib.dump(bundle,OUT/'seasonal_v3_retrospective.joblib')
    report=dict(panel_observations=len(panel(d)),pairs=len(p),original_pairs=int(orig.sum()),rainfall_months=int(rain.date.nunique()),
                rainfall_first=str(rain.date.min().date()),rainfall_last=str(rain.date.max().date()),pairs_with_rain12=int(p.rain12.notna().sum()),
                development_n=len(dev),calibration_n=len(cal),test_n=len(te),selected_regression=selected,selected_stress=cs,conformal_radius_m=radius,
                note='Old 2021–24 test was inspected in previous project work; this is a post-development retrospective comparison. No new original-well measurements after 2024.')
    (OUT/'audit.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2));print(pd.DataFrame(scores).to_string(index=False));print(pd.DataFrame(sc).to_string(index=False));print(pd.DataFrame(ca).to_string(index=False))


if __name__=='__main__':main()
