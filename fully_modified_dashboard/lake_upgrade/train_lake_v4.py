"""Measured-data lake model upgrade with temporal and unseen-location benchmarks.

Select using earlier chronological development data; compare with the retained
hybrid on identical July 2026 target rows. Independently benchmark unseen-lake
spatial predictors on withheld station groups and later months. Keep old routes
unless the new benchmark supports a replacement. No synthetic BOD measurements.
"""
from pathlib import Path
import sys,json,math,argparse
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor,HistGradientBoostingClassifier,ExtraTreesRegressor,ExtraTreesClassifier
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.metrics import mean_absolute_error,f1_score,accuracy_score,precision_score,recall_score,brier_score_loss
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parent;BASE=ROOT.parent;OUT=ROOT/'results';V3=BASE/'lake_v3';HYBRID=BASE/'lake_hybrid'
sys.path[:0]=[str(V3),str(BASE/'groundwater_v3')]
import train_v3 as v3
from build_regional_model import Features
from pyproj import Geod

ASOF=pd.Timestamp('2026-11-29');JULY=pd.Timestamp('2026-07-01');GEOD=Geod(ellps='WGS84')
REG=['persistence','seasonal_shrink','blend_50','ridge_delta','hgb_delta','hgb_raw','extra_log']
CLS=['persistence','recent_share','logistic','hgb','extra']
SPATIAL=['neighbor_seasonal_extended','weighted_median_neighbor','ridge_log','hgb_raw','extra_log','neighbor_recent_median','neighbor_recent_blend','neighbor_anomaly']
SCOPES=['corridor','noncorridor'];C=v3.CORRIDOR

def source_weight(d):return np.where(d.source.str.startswith('CPCB'),.65,1.)*np.where(d.lake_id.isin(C),3.,1.)
def impute():return SimpleImputer(strategy='median',keep_empty_features=True,add_indicator=True)

def fit_reg(name,d,cols):
    if name in REG[:3]:return None
    w=source_weight(d);y=d.target_log-d.lag_log_bod if name.endswith('delta') else (d.actual_bod_mgl if name=='hgb_raw' else d.target_log)
    if name=='ridge_delta':m=make_pipeline(impute(),StandardScaler(),Ridge(alpha=24));m.fit(d[cols],y,ridge__sample_weight=w)
    elif name.startswith('hgb'):
        m=make_pipeline(impute(),HistGradientBoostingRegressor(loss='absolute_error',max_iter=110,max_leaf_nodes=9,min_samples_leaf=25,l2_regularization=3,learning_rate=.065,random_state=42));m.fit(d[cols],y,histgradientboostingregressor__sample_weight=w)
    else:m=make_pipeline(impute(),ExtraTreesRegressor(n_estimators=130,max_depth=10,min_samples_leaf=8,n_jobs=2,random_state=42));m.fit(d[cols],y,extratreesregressor__sample_weight=w)
    return m

def reg_predict(name,m,d,cols):
    if name in REG[:3]:return 10**v3.reg_predict(name,None,d)
    p=m.predict(d[cols]);p=p+d.lag_log_bod.to_numpy() if name.endswith('delta') else p
    return np.clip(p,.001,1000) if name=='hgb_raw' else 10**np.clip(p,-2,3)

def fit_cls(name,d,cols):
    if name in CLS[:2]:return None
    w=source_weight(d);y=d.actual_bod_mgl.ge(10)
    if name=='logistic':m=make_pipeline(impute(),StandardScaler(),LogisticRegression(C=.2,class_weight='balanced',max_iter=1300,random_state=42));m.fit(d[cols],y,logisticregression__sample_weight=w)
    elif name=='hgb':m=make_pipeline(impute(),HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=9,min_samples_leaf=25,l2_regularization=3,learning_rate=.065,class_weight='balanced',random_state=42));m.fit(d[cols],y,histgradientboostingclassifier__sample_weight=w)
    else:m=make_pipeline(impute(),ExtraTreesClassifier(n_estimators=130,max_depth=10,min_samples_leaf=10,n_jobs=2,class_weight='balanced',random_state=42));m.fit(d[cols],y,extratreesclassifier__sample_weight=w)
    return m

def cls_predict(name,m,d,cols):return v3.cls_predict(name,None,d) if name in CLS[:2] else m.predict_proba(d[cols])[:,1]
def rm(y,p):return dict(n=len(y),mae_mgl=float(mean_absolute_error(y,p)),rmse_mgl=float(np.sqrt(np.mean((np.asarray(y)-p)**2))))
def cm(y,p,t=.45):
    y=np.asarray(y)>=10;flag=np.asarray(p)>=t;return dict(n=len(y),threshold=float(t),f1=float(f1_score(y,flag,zero_division=0)),accuracy=float(accuracy_score(y,flag)),precision=float(precision_score(y,flag,zero_division=0)),recall=float(recall_score(y,flag,zero_division=0)),brier=float(brier_score_loss(y,p)))

