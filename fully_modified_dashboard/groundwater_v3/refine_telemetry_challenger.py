"""Conservative telemetry routing after the first retrospective benchmark.

No 2026 outcomes participate in policy or interval selection. Because the
prior 2026 benchmark has already been viewed, this is a post-development
retrospective comparison rather than an independent new holdout.
"""
from pathlib import Path
import json
import joblib
import numpy as np
import pandas as pd
import telemetry_challenger as t

OUT=t.ROOT/'telemetry_refined_results'
MIX=['trend_half','trend_three_quarters','seasonal_delta_half','seasonal_trend_half','naive_half','consistent_trend']


def mixed(name,d):
    now=d.depth_now.to_numpy();trend=t.pred_reg('trend30',None,d);season=t.pred_reg('seasonal_delta',None,d);naive=t.pred_reg('seasonal_naive',None,d)
    if name=='trend_half':p=.5*now+.5*trend
    elif name=='trend_three_quarters':p=.25*now+.75*trend
    elif name=='seasonal_delta_half':p=.5*now+.5*season
    elif name=='seasonal_trend_half':p=.5*trend+.5*season
    elif name=='naive_half':p=.5*now+.5*naive
    elif name=='consistent_trend':
        sign=(np.sign(d.slope30)==np.sign(d.slope90))&d.slope30.notna()&d.slope90.notna()&d.recent30_n.ge(20)
        w=np.where(sign,.8,.25);p=(1-w)*now+w*trend
    else:raise ValueError(name)
    return np.maximum(p,0)


def prediction(scope,name,model,d):
    return mixed(name,d) if scope=='mix' else t.pred_reg(name,model,d)


def selection(dev,sensor,h):
    z=dev[dev.sensor.eq(sensor)].copy();out=[]
    candidates=t.POLICIES+[('mix',n) for n in MIX]
    for scope,n in candidates:
        p=mixed(n,z) if scope=='mix' else z[t.col(scope,n)].to_numpy()
        err=np.abs(p-z.actual_depth_m.to_numpy());months=z.target_date.dt.to_period('M')
        by_month=pd.Series(err).groupby(months.reset_index(drop=True)).mean()
        out.append(dict(sensor=sensor,horizon=h,scope=scope,model=n,validation_rows=len(z),validation_folds=z.validation_fold.nunique(),validation_months=len(by_month),
                        mae_m=float(err.mean()),month_macro_mae_m=float(by_month.mean())))
    base=next(r for r in out if r['model']=='persistence')
    if base['validation_folds']<2 or base['validation_months']<6:
        chosen=base;reason='insufficient_independent_development_periods_use_persistence'
    else:
        chosen=min(out,key=lambda r:r['month_macro_mae_m']);reason='month_balanced_development_mae'
        # A small difference in a serially correlated sample is not enough to
        # promote a more complex model; permit any simple baseline at >=2% gain.
        if chosen['month_macro_mae_m']>=.98*base['month_macro_mae_m']:
            chosen=base;reason='less_than_two_percent_development_gain'
    return chosen,reason,out


def empirical_radius(dev,cal,dev_pred,cal_pred):
    """Use earlier OOF predictions and disjoint calibration residuals.

    Estimated conditional interval, not a formal conformal coverage guarantee:
    development predictions also informed model selection. Target seasons are
    known in advance for a fixed horizon. A pooled fallback requires 20 errors.
    """
    a=pd.DataFrame({'target_date':dev.target_date.to_numpy(),'error':abs(dev.actual_depth_m.to_numpy()-dev_pred)})
    c=pd.DataFrame({'target_date':cal.target_date.to_numpy(),'error':abs(cal.actual_depth_m.to_numpy()-cal_pred)})
    x=pd.concat([a,c],ignore_index=True);x['season']=pd.to_datetime(x.target_date).map(t.season_group)
    def quant(y):return float(np.quantile(y,min(1.,np.ceil((len(y)+1)*.8)/len(y)),method='higher')) if len(y)>=20 else np.nan
    pooled=quant(x.error);result={}
    for s in ('dry','monsoon','post_monsoon'):
        z=x[x.season.eq(s)];result[s]={'radius_m':quant(z.error) if len(z)>=20 else pooled,'n':len(z),'source':'pretest_seasonal_empirical' if len(z)>=20 else 'pretest_pooled_empirical'}
    return result


