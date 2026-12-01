"""Lake Water Quality V3: measured targets, chronological selection and corridor focus."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.metrics import (mean_absolute_error, mean_squared_error, r2_score, f1_score,
                             precision_score, recall_score, accuracy_score, average_precision_score, brier_score_loss)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT=Path(__file__).resolve().parent
V2=ROOT.parent/'lake_v2'
CORRIDOR={'kengeritank','nayandanahallitank','herohallitank','anchepalyalake','kachohallilake','machohallilake',
          'chinnakurchikere','hosakerehallilake','gubbalallake','sompuralake','ullalulake'}
BYRA='byramangalatank_cpcb'
THRESH=10.
HOLDOUT=pd.Timestamp('2026-07-01')
FOLDS=[('2025-01-01','2025-07-01'),('2025-07-01','2025-12-01'),('2025-12-01','2026-04-01'),('2026-04-01','2026-07-01')]
CHEM=['do_mgl','ph','log_cod_mgl','log_conductivity','log_nitrate_n','temperature_c']
FEATURES=['lag_log_bod','lag2_log_bod','lag3_log_bod','recent3_med','recent6_med','recent12_med','history_med',
          'history_mean','history_std','history_n','recent_n','history_share','recent3_share','recent6_share',
          'season_med','season_n','lag_change','target_sin','target_cos','lat','lon','corridor_flag','origin_cpcb']+['lag_'+x for x in CHEM]
REG=['persistence','history_mean','recent_median','seasonal_shrink','blend_50','blend_75',
     'ridge_delta','ridge_delta_corridor','hgb_delta','hgb_delta_corridor','hgb_direct_corridor']
CLS=['persistence','history_share','recent_share','blend_50','blend_75','logistic','logistic_corridor','hgb','hgb_corridor','always_polluted']
STATIC=['lat','lon','target_sin','target_cos']


def historical_cpcb():
    """Enrich previously accepted 1km/exact name matches using exact official sampling keys."""
    keys=['Station','Agency','Latitude','Longitude','Data Acquisition Time']
    bio=V2/'external';chem=V2/'byramangala'
    accepted=pd.read_csv(V2/'results/accepted_external_records.csv')
    accepted['dt']=pd.to_datetime(accepted.sample_date)
    accepted=accepted.rename(columns={'station':'Station','file':'bio_file','BOD_mg_L':'BOD'})
    mergekeys=['Station','bio_file','dt','BOD']
    accepted=accepted.drop_duplicates(mergekeys,keep=False)
    raw=[]
    for f in [bio/'cpcb_ka_historical.csv',bio/'cpcb_ka_2021_2025.csv']:
        d=pd.read_csv(f);d['bio_file']=f.name
        d['dt']=pd.to_datetime(d['Data Acquisition Time'],dayfirst=True,errors='coerce')
        d['BOD']=pd.to_numeric(d['Biochemical Oxygen Demand (mg/L)'],errors='coerce')
        raw.append(d[keys+['bio_file','dt','BOD','Chemical Oxygen Demand (mg/L)']])
    b=pd.concat(raw,ignore_index=True).drop_duplicates(mergekeys,keep=False)
    b=b.merge(accepted[mergekeys+['lake_id','lat','lon','date']],on=mergekeys,how='inner',validate='one_to_one')
    mappings=[(['chemical_historical.csv','chemical_2021.csv'],{'Dissolved oxygen (mg/L)':'do_mgl','Potential of Hydrogen (pH)':'ph','Nitrate N (mgN/L)':'nitrate_n'}),
              (['physical_historical.csv','physical_2021.csv'],{'Electric Conductivity (μS/cm)':'conductivity','Temperature (ºC)':'temperature_c'})]
    for names,fields in mappings:
        part=pd.concat([pd.read_csv(chem/n)[keys+list(fields)] for n in names],ignore_index=True).drop_duplicates(keys,keep=False)
        part=part.rename(columns=fields)
        b=b.merge(part,on=keys,how='left',validate='one_to_one')
    b=b.rename(columns={'BOD':'bod_mgl','Chemical Oxygen Demand (mg/L)':'cod_mgl'})
    cols=['bod_mgl','cod_mgl','do_mgl','ph','nitrate_n','conductivity','temperature_c','lat','lon']
    for c in cols:b[c]=pd.to_numeric(b[c],errors='coerce')
    b['date']=pd.to_datetime(b.date)
    d=b.groupby(['lake_id','date'],as_index=False).agg(**{c:(c,'median') for c in cols},sample_count=('bod_mgl','size'))
    d['source']='CPCB_measured_historical'
    d['source_pdf']='';d['match_method']='V2_exact_name_coordinate_and_exact_timestamp_chemistry'
    return d


def build_data():
    measured=pd.read_csv(ROOT/'data/measured_kspcb_matched.csv',parse_dates=['date'])
    cpcb=historical_cpcb()
    byra=pd.read_csv(V2/'byramangala/cpcb_byramangala_model_ready.csv',parse_dates=['date']).rename(columns={'conductivity_us_cm':'conductivity'})
    byra['source']='CPCB_measured_byramangala_station';byra['match_method']='official_named_station';byra['sample_count']=1
    measured['sample_count']=1
    columns=['lake_id','date','lat','lon','bod_mgl','cod_mgl','do_mgl','ph','nitrate_n','conductivity','temperature_c','source','match_method','sample_count','source_pdf']
    def conform(d):return d.reindex(columns=columns)
    d=pd.concat([conform(measured),conform(cpcb),conform(byra)],ignore_index=True)
    d=d[d.bod_mgl.gt(0)].copy()
    for c in ['lat','lon','bod_mgl','cod_mgl','do_mgl','ph','nitrate_n','conductivity','temperature_c']:
        d[c]=pd.to_numeric(d[c],errors='coerce')
    # Physically impossible ancillary numbers are unknown, never targets imputed.
    for c,bound in [('do_mgl',(0,25)),('ph',(0,14)),('temperature_c',(0,50))]:d.loc[~d[c].between(*bound),c]=np.nan
    for c in ['cod_mgl','nitrate_n','conductivity']:d.loc[d[c].lt(0),c]=np.nan
    d['log_bod_mgl']=np.log10(d.bod_mgl)
    for raw,log in [('cod_mgl','log_cod_mgl'),('nitrate_n','log_nitrate_n'),('conductivity','log_conductivity')]:d[log]=np.log10(d[raw].where(d[raw]>0))
    d['is_corridor']=d.lake_id.isin(CORRIDOR)
    d['corridor_flag']=d.lake_id.isin(CORRIDOR|{BYRA}).astype(int)
    assert not d.duplicated(['lake_id','date']).any()
    assert d.bod_mgl.notna().all() and d.bod_mgl.gt(0).all()
    assert d[['lat','lon']].notna().all().all()
    d=d.sort_values(['lake_id','date']);d.to_csv(ROOT/'data/v3_model_ready_observations.csv',index=False)
    return d


def history_features(g,target):
    """Every feature is based on history through origin, not the target row."""
    origin=target-pd.offsets.MonthBegin(1)
    g=g.sort_values('date');assert len(g) and g.date.max()<=origin
    last=g.iloc[-1];arr=g.log_bod_mgl.to_numpy()
    rec=[]
    for months in (3,6,12):
        x=g[g.date>=origin-pd.DateOffset(months=months-1)].log_bod_mgl.to_numpy()
        rec.append(x if len(x) else arr[-1:])
    season=g[g.date.dt.month.eq(target.month)].log_bod_mgl.to_numpy()
    idx=g.set_index('date').log_bod_mgl
    lags=[idx.get(origin-pd.DateOffset(months=i),np.nan) for i in range(3)]
    f={'lag_log_bod':lags[0],'lag2_log_bod':lags[1],'lag3_log_bod':lags[2],
       'recent3_med':np.median(rec[0]),'recent6_med':np.median(rec[1]),'recent12_med':np.median(rec[2]),
       'history_med':np.median(arr),'history_mean':np.mean(arr),'history_std':np.std(arr),'history_n':len(arr),
       'recent_n':len(rec[1]),'history_share':np.mean(arr>=1),'recent3_share':np.mean(rec[0]>=1),
       'recent6_share':np.mean(rec[1]>=1),'season_med':np.median(season) if len(season) else np.median(arr),
       'season_n':len(season),'lag_change':lags[0]-lags[1],'target_sin':np.sin(2*np.pi*target.month/12),
       'target_cos':np.cos(2*np.pi*target.month/12),'lat':last.lat,'lon':last.lon,
       'corridor_flag':int(last.lake_id in CORRIDOR|{BYRA}),'origin_cpcb':int(str(last.source).startswith('CPCB'))}
    f.update({'lag_'+x:last.get(x,np.nan) if last.date==origin else np.nan for x in CHEM})
    return f


def make_pairs(data):
    out=[]
    for lake,g in data.sort_values('date').groupby('lake_id'):
        g=g.reset_index(drop=True)
        for i in range(1,len(g)):
            r=g.iloc[i];prev=g.iloc[i-1]
            if prev.date!=r.date-pd.offsets.MonthBegin(1):continue
            out.append(dict(history_features(g.iloc[:i],r.date),lake_id=lake,date=r.date,origin_date=prev.date,
                            actual_bod_mgl=r.bod_mgl,target_log=r.log_bod_mgl,source=r.source,is_corridor=lake in CORRIDOR))
    return pd.DataFrame(out).sort_values(['date','lake_id']).reset_index(drop=True)


def weights(d,name):
    w=np.where(d.source.str.startswith('CPCB'),.7,1.)
    return w*np.where(d.corridor_flag.eq(1),4.,1.) if name.endswith('_corridor') else w


def reg_fit(name,d):
    if name in REG[:6]:return None
    impute=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
    target=d.target_log-d.lag_log_bod if 'delta' in name else d.target_log
    if name.startswith('ridge'):
        model=make_pipeline(impute,StandardScaler(),Ridge(alpha=24.))
        model.fit(d[FEATURES],target,ridge__sample_weight=weights(d,name))
    else:
        model=make_pipeline(impute,HistGradientBoostingRegressor(loss='absolute_error',max_iter=110,max_leaf_nodes=7,
                            min_samples_leaf=20,learning_rate=.05,l2_regularization=3,early_stopping=False,random_state=42))
        model.fit(d[FEATURES],target,histgradientboostingregressor__sample_weight=weights(d,name))
    return model


def reg_predict(name,model,d):
    if name=='persistence':return d.lag_log_bod.to_numpy()
    if name=='history_mean':return d.history_mean.to_numpy()
    if name=='recent_median':return d.recent6_med.to_numpy()
    if name=='seasonal_shrink':return ((d.season_n*d.season_med+3*d.recent6_med)/(d.season_n+3)).to_numpy()
    if name.startswith('blend_'):
        a=float(name.split('_')[1])/100
        return np.log10(a*10**d.lag_log_bod.to_numpy()+(1-a)*10**d.recent6_med.to_numpy())
    p=model.predict(d[FEATURES]);p=p+d.lag_log_bod.to_numpy() if 'delta' in name else p
    return np.clip(p,-2,3.5)


def cls_fit(name,d):
    if name in CLS[:5] or name=='always_polluted':return None
    impute=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
    y=d.actual_bod_mgl.ge(THRESH)
    if name.startswith('logistic'):
        model=make_pipeline(impute,StandardScaler(),LogisticRegression(C=.25,max_iter=1000,class_weight='balanced'))
        model.fit(d[FEATURES],y,logisticregression__sample_weight=weights(d,name))
    else:
        model=make_pipeline(impute,HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=7,min_samples_leaf=20,
                            learning_rate=.05,l2_regularization=3,early_stopping=False,class_weight='balanced',random_state=42))
        model.fit(d[FEATURES],y,histgradientboostingclassifier__sample_weight=weights(d,name))
    return model


def cls_predict(name,model,d):
    p=(d.lag_log_bod>=1).astype(float).to_numpy()
    if name=='persistence':return p
    if name=='history_share':return d.history_share.to_numpy()
    if name=='recent_share':return d.recent6_share.to_numpy()
    if name=='always_polluted':return np.ones(len(d))
    if name.startswith('blend_'):
        a=float(name.split('_')[1])/100;return a*p+(1-a)*d.recent6_share.to_numpy()
    return model.predict_proba(d[FEATURES])[:,1]


def regression_metrics(y,p):
    y=np.asarray(y);p=np.asarray(p);raw=10**p
    return {'n':len(y),'mae_mgl':mean_absolute_error(y,raw),'rmse_log10':mean_squared_error(np.log10(y),p)**.5,
            'mae_log10':mean_absolute_error(np.log10(y),p),'r2_log10':r2_score(np.log10(y),p) if len(y)>1 else None}


def classification_metrics(y,p,t):
    y=np.asarray(y)>=THRESH;p=np.asarray(p);v=p>=t
    return {'n':len(y),'threshold':float(t),'f1':f1_score(y,v,zero_division=0),'accuracy':accuracy_score(y,v),
            'precision':precision_score(y,v,zero_division=0),'recall':recall_score(y,v,zero_division=0),
            'average_precision':average_precision_score(y,p),'brier':brier_score_loss(y,p)}


def select_models(pairs,out):
    """Every validation prediction is fitted only on target dates before its block."""
    validation=[];fold_details=[]
    for start,end in FOLDS:
        tr=pairs[pairs.date<pd.Timestamp(start)]
        va=pairs[pairs.date.ge(pd.Timestamp(start))&pairs.date.lt(pd.Timestamp(end))&pairs.source.eq('KSPCB_measured_pdf')]
        assert tr.date.max()<va.date.min() and va.date.max()<HOLDOUT
        print('Validation block',start,end,'train',len(tr),'val',len(va),'corridor',int(va.is_corridor.sum()),flush=True)
        row=va[['lake_id','date','origin_date','actual_bod_mgl','is_corridor']].copy();row['validation_block']=start
        for n in REG:row['r_'+n]=reg_predict(n,reg_fit(n,tr),va)
        for n in CLS:row['c_'+n]=cls_predict(n,cls_fit(n,tr),va)
        validation.append(row)
        fold_details.append({'block_start':start,'block_end_exclusive':end,'train_rows':len(tr),'validation_rows':len(va),'corridor_validation_rows':int(va.is_corridor.sum())})
    v=pd.concat(validation,ignore_index=True)
    v.to_csv(out/'rolling_validation_predictions.csv',index=False)
    pd.DataFrame(fold_details).to_csv(out/'validation_folds.csv',index=False)
    scores=[];selected={}
    for scope,q in [('corridor',v[v.is_corridor]),('all_lakes',v)]:
        rs=[dict(scope=scope,task='regression',model=n,**regression_metrics(q.actual_bod_mgl,q['r_'+n])) for n in REG]
        cs=[]
        for n in CLS:
            thresholds=[.5] if n in ('persistence','always_polluted') else np.arange(.2,.81,.05)
            # A tie is resolved with higher precision, then closest to .5.
            cand=[classification_metrics(q.actual_bod_mgl,q['c_'+n],t) for t in thresholds]
            best=max(cand,key=lambda s:(s['f1'],s['precision'],-abs(s['threshold']-.5)))
            cs.append(dict(scope=scope,task='classification',model=n,**best))
        rr=min(rs,key=lambda s:(s['mae_mgl'],s['mae_log10']))
        cc=max(cs,key=lambda s:(s['f1'],s['average_precision'],s['precision']))
        ml=min([x for x in rs if x['model'].startswith(('ridge','hgb'))],key=lambda s:s['mae_mgl'])
        selected[scope]={'reg_name':rr['model'],'cls_name':cc['model'],'cls_threshold':cc['threshold'],'ml_challenger':ml['model']}
        scores.extend(rs+cs)
    pd.DataFrame(scores).to_csv(out/'validation_model_selection.csv',index=False)
    return selected,v


def score_holdout(pairs,selected,out):
    tr=pairs[pairs.date<HOLDOUT]
    te=pairs[pairs.date.eq(HOLDOUT)&pairs.source.eq('KSPCB_measured_pdf')].copy()
    print('Locked July evaluation rows',len(te),'corridor',int(te.is_corridor.sum()),flush=True)
    assert tr.date.max()<te.date.min()
    records=[];predictions=[]
    for scope,sub in [('corridor',te[te.is_corridor]),('all_lakes',te)]:
        policy=selected[scope]
        names=list(dict.fromkeys(['persistence','history_mean',policy['reg_name'],policy['ml_challenger']]))
        clsnames=list(dict.fromkeys(['persistence','history_share',policy['cls_name']]))
        p=sub[['lake_id','date','origin_date','actual_bod_mgl','is_corridor']].copy();p['scope']=scope
        for n in names:
            est=reg_predict(n,reg_fit(n,tr),sub)
            p['r_'+n+'_mgl']=10**est
            records.append(dict(scope=scope,task='regression',model=n,selected=n==policy['reg_name'],**regression_metrics(sub.actual_bod_mgl,est)))
        for n in clsnames:
            prob=cls_predict(n,cls_fit(n,tr),sub)
            t=policy['cls_threshold'] if n==policy['cls_name'] else .5
            p['c_'+n+'_prob']=prob;p['c_'+n+'_flag']=(prob>=t).astype(int)
            records.append(dict(scope=scope,task='classification',model=n,selected=n==policy['cls_name'],**classification_metrics(sub.actual_bod_mgl,prob,t)))
        p['selected_bod_mgl']=p['r_'+policy['reg_name']+'_mgl'];p['selected_pollution_flag']=p['c_'+policy['cls_name']+'_flag']
        predictions.append(p)
    pd.DataFrame(records).to_csv(out/'july_2026_holdout_metrics.csv',index=False)
    pd.concat(predictions,ignore_index=True).to_csv(out/'july_2026_holdout_predictions.csv',index=False)
    return pd.DataFrame(records)


def cold_predict(name,train,test):
    if name=='global_mean':return np.full(len(test),train.log_bod_mgl.mean())
    if name in ('neighbor','neighbor_seasonal'):
        per=train.groupby('lake_id').agg(lat=('lat','median'),lon=('lon','median'),y=('log_bod_mgl','median'))
        seasons=train.groupby(['lake_id','month']).log_bod_mgl.median()
        out=[]
        for r in test.itertuples():
            dist=np.hypot(per.lat-r.lat,(per.lon-r.lon)*np.cos(np.radians(r.lat)))
            idx=dist.nsmallest(8).index;w=1/(dist.loc[idx].to_numpy()+.015)
            y=per.loc[idx,'y'].to_numpy()
            if name=='neighbor_seasonal':
                y=np.array([.65*base+.35*seasons.get((lid,r.month),base) for lid,base in zip(idx,y)])
            out.append(np.average(y,weights=w))
        return np.asarray(out)
    m=(make_pipeline(StandardScaler(),Ridge(alpha=20.)) if name=='ridge' else
       HistGradientBoostingRegressor(loss='absolute_error',max_iter=100,max_leaf_nodes=7,min_samples_leaf=30,l2_regularization=3,random_state=42))
    m.fit(train[STATIC],train.log_bod_mgl)
    return m.predict(test[STATIC])


def spatial_eval(data,out):
    d=data[data.source.eq('KSPCB_measured_pdf')&data.date.lt(HOLDOUT)].copy().reset_index(drop=True)
    d['month']=d.date.dt.month;d['target_sin']=np.sin(2*np.pi*d.month/12);d['target_cos']=np.cos(2*np.pi*d.month/12)
    names=['global_mean','neighbor','neighbor_seasonal','ridge','hgb']
    scores=[]
    for n in names:
        p=np.zeros(len(d))
        for a,b in GroupKFold(n_splits=5).split(d,groups=d.lake_id):
            assert set(d.iloc[a].lake_id).isdisjoint(d.iloc[b].lake_id)
            p[b]=cold_predict(n,d.iloc[a],d.iloc[b])
        scores.append(dict(model=n,scope='all_lakes',**regression_metrics(d.bod_mgl,p)))
        mask=d.is_corridor.to_numpy();scores.append(dict(model=n,scope='corridor',**regression_metrics(d.bod_mgl.to_numpy()[mask],p[mask])))
    pd.DataFrame(scores).to_csv(out/'unseen_lake_group_metrics.csv',index=False)
    d[['lake_id','date','lat','lon','bod_mgl','log_bod_mgl','month','target_sin','target_cos']].to_csv(out/'cold_start_reference.csv',index=False)
    return pd.DataFrame(scores)


def historical_byra(data,out):
    b=data[data.lake_id.eq(BYRA)].sort_values('date')
    pairs=make_pairs(b);te=pairs[pairs.date.dt.year.eq(2021)]
    rows=[]
    for n in REG[:6]:rows.append(dict(station=BYRA,model=n,**regression_metrics(te.actual_bod_mgl,reg_predict(n,None,te))))
    pd.DataFrame(rows).to_csv(out/'byramangala_2021_historical_baselines.csv',index=False)


def fit_bundle(pairs,selected,train_until):
    tr=pairs[pairs.date<=train_until]
    scopes={}
    for scope,p in selected.items():
        scopes[scope]=dict(p,reg_model=reg_fit(p['reg_name'],tr),cls_model=cls_fit(p['cls_name'],tr),
                           challenger_model=reg_fit(p['ml_challenger'],tr))
    return {'version':'lake_v3_measured','threshold_bod_mgl':THRESH,'features':FEATURES,
            'training_last_target':str(tr.date.max().date()),'scopes':scopes}


def latest_predictions(data,bundle,as_of):
    rows=[]
    for lake,g in data.sort_values('date').groupby('lake_id'):
        last=g.iloc[-1];target=last.date+pd.offsets.MonthBegin(1)
        f=pd.DataFrame([history_features(g,target)]);scope='corridor' if lake in CORRIDOR|{BYRA} else 'all_lakes'
        p=bundle['scopes'][scope]
        # Byramangala's last observation is 2021; reference only, never speak of it as a contemporary forecast.
        bod=float(10**reg_predict(p['reg_name'],p['reg_model'],f)[0]);prob=float(cls_predict(p['cls_name'],p['cls_model'],f)[0])
        status=('stale_origin_model_trained_after_target' if target<=pd.Timestamp(bundle['training_last_target']) else
                ('historical_or_expired' if target<=as_of else 'future_target_verify_input_freshness'))
        valid_target = status!='stale_origin_model_trained_after_target'
        rows.append({'lake_id':lake,'latest_month':last.date.strftime('%Y-%m'),'forecast_month':target.strftime('%Y-%m'),
                     'pred_bod_mgl':round(bod,3) if valid_target else None,
                     'prob_polluted':round(prob,4) if valid_target else None,'pred_polluted':int(prob>=p['cls_threshold']) if valid_target else None,
                     'forecast_status':status,
                     'model_version':'lake_v3_measured','as_of':str(as_of.date()),'scope':scope,
                     'regression_model':p['reg_name'],'classification_model':p['cls_name']})
    return pd.DataFrame(rows)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--rebuild-data',action='store_true');ap.add_argument('--as-of',default=pd.Timestamp.today().strftime('%Y-%m-%d'))
    args=ap.parse_args();out=ROOT/'results';out.mkdir(exist_ok=True)
    path=ROOT/'data/v3_model_ready_observations.csv'
    d=build_data() if args.rebuild_data or not path.exists() else pd.read_csv(path,parse_dates=['date'])
    assert d.date.max()==HOLDOUT and not d.duplicated(['lake_id','date']).any()
    print('Measured source counts',d.groupby('source').size().to_dict(),flush=True)
    pairs=make_pairs(d);pairs.to_csv(out/'forecast_pairs.csv',index=False)
    selected,v=select_models(pairs,out);print('Selected on rolling validation',json.dumps(selected),flush=True)
    hold=score_holdout(pairs,selected,out);print(hold.to_string(index=False),flush=True)
    print('Unseen lakes',spatial_eval(d,out).to_string(index=False),flush=True)
    historical_byra(d,out)
    # Lock model-selection and July evaluation before including July for deployment research.
    bundle=fit_bundle(pairs,selected,HOLDOUT);joblib.dump(bundle,out/'lake_v3_model.joblib')
    latest=latest_predictions(d,bundle,pd.Timestamp(args.as_of));latest.to_csv(out/'next_month_forecast_v3.csv',index=False)
    audit={'observations':len(d),'by_source':d.groupby('source').size().to_dict(),'station_count':d.lake_id.nunique(),
           'corridor_observations':int(d.is_corridor.sum()),'byramangala_observations':int(d.lake_id.eq(BYRA).sum()),
           'measured_kspcb_months':int(d[d.source.eq('KSPCB_measured_pdf')].date.nunique()),'forecast_pairs':len(pairs),
           'selected':selected,'validation_rows':len(v),'validation_corridor_rows':int(v.is_corridor.sum()),
           'july_holdout_rows':int((pairs.date.eq(HOLDOUT)&pairs.source.eq('KSPCB_measured_pdf')).sum()),
           'july_holdout_corridor_rows':int((pairs.date.eq(HOLDOUT)&pairs.is_corridor).sum()),
           'forecast_status_counts':latest.forecast_status.value_counts().to_dict(),
           'limitations':['July 2026 is a locked chronological retrospective evaluation, not a previously unseen prospective deployment period.',
                          'No observed target-month rainfall or imputed target BOD is used; optional chemistry may be missing.',
                          'Actual data stop in July 2026 for KSPCB and 2021 for Byramangala; no operational live forecasts.',
                          'The 11 corridor station list is a project convention, not a validated watershed boundary.',
                          'Historical CPCB and KSPCB protocol differences may contribute to domain shift; chart estimates and undated academic samples are excluded.',
                          'Spatial cross-validation is not a claim of validated pollution mapping or time-forward skill.']}
    (out/'audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8');print(json.dumps(audit,indent=2))


if __name__=='__main__':main()