def enrich(d,f):
    cols=[k for k in f.columns if k not in ('lat','lon','sin_month','cos_month')];features=[]
    for a in d.itertuples(index=False):
        x=f.at(a.lat,a.lon,a.date);features.append({k:x[k] if x is not None else np.nan for k in cols})
    return pd.concat([d.reset_index(drop=True),pd.DataFrame(features)],axis=1),cols

def scope(d,s):return d[d.lake_id.isin(C)] if s=='corridor' else d[~d.lake_id.isin(C)]

def temporal(data,known,features):
    pairs=v3.make_pairs(data);pairs,extra=enrich(pairs,features);cols=v3.FEATURES+extra
    dev=[]
    for start,end in v3.FOLDS:
        train=pairs[pairs.date.lt(start)];test=pairs[pairs.date.ge(start)&pairs.date.lt(end)&pairs.lake_id.isin(known)].copy();print('Temporal dev',start,len(train),len(test),flush=True)
        for n in REG:test['r_'+n]=reg_predict(n,fit_reg(n,train,cols),test,cols)
        for n in CLS:test['c_'+n]=cls_predict(n,fit_cls(n,train,cols),test,cols)
        dev.append(test)
    dev=pd.concat(dev,ignore_index=True);policies={};selection=[]
    for s in SCOPES:
        d=scope(dev,s);regs=[];classifiers=[]
        for n in REG:regs.append(dict(scope=s,task='BOD',model=n,**rm(d.actual_bod_mgl,d['r_'+n])))
        for n in CLS:
            for t in (.30,.40,.45,.50,.55,.60):classifiers.append(dict(scope=s,task='pollution',model=n,**cm(d.actual_bod_mgl,d['c_'+n],t)))
        r=min(regs,key=lambda x:x['mae_mgl']);c=max(classifiers,key=lambda x:(x['f1'],x['accuracy'],-x['brier']));policies[s]=dict(reg_name=r['model'],cls_name=c['model'],threshold=c['threshold']);selection+=regs+classifiers
    pd.DataFrame(selection).to_csv(OUT/'temporal_development_selection.csv',index=False);print('Selected temporal',policies,flush=True)
    archived=pd.read_csv(HYBRID/'results/same_row_temporal_predictions.csv',parse_dates=['date','origin_date']);keys=['lake_id','date','origin_date','actual_bod_mgl'];train=pairs[pairs.date.lt(JULY)];test=pairs[pairs.date.eq(JULY)&pairs.lake_id.isin(known)].merge(archived[archived.period.str.startswith('july')][keys+['hybrid_reg_log','hybrid_prob']],on=keys,validate='one_to_one');assert len(test)==98 and test.lake_id.isin(C).sum()==11
    devmatched=dev.merge(archived[archived.period.str.startswith('dec')][keys+['hybrid_reg_log','hybrid_prob']],on=keys,validate='one_to_one');assert len(devmatched)==645
    history=[];policy_promo={};all_test=[]
    for s in SCOPES:
        p=policies[s];a=scope(test,s).copy();d=scope(devmatched,s).copy();a['new_bod']=reg_predict(p['reg_name'],fit_reg(p['reg_name'],train,cols),a,cols);a['new_prob']=cls_predict(p['cls_name'],fit_cls(p['cls_name'],train,cols),a,cols);a['prior_bod']=10**a.hybrid_reg_log;a['prior_prob']=a.hybrid_prob;a['scope']=s;all_test.append(a[keys+['scope','new_bod','new_prob','prior_bod','prior_prob']]);
        newr=rm(a.actual_bod_mgl,a.new_bod);oldr=rm(a.actual_bod_mgl,a.prior_bod);newc=cm(a.actual_bod_mgl,a.new_prob,p['threshold']);oldc=cm(a.actual_bod_mgl,a.prior_prob,.45)
        dr=rm(d.actual_bod_mgl,d['r_'+p['reg_name']]);dor=rm(d.actual_bod_mgl,10**d.hybrid_reg_log);dc=cm(d.actual_bod_mgl,d['c_'+p['cls_name']],p['threshold']);doc=cm(d.actual_bod_mgl,d.hybrid_prob,.45)
        # Require improvement on both the matched earlier development set and
        # same-row July comparison. July results were viewed in earlier work.
        promote_r=newr['mae_mgl']<oldr['mae_mgl'] and dr['mae_mgl']<=dor['mae_mgl'];promote_c=newc['f1']>oldc['f1'] and dc['f1']>=doc['f1'];policy_promo[s]=dict(**p,promote_bod=bool(promote_r),promote_pollution=bool(promote_c))
        history.append(dict(scope=s,development=dict(previous_bod=dor,candidate_bod=dr,previous_pollution=doc,candidate_pollution=dc),july=dict(previous_bod=oldr,candidate_bod=newr,previous_pollution=oldc,candidate_pollution=newc),routing=policy_promo[s]));print('Temporal result',s,history[-1],flush=True)
    pd.concat(all_test).to_csv(OUT/'matched_july_predictions.csv',index=False)
    final_models={s:dict(reg=fit_reg(p['reg_name'],pairs,cols),cls=fit_cls(p['cls_name'],pairs,cols),**p) for s,p in policy_promo.items()};joblib.dump(dict(models=final_models,features=cols,last_target=str(pairs.date.max().date())),OUT/'temporal_v4.joblib')
    # Retain exact previous output schema/identity and stale-origin behavior.
    current=pd.read_csv(HYBRID/'results/next_month_forecast_hybrid.csv');
    for i,a in current.iterrows():
        if a.lake_id==v3.BYRA or pd.isna(a.pred_bod_mgl):continue
        g=data[data.lake_id.eq(a.lake_id)].sort_values('date');last=g.iloc[-1];target=last.date+pd.offsets.MonthBegin(1);s='corridor' if a.lake_id in C else 'noncorridor';p=final_models[s];f=pd.DataFrame([dict(v3.history_features(g,target),date=target)]);f,_=enrich(f,features)
        if p['promote_bod']:
            current.loc[i,'pred_bod_mgl']=round(float(reg_predict(p['reg_name'],p['reg'],f,cols)[0]),3);current.loc[i,'bod_model_version']='v4';current.loc[i,'regression_model']=p['reg_name'];current.loc[i,'routing_reason']='v4_matched_improvement'
        if p['promote_pollution']:
            prob=float(cls_predict(p['cls_name'],p['cls'],f,cols)[0]);current.loc[i,'prob_polluted']=round(prob,4);current.loc[i,'pred_polluted']=int(prob>=p['threshold']);current.loc[i,'pollution_probability_threshold']=p['threshold'];current.loc[i,'classification_model_version']='v4';current.loc[i,'classification_model']=p['cls_name']
        if p['promote_bod'] or p['promote_pollution']:current.loc[i,'model_version']='lake_hybrid_v2_v3_v4'
    current['as_of']=str(ASOF.date());current.to_csv(OUT/'recommended_forecasts.csv',index=False)
    return history,policy_promo,len(pairs),cols

