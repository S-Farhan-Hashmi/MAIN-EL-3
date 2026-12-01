"""Conservative second-pass benchmark, selected exclusively on pre-2013 folds.

Revisit the original HGB architecture with the updated rain archive, then
compare pooling, a persistence shrinkage challenger, and simple baselines.
The existing 2021–24 test has already been viewed; this comparison is retrospective.
"""
from pathlib import Path
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder,StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.impute import SimpleImputer
import seasonal_v3 as s

ROOT=s.ROOT;DATA=s.DATA;OUT=ROOT/'refined_seasonal_results'
NUM=['depth_now','prev_depth','change1','change2','days_since_prev','origin_month','rain1','rain3','rain6','rain12',
     'prior_mean','prior_season_mean','prior_season_anomaly','prior_season_percentile','recent_trend_per_year','prior_season_change_mean',
     'rain3_anomaly','rain12_anomaly','rain3_z']
CAT=['station_id','well_type','origin_season','nominal_next_season']
NAMES=['persistence','station_drift','hgb_v2style','hgb_v2style_shrink25','hgb_v2style_shrink50','ridge_v2style','hgb_v3_features']


def add_legacy_features(p,panel,raw):
    ref=raw.dropna(subset=['well_type']).drop_duplicates('station_id').set_index('station_id').well_type
    frames=[]
    for sid,g in p.groupby('station_id'):
        h=panel[panel.station_id.eq(sid)].sort_values('obs_date')
        rows=[]
        for r in g.itertuples():
            prior=h[h.available_date.lt(r.issue_date)];same=prior[prior.season.eq(r.nominal_next_season)].depth
            tr=prior.assign(change=prior.depth.diff());changes=tr[tr.season.eq(r.nominal_next_season)].change.dropna()
            d=dict(station_id=sid,origin_date=r.origin_date,origin_month=r.origin_date.month,well_type=ref.get(sid,'unknown'),
                   prior_mean=prior.depth.mean(),prior_season_mean=same.mean(),
                   prior_season_anomaly=r.depth_now-same.mean() if len(same) else np.nan,
                   prior_season_percentile=(same.le(r.depth_now)).mean() if len(same) else np.nan,
                   prior_season_change_mean=changes.mean() if len(changes) else tr.change.mean())
            rows.append(d)
        frames.append(pd.DataFrame(rows))
    return p.merge(pd.concat(frames,ignore_index=True),on=['station_id','origin_date'],validate='one_to_one')


def encoder(impute=False,scale=False):
    numerical=make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler()) if impute else 'passthrough'
    return ColumnTransformer([('number',numerical,NUM),('category',OneHotEncoder(handle_unknown='ignore',sparse_output=False),CAT)],remainder='drop')


def model(name,q=.5):
    if 'hgb_v2style' in name:
        return make_pipeline(encoder(),HistGradientBoostingRegressor(loss='quantile',quantile=q,max_iter=200,learning_rate=.05,max_leaf_nodes=8,min_samples_leaf=10,l2_regularization=1,random_state=42,early_stopping=False))
    if name=='ridge_v2style':return make_pipeline(encoder(True),Ridge(alpha=30))
    if name=='hgb_v3_features':return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),HistGradientBoostingRegressor(loss='quantile',quantile=q,max_iter=130,learning_rate=.05,max_leaf_nodes=8,min_samples_leaf=14,l2_regularization=3,random_state=42,early_stopping=False))
    return None


def fit(name,d,q=.5):
    m=model(name,q)
    if m is not None:
        x=d[s.FEATURES] if name=='hgb_v3_features' else d
        m.fit(x,d.target_depth_m-d.depth_now)
    return m


def pred(name,m,d):
    if name=='persistence':return d.depth_now.to_numpy()
    if name=='station_drift':return np.maximum(d.depth_now+d.seasonal_change_med,0).to_numpy()
    x=d[s.FEATURES] if name=='hgb_v3_features' else d
    change=m.predict(x)
    scale=.75 if name.endswith('shrink25') else (.5 if name.endswith('shrink50') else 1.)
    return np.maximum(d.depth_now.to_numpy()+scale*change,0)


def train_scope(d,scope):
    # Reproduce legacy eligibility: previous observed depth and complete 3-month rain.
    d=d[d.prev_depth.notna()&d.rain3.notna()]
    return d[d.scope.eq('original_8_wells')] if scope=='original' else d