def test_horizon(h):
    p=pd.read_csv(t.OUT/f'pairs_{h}d.csv',dtype={'sensor':str},parse_dates=['origin_date','target_date'],float_precision='round_trip')
    dev=pd.read_csv(t.OUT/f'development_predictions_{h}d.csv',dtype={'sensor':str},parse_dates=['origin_date','target_date'],float_precision='round_trip')
    old=pd.read_csv(t.OUT/f'test_predictions_{h}d.csv',dtype={'sensor':str},parse_dates=['origin_date','target_date'],float_precision='round_trip')
    train=p[p.target_date.le(t.FIT_END)];cal=p[p.origin_date.gt(t.FIT_END)&p.origin_date.lt('2025-10-01')&p.target_date.lt(t.TEST_START)]
    scores=[];rows=[];candidates=[];routes={};intervals=[]
    for sensor in t.FOCUS:
        choice,reason,cand=selection(dev,sensor,h);candidates.extend(cand);scope,name=choice['scope'],choice['model']
        z=old[old.sensor.eq(sensor)].copy();dv=dev[dev.sensor.eq(sensor)];cz=cal[cal.sensor.eq(sensor)].copy()
        model=None
        if scope not in ('mix','baseline'):
            a=t.fit_scope(train,scope,z.network.iloc[0]);a=a if len(a)>=60 else train
            model=t.fit_reg(name.removesuffix('_blend'),a)
        pred=prediction(scope,name,model,z);cp=prediction(scope,name,model,cz)
        dp=mixed(name,dv) if scope=='mix' else dv[t.col(scope,name)].to_numpy()
        rad=empirical_radius(dv,cz,dp,cp);z['refined_radius']=z.target_date.map(lambda a:rad[t.season_group(a)]['radius_m'])
        z['refined_q50']=pred;z['refined_q10']=np.maximum(pred-z.refined_radius,0);z['refined_q90']=pred+z.refined_radius
        z['refined_regression_model']=name;z['refined_scope']=scope;z['selection_reason']=reason
        for s,r in rad.items():intervals.append(dict(sensor=sensor,horizon=h,season=s,**r))
        for label,pr in [('persistence',z.depth_now),('initial_selected',z.selected_depth_m),('refined',z.refined_q50)]:
            scores.append(dict(sensor=sensor,horizon=h,model=label,selected_name=name if label=='refined' else (z.regression_model.iloc[0] if label=='initial_selected' else 'persistence'),
                               selection_reason=reason if label=='refined' else '',**t.metrics(z.actual_depth_m,pr)))
        scores[-1]['coverage']=float(z.actual_depth_m.between(z.refined_q10,z.refined_q90).mean());scores[-1]['width_m']=float((z.refined_q90-z.refined_q10).mean())
        rows.append(z);routes[sensor]=dict(scope=scope,name=name,model=model,intervals=rad,selection_reason=reason,policy=choice)
    r=pd.DataFrame(scores);r.to_csv(OUT/f'refined_regression_metrics_{h}d.csv',index=False);pd.concat(rows,ignore_index=True).to_csv(OUT/f'refined_test_predictions_{h}d.csv',index=False)
    pd.DataFrame(candidates).to_csv(OUT/f'development_selection_{h}d.csv',index=False);pd.DataFrame(intervals).to_csv(OUT/f'interval_calibration_{h}d.csv',index=False)
    joblib.dump(dict(horizon=h,routes=routes,fit_cutoff=str(t.FIT_END.date())),OUT/f'refined_telemetry_{h}d.joblib');return r


def latest_refined(data,rain,h,as_of):
    b=joblib.load(OUT/f'refined_telemetry_{h}d.joblib');original=t.latest_challenger(data,rain,h,as_of);rows=[]
    for r in original.to_dict('records'):
        route=b['routes'][r['sensor']];r['model_version']='refined_telemetry_research_candidate';r['regression_name']=route['name'];r['regression_scope']=route['scope'];r['selection_reason']=route['selection_reason']
        if r['forecast_status']=='candidate_fresh_research_only':
            g=data[data.sensor.eq(r['sensor'])&data.day.le(r['origin_date'])].sort_values('day');x=pd.DataFrame([t.get_features(g,r['origin_date'],h,rain)])
            p=float(prediction(route['scope'],route['name'],route['model'],x)[0]);radius=route['intervals'][t.season_group(r['target_date'])]['radius_m'];r.update(q50=p,q10=max(0,p-radius),q90=p+radius)
            # The initial stress classifier may use its original point forecast;
            # do not silently recompute a new classifier with new regression outputs.
            r['stress_policy_note']='original telemetry stress challenger kept separately; provisional, not official stress status'
            r['p_critical_initial']=r['p_critical'];r['stress_label_initial']=r['stress_label'];r['p_critical']=np.nan;r['stress_label']='unknown'
        rows.append(r)
    return pd.DataFrame(rows)


if __name__=='__main__':
    OUT.mkdir(exist_ok=True);r=pd.concat([test_horizon(h) for h in t.HORIZONS],ignore_index=True);r.to_csv(OUT/'combined_refined_regression.csv',index=False)
    d=t.load_daily();rain=t.rain_inputs(d);pd.concat([latest_refined(d,rain,h,t.AS_OF) for h in t.HORIZONS],ignore_index=True).to_csv(OUT/'refined_latest_forecast.csv',index=False)
    print(r.to_string(index=False));print('Refined policy selected from development only; 2026 outcomes already viewed in first benchmark; independent prospective test still required.')