def weighted_median(a,w):
    order=np.argsort(a);return a[order][np.searchsorted(np.cumsum(w[order]),.5*np.sum(w))]

def spatial_fit(name,d,cols):
    if 'neighbor' in name:return None
    w=np.where(d.lake_id.isin(C),2,1)/d.groupby('lake_id').lake_id.transform('size');w=w/w.mean();y=d.bod_mgl if name=='hgb_raw' else d.log_bod_mgl
    if name=='ridge_log':m=make_pipeline(impute(),StandardScaler(),Ridge(alpha=20));m.fit(d[cols],y,ridge__sample_weight=w)
    elif name=='hgb_raw':m=make_pipeline(impute(),HistGradientBoostingRegressor(loss='absolute_error',max_iter=100,max_leaf_nodes=15,min_samples_leaf=20,l2_regularization=3,random_state=42));m.fit(d[cols],y,histgradientboostingregressor__sample_weight=w)
    else:m=make_pipeline(impute(),ExtraTreesRegressor(n_estimators=110,max_depth=10,min_samples_leaf=6,random_state=42,n_jobs=2));m.fit(d[cols],y,extratreesregressor__sample_weight=w)
    return m

def spatial_predict(name,m,train,test,cols,available=None):
    if name=='neighbor_seasonal_extended':return 10**v3.cold_predict('neighbor_seasonal',train,test)
    if name in ('neighbor_recent_median','neighbor_recent_blend','neighbor_anomaly'):
        # For a withheld lake, only measurements at OTHER available sites from
        # earlier months can update the location-only historical estimate.
        # Never use target-month chemistry or any held-out lake history.
        available=train if available is None else available;baseline=10**v3.cold_predict('neighbor_seasonal',train,test);out=[]
        for i,a in enumerate(test.itertuples()):
            origin=a.date-pd.offsets.MonthBegin(1);recent=available[available.date.between(origin-pd.DateOffset(months=1),origin)&available.lake_id.ne(a.lake_id)].sort_values('date').drop_duplicates('lake_id',keep='last')
            if len(recent)<3:out.append(baseline[i]);continue
            distance=np.hypot(recent.lat-a.lat,(recent.lon-a.lon)*np.cos(np.radians(a.lat)));g=recent.loc[distance.nsmallest(8).index];weights=1/(distance.loc[g.index].to_numpy()+.012)
            if name=='neighbor_anomaly':
                history=available[available.date.lt(origin)&available.lake_id.isin(g.lake_id)].groupby('lake_id').bod_mgl.median();relative=g.bod_mgl/g.lake_id.map(history);valid=relative.notna()&relative.gt(0)
                ratio=weighted_median(relative[valid].to_numpy(),weights[valid.to_numpy()]) if valid.sum()>=3 else 1.;p=baseline[i]*np.clip(ratio,.4,2.5)
            else:
                p=weighted_median(g.bod_mgl.to_numpy(),weights);p=.5*p+.5*baseline[i] if name=='neighbor_recent_blend' else p
            out.append(float(p))
        return np.asarray(out)
    if name=='weighted_median_neighbor':
        per=train.groupby('lake_id').agg(lat=('lat','median'),lon=('lon','median'),bod=('bod_mgl','median'));season=train.groupby(['lake_id','month']).bod_mgl.median();out=[]
        for a in test.itertuples():
            distance=np.hypot(per.lat-a.lat,(per.lon-a.lon)*np.cos(np.radians(a.lat)));idx=distance.nsmallest(8).index;value=np.array([.65*per.at[i,'bod']+.35*season.get((i,a.month),per.at[i,'bod']) for i in idx]);out.append(weighted_median(value,1/(distance.loc[idx].to_numpy()+.01)))
        return np.array(out)
    p=m.predict(test[cols]);return np.clip(p,.001,1000) if name=='hgb_raw' else 10**np.clip(p,-2,3)

