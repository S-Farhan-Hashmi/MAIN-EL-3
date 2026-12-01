"""Initial state-network monthly regression/stress pilot, separate from V2 wells.

No rainfall is invented: this first pilot is history/season only. Selection in
2023, interval calibration in 2024, held-out 2025–Nov 2026. Manual monthly point
observations are the targets; telemetry medians are not interchangeable.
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
from sklearn.metrics import mean_absolute_error,mean_squared_error,f1_score,precision_score,recall_score,brier_score_loss

ROOT=Path(__file__).resolve().parent; DATA=ROOT/'data'; OUT=ROOT/'pilot_results'
FEATURES=['depth_now','lag2','lag3','lag6','lag12','change_1','recent3_med','recent6_med','recent12_med','hist_med','hist_iqr',
          'hist_n','target_month_sin','target_month_cos','target_month_hist_med','season_hist_med','season_med_anomaly',
          'watch_threshold','critical_threshold','distance_to_critical','lat','lon']
REG=['persistence','seasonal_naive','seasonal_median','ridge_residual','elastic_residual','hgb_residual','hgb_direct']
CLS=['persistence','history_rate','logistic','hgb']


def season(month):
    return 0 if month<=5 else (1 if month<=9 else 2)


def thresholds(g,target):
    # Thresholds use only observed depths at or before the issue month.
    if len(g)<12:return np.nan,np.nan,'unknown_insufficient_station_history'
    overall=g.depth_to_water_m.to_numpy(); s=g[g.date.dt.month.map(season).eq(season(target.month))].depth_to_water_m.to_numpy()
    allq=np.quantile(overall,[.75,.90]);
    if len(s)<4:return *allq,'station_all_season_fallback'
    w=len(s)/(len(s)+6); q=w*np.quantile(s,[.75,.90])+(1-w)*allq
    return *q,'station_season_shrinkage'


def features(g,target):
    g=g.sort_values('date');assert g.date.max()==target-pd.offsets.MonthBegin(1)
    x=g.set_index('date').depth_to_water_m; last=g.iloc[-1]
    now=x.iloc[-1]; lag=lambda k:x.get(target-pd.DateOffset(months=k),np.nan)
    hist=x.to_numpy();same=g[g.date.dt.month.eq(target.month)].depth_to_water_m
    ss=g[g.date.dt.month.map(season).eq(season(target.month))].depth_to_water_m
    watch,critical,rule=thresholds(g,target)
    sm=float(ss.median()) if len(ss) else float(np.median(hist))
    f=dict(depth_now=now,lag2=lag(2),lag3=lag(3),lag6=lag(6),lag12=lag(12),change_1=now-lag(2),
           hist_med=float(np.median(hist)),hist_iqr=float(np.quantile(hist,.75)-np.quantile(hist,.25)),hist_n=len(hist),
           target_month_sin=np.sin(2*np.pi*target.month/12),target_month_cos=np.cos(2*np.pi*target.month/12),
           target_month_hist_med=float(same.median()) if len(same) else np.nan,season_hist_med=sm,season_med_anomaly=now-sm,
           watch_threshold=watch,critical_threshold=critical,distance_to_critical=now-critical,lat=last.lat,lon=last.lon,
           label_rule=rule,history_rate=float(np.mean(hist>=critical)) if np.isfinite(critical) else np.nan)
    for n in (3,6,12):f[f'recent{n}_med']=x[x.index>=target-pd.DateOffset(months=n)].median()
    return f


def pairs(data):
    out=[]
    for sid,g in data.sort_values('date').groupby('station_id'):
        g=g.reset_index(drop=True)
        for i in range(1,len(g)):
            r=g.iloc[i];prev=g.iloc[i-1]
            if prev.date!=r.date-pd.offsets.MonthBegin(1):continue
            f=features(g.iloc[:i],r.date)
            known=np.isfinite(f['critical_threshold'])
            out.append(dict(f,station_id=sid,date=r.date,origin_date=prev.date,actual_depth_m=r.depth_to_water_m,
                            actual_critical=float(r.depth_to_water_m>=f['critical_threshold']) if known else np.nan))
    return pd.DataFrame(out).sort_values(['date','station_id']).reset_index(drop=True)


def fit_reg(name,d,columns=FEATURES):
    if name in REG[:3]:return None
    imp=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
    if name=='ridge_residual':model=make_pipeline(imp,StandardScaler(),Ridge(alpha=25))
    elif name=='elastic_residual':model=make_pipeline(imp,StandardScaler(),ElasticNet(alpha=.08,l1_ratio=.25,max_iter=3000))
    else:model=make_pipeline(imp,HistGradientBoostingRegressor(loss='absolute_error',max_iter=100,max_leaf_nodes=7,min_samples_leaf=18,l2_regularization=4,random_state=42))
    y=d.actual_depth_m-(d.depth_now if name.endswith('residual') else 0)
    return model.fit(d[columns],y)


def predict_reg(name,m,d,columns=FEATURES):
    if name=='persistence':return d.depth_now.to_numpy()
    if name=='seasonal_naive':return d.lag12.fillna(d.depth_now).to_numpy()
    if name=='seasonal_median':return d.target_month_hist_med.fillna(d.season_hist_med).to_numpy()
    p=m.predict(d[columns])+(d.depth_now.to_numpy() if name.endswith('residual') else 0)
    return np.maximum(p,0)


def fit_cls(name,d,columns=FEATURES):
    if name in CLS[:2]:return None
    z=d[d.actual_critical.notna()];imp=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
    if name=='logistic':m=make_pipeline(imp,StandardScaler(),LogisticRegression(C=.25,max_iter=1000,class_weight='balanced'))
    else:m=make_pipeline(imp,HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=7,min_samples_leaf=18,l2_regularization=4,class_weight='balanced',random_state=42))
    return m.fit(z[columns],z.actual_critical)


def predict_cls(name,m,d,columns=FEATURES):
    if name=='persistence':return (d.depth_now>=d.critical_threshold).astype(float).to_numpy()
    if name=='history_rate':return d.history_rate.to_numpy()
    return m.predict_proba(d[columns])[:,1]


def scores_reg(d,p):
    return dict(n=len(d),mae_m=mean_absolute_error(d.actual_depth_m,p),rmse_m=np.sqrt(mean_squared_error(d.actual_depth_m,p)))


def scores_cls(d,p,t):
    k=d.actual_critical.notna().to_numpy();y=d.actual_critical.to_numpy()[k];p=p[k];flag=p>=t
    return dict(n=int(k.sum()),n_total=len(d),coverage=float(k.mean()),critical_n=int(y.sum()),threshold=float(t),
                f1=f1_score(y,flag,zero_division=0),precision=precision_score(y,flag,zero_division=0),recall=recall_score(y,flag,zero_division=0),brier=brier_score_loss(y,p))


def train(data):
    p=pairs(data);p.to_csv(OUT/'monthly_forecast_pairs.csv',index=False)
    tr=p[p.date.lt('2023-01-01')];v=p[p.date.between('2023-01-01','2023-12-31')];cal=p[p.date.between('2024-01-01','2024-12-31')];te=p[p.date.ge('2025-01-01')]
    assert tr.date.max()<v.date.min()<cal.date.min()<te.date.min()
    reg_scores=[dict(model=n,**scores_reg(v,predict_reg(n,fit_reg(n,tr),v))) for n in REG]
    rsel=min(reg_scores,key=lambda r:r['mae_m'])['model']
    c_scores=[]
    for n in CLS:
        pr=predict_cls(n,fit_cls(n,tr),v)
        for t in ([.5] if n=='persistence' else np.arange(.2,.81,.05)):
            c_scores.append(dict(model=n,**scores_cls(v,pr,t)))
    # Favor balanced detection, then stronger recall on development targets.
    best=max(c_scores,key=lambda r:(r['f1'],r['recall'])); csel=best['model'];threshold=best['threshold']
    pd.DataFrame(reg_scores).to_csv(OUT/'regression_selection_2023.csv',index=False);pd.DataFrame(c_scores).to_csv(OUT/'stress_selection_2023.csv',index=False)
    tr2=pd.concat([tr,v]);result=[];pred=te[['station_id','date','origin_date','actual_depth_m','actual_critical','watch_threshold','critical_threshold','label_rule']].copy()
    for n in REG:
        m=fit_reg(n,tr2);pr=predict_reg(n,m,te);pred[n+'_depth']=pr
        result.append(dict(task='regression',model=n,chosen=n==rsel,**scores_reg(te,pr)))
        if n==rsel:
            residual=abs(cal.actual_depth_m-predict_reg(n,m,cal));q=float(np.quantile(residual,min(1,np.ceil((len(cal)+1)*.8)/len(cal)),method='higher'))
            pred['q10']=np.maximum(pr-q,0);pred['q90']=pr+q;pred['q50']=pr
            interval=dict(calibration_n=len(cal),nominal_coverage=.8,test_coverage=float(te.actual_depth_m.between(pred.q10,pred.q90).mean()),mean_width_m=float((pred.q90-pred.q10).mean()),radius_m=q)
    for n in CLS:
        m=fit_cls(n,tr2);pr=predict_cls(n,m,te);pred[n+'_critical_prob']=pr
        # Use each candidate's threshold from 2023 only.
        t=max((x for x in c_scores if x['model']==n),key=lambda r:(r['f1'],r['recall']))['threshold']
        result.append(dict(task='stress',model=n,chosen=n==csel,**scores_cls(te,pr,t)))
        if n==csel:pred['p_critical']=np.where(te.actual_critical.notna(),pr,np.nan);pred['critical_flag']=np.where(te.actual_critical.notna(),pr>=threshold,np.nan)
    pred['stress_label']=np.where(pred.critical_threshold.isna(),'unknown',np.where(pred.critical_flag.eq(1),'critical',np.where(pred.q50.ge(pred.watch_threshold),'watch','safe')))
    pred.to_csv(OUT/'test_predictions_2025_2026.csv',index=False);pd.DataFrame(result).to_csv(OUT/'test_metrics_2025_2026.csv',index=False)
    # Keep the retrospective fit for reproducibility. No deployment promotion:
    # on the held-out period the simple persistence MAE remains stronger.
    bundle=dict(regression_name=rsel,regression=fit_reg(rsel,tr2),classification_name=csel,classification=fit_cls(csel,tr2),
                critical_probability_threshold=threshold,interval_radius_m=q,training_last_target=str(tr2.date.max().date()),features=FEATURES)
    joblib.dump(bundle,OUT/'monthly_pilot_retrospective_model.joblib')
    audit=dict(train=len(tr),selection=len(v),calibration=len(cal),test=len(te),test_stations=int(te.station_id.nunique()),selected_regression=rsel,selected_stress=csel,
               interval=interval,note='New state manual monthly network; different stations/cadence from original V2. Not a direct V2 accuracy improvement claim. No rainfall yet; project-defined stress labels from origin-only station history.')
    (OUT/'pilot_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8');print(json.dumps(audit,indent=2));print(pd.DataFrame(result).to_string(index=False))


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    d=pd.read_csv(DATA/'kgwa_monthly_observations.csv',parse_dates=['date']);assert not d.duplicated(['station_id','date']).any()
    train(d)