def choose(d):
    orig=d[d.scope.eq('original_8_wells')&d.horizon_days.le(365)]
    historical=d[d.target_available_date.lt('2013-01-01')];o=orig[orig.target_available_date.lt('2013-01-01')]
    scores=[]
    for scope in ('original','expanded'):
        temporal={n:[] for n in NAMES};targets=[];station_errors={n:[] for n in NAMES}
        def variants(a,b):
            fitted={n:fit(n,a) for n in NAMES if 'shrink' not in n}
            for n in NAMES:
                m=fitted['hgb_v2style'] if 'shrink' in n else fitted[n]
                yield n,pred(n,m,b)
        # Distinct annual expanding windows throughout the pre-2013 period.
        for year in sorted(o.target_date.dt.year.unique()):
            a=train_scope(historical[historical.target_available_date.lt(f'{year}-01-01')],scope)
            b=o[o.target_date.dt.year.eq(year)]
            if len(a)<60 or len(b)<2:continue
            for n,pr in variants(a,b):temporal[n].extend(pr)
            targets.extend(b.target_depth_m)
        # Hold out whole original wells inside the same historical period.
        for sid,b in o.groupby('station_id'):
            if len(b)<5:continue
            a=train_scope(historical[historical.station_id.ne(sid)],scope)
            if len(a)<60:continue
            for n,pr in variants(a,b):station_errors[n].append(s.reg_metrics(b.target_depth_m,pr)['mae_m'])
        for name in NAMES:
            time_mae=s.reg_metrics(targets,temporal[name])['mae_m'];loso=float(np.mean(station_errors[name]))
            scores.append(dict(scope=scope,model=name,n_temporal=len(targets),temporal_mae=time_mae,loso_mae=loso,robust_score=(time_mae+loso)/2))
    return min(scores,key=lambda z:z['robust_score']),pd.DataFrame(scores)


def fit_calibrate(d,selected):
    name,scope=selected['model'],selected['scope'];train=train_scope(d[d.target_available_date.lt('2013-01-01')],scope)
    cal=d[d.scope.eq('original_8_wells')&d.target_date.ge('2013-01-01')&d.target_available_date.lt('2021-01-01')&d.prev_depth.notna()]
    m=fit(name,train);median=pred(name,m,cal)
    # Fit conditional quantile tails with the legacy architecture regardless of central selection.
    tail_name='hgb_v2style';tails=[fit(tail_name,train,q) for q in (.1,.9)]
    low,high=interval(tails,cal,median)
    lev=min(1.,np.ceil((len(cal)+1)*.9)/len(cal))
    adj_low=max(0.,float(np.quantile(low-cal.target_depth_m.to_numpy(),lev,method='higher')))
    adj_high=max(0.,float(np.quantile(cal.target_depth_m.to_numpy()-high,lev,method='higher')))
    return dict(model_name=name,scope=scope,model=m,tail_models=tails,adj_low=adj_low,adj_high=adj_high,calibration_n=len(cal),train_n=len(train),training_last_target=str(train.target_available_date.max().date()))


def interval(tails,d,mid):
    a,b=[pred('hgb_v2style',m,d) for m in tails]
    return np.minimum(np.minimum(a,b),mid),np.maximum(np.maximum(a,b),mid)


def predict(bundle,d):
    mid=pred(bundle['model_name'],bundle['model'],d);lo,hi=interval(bundle['tail_models'],d,mid)
    return np.maximum(lo-bundle['adj_low'],0),mid,hi+bundle['adj_high']


def main():
    OUT.mkdir(exist_ok=True)
    p=pd.read_csv(s.OUT/'seasonal_pairs.csv',dtype={'station_id':str},parse_dates=['origin_date','issue_date','target_date','target_available_date'])
    raw=pd.read_csv(DATA/'quarterly_observations.csv',dtype={'station_id':str},parse_dates=['date'])
    d=add_legacy_features(p,s.panel(raw),raw)
    selected,selection=choose(d);selection.to_csv(OUT/'pre2013_candidate_selection.csv',index=False)
    b=fit_calibrate(d,selected)
    legacy=pd.read_csv(DATA/'original_v2_regression_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
    te=legacy[['station_id','origin_date','target_date','q50','q10','q90','target_depth_m']].rename(columns={'q50':'v2_q50','q10':'v2_q10','q90':'v2_q90','target_depth_m':'reference_depth'}).merge(d,on=['station_id','origin_date','target_date'],validate='one_to_one')
    assert len(te)==47 and np.allclose(te.reference_depth,te.target_depth_m,atol=.005)
    lo,mid,hi=predict(b,te);te['v3_q10']=lo;te['v3_q50']=mid;te['v3_q90']=hi
    scores=[]
    for scope,z in [('all_47',te),('primary_44',te[te.horizon_days.le(365)])]:
        for name,pr in [('v2_quantile',z.v2_q50),('v3_refined',z.v3_q50),('persistence',z.depth_now)]:scores.append(dict(scope=scope,model=name,**s.reg_metrics(z.target_depth_m,pr)))
        for name in ('v2','v3'):
            scores.append(dict(scope=scope,model=name+'_interval',n=len(z),coverage=float(z.target_depth_m.between(z[f'{name}_q10'],z[f'{name}_q90']).mean()),mean_width_m=float((z[f'{name}_q90']-z[f'{name}_q10']).mean())))
    te.to_csv(OUT/'same_row_predictions.csv',index=False);pd.DataFrame(scores).to_csv(OUT/'same_row_metrics.csv',index=False)
    joblib.dump(b,OUT/'refined_retrospective.joblib')
    audit=dict(selected=selected,train_n=b['train_n'],calibration_n=b['calibration_n'],adjustment_low_m=b['adj_low'],adjustment_high_m=b['adj_high'],training_last_target=b['training_last_target'],note='Retrospective after earlier benchmark review; no previously unseen original-well test data.')
    (OUT/'audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8');print(json.dumps(audit,indent=2));print(pd.DataFrame(scores).to_string(index=False))


if __name__=='__main__':main()