def spatial_eval(data,known,features):
    d=data[data.source.eq('KSPCB_measured_pdf')].copy();d['month']=d.date.dt.month;d['target_sin']=np.sin(2*np.pi*d.month/12);d['target_cos']=np.cos(2*np.pi*d.month/12);d,extra=enrich(d,features);cols=v3.STATIC+extra
    old=pd.read_csv(HYBRID/'results/same_fold_spatial_predictions.csv',parse_dates=['date']);fold=old.groupby('lake_id').fold.first().to_dict()
    def evaluate(start,end,cutoff,names):
        hold=d[d.lake_id.isin(fold)&d.date.between(start,end)].copy();hold['fold']=hold.lake_id.map(fold);out=[]
        for f,z in hold.groupby('fold'):
            blocked={k for k,v in fold.items() if v==f};train=d[d.date.lt(cutoff)&~d.lake_id.isin(blocked)];orig=train[train.lake_id.isin(known)&train.date.ge('2024-01-01')];
            # Remove external points very near any held-out lake to isolate location generalization.
            blockedxy=d[d.lake_id.isin(blocked)][['lat','lon']].drop_duplicates();extra_sites=train[~train.lake_id.isin(known)][['lake_id','lat','lon']].drop_duplicates();bad=set()
            for a in extra_sites.itertuples(index=False):
                distance=np.hypot(blockedxy.lat-a.lat,(blockedxy.lon-a.lon)*np.cos(np.radians(a.lat)))*111.2
                if distance.min()<1.:bad.add(a.lake_id)
            train=train[~train.lake_id.isin(bad)];z=z.copy();z['old_neighbor']=10**v3.cold_predict('neighbor_seasonal',orig,z)
            # Earlier measurements from other sites can update lagged-neighbor
            # predictions at issue time; locations of the entire held-out fold
            # and nearby duplicate candidates are excluded from this source too.
            available=d[~d.lake_id.isin(blocked|bad)]
            for n in names:z[n]=spatial_predict(n,spatial_fit(n,train,cols),train,z,cols,available)
            out.append(z)
        return pd.concat(out,ignore_index=True)
    dev=evaluate('2025-01-01','2025-12-31','2025-01-01',SPATIAL);scores={n:dict(corridor=rm(dev[dev.lake_id.isin(C)].bod_mgl,dev.loc[dev.lake_id.isin(C),n]),all=rm(dev.bod_mgl,dev[n])) for n in SPATIAL};chosen=min(SPATIAL,key=lambda n:scores[n]['corridor']['mae_mgl']);print('Spatial development',chosen,scores,flush=True)
    test=evaluate('2026-01-01','2026-06-30','2026-01-01',[chosen]);test['is_corridor']=test.lake_id.isin(C);test[['lake_id','date','fold','bod_mgl','is_corridor','old_neighbor',chosen]].to_csv(OUT/'spatial_matched_holdout.csv',index=False)
    comp={s:{'previous':rm(z.bod_mgl,z.old_neighbor),'candidate':rm(z.bod_mgl,z[chosen])} for s,z in [('corridor',test[test.is_corridor]),('all',test)]};promote=comp['corridor']['candidate']['mae_mgl']<comp['corridor']['previous']['mae_mgl'] and comp['all']['candidate']['mae_mgl']<=comp['all']['previous']['mae_mgl']
    print('Spatial holdout',comp,'promote',promote,flush=True);final=spatial_fit(chosen,d,cols);joblib.dump(dict(model=final,model_name=chosen,features=cols,promoted=bool(promote)),OUT/'spatial_v4.joblib')
    # Only actual, directly mapped corridor lake locations; never infer an
    # entire watershed or claim an estimate is an observed concentration.
    s=json.loads((BASE/'user_snapshot.js').read_text(encoding='utf8').split('=',1)[1].strip().rstrip(';'));assets=[]
    for a in s['assets']:
        if a['asset_type']=='lake' and a['spatial_match']=='exact_within' and a['asset_id']!=v3.BYRA:assets.append(dict(asset_id=a['asset_id'],lake_id=a['asset_id'],lat=a['lat'],lon=a['lon'],watershed_id=a['watershed_id'],date=pd.Timestamp('2026-11-01'),month=11,target_sin=np.sin(2*np.pi*11/12),target_cos=np.cos(2*np.pi*11/12),observed_training_site=a['asset_id'] in known))
    q,_=enrich(pd.DataFrame(assets),features)
    q['pred_bod_mgl']=spatial_predict(chosen,final,d,q,cols,d) if promote else 10**v3.cold_predict('neighbor_seasonal',d[d.lake_id.isin(known)&d.date.ge('2024-01-01')],q);q['model']=chosen if promote else 'v3_neighbor_seasonal';q['status']='spatial_research_estimate_not_observed';q[['asset_id','watershed_id','date','lat','lon','observed_training_site','pred_bod_mgl','model','status']].to_csv(OUT/'corridor_spatial_estimates.csv',index=False)
    return dict(selected=chosen,promoted=bool(promote),development=scores,holdout=comp,holdout_lakes=int(test.lake_id.nunique()),mapped_estimates=len(q),unseen_estimates=int((~q.observed_training_site).sum()),as_of=str(ASOF.date()),target_month='2026-11',features=cols)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--spatial-only',action='store_true');args=ap.parse_args()
    data=pd.read_csv(OUT/'measured_training_v4.csv',parse_dates=['date']);known=set(pd.read_csv(V3/'data/v3_model_ready_observations.csv').lake_id);features=Features()
    if args.spatial_only:
        with threadpool_limits(limits=2): spatial=spatial_eval(data,known,features)
        report=json.loads((OUT/'summary.json').read_text(encoding='utf8'));report['spatial']=spatial;report['spatial_note']='The additional prior-month neighbor candidates were preselected on 2025 development data; 2026 comparison is retrospective after the first benchmark. Dynamic neighbor estimates may only use non-held-out measurements through the preceding month, and fall back to historical seasonal context when fewer than three nearby stations have recent data. November has no August–October observations.';(OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8');return
    with threadpool_limits(limits=2):
        hist,policy,n,cols=temporal(data,known,features);spatial=spatial_eval(data,known,features)
    report={'as_of':str(ASOF.date()),'data':json.loads((OUT/'data_audit.json').read_text(encoding='utf8')),'forecast_pairs':n,'temporal_features':cols,'temporal':hist,'policies':policy,'spatial':spatial,'source_note':'KSPCB archive newest verified July 2026; CPCB 2026 resource returned 0 rows. No new August–November 2026 measurements accepted. Spatial estimates are dated model-only, not current measured BOD.','limitations':'July 2026 temporal benchmark was previously viewed in earlier model selection; new comparison is retrospective. Spatial test holds out lakes and later months. No legal or irrigation safety claim. Lake BOD >=10 mg/L is project pollution criterion only.'};(OUT/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8');print('DONE',flush=True)

if __name__=='__main__':main()
