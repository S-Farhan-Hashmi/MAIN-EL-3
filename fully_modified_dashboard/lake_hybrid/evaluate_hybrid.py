"""Compare frozen V2, routed V3, and hybrid using identical evaluation rows.

Hybrid routing was chosen AFTER inspecting July scores, so July is retrospective
and cannot provide an independent evaluation of this routing policy.
"""
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold
from predict_hybrid import ROOT, V2, V3, CORRIDOR, old, new

OUT = ROOT/'results'


def july_rows():
    d = pd.read_csv(V3/'results/same_row_v2_v3_july_predictions.csv',parse_dates=['date','origin_date'])
    # On corridor use corridor-specific V3 classifiers, not the pooled logistic model.
    a = d[d.scope.eq('all_lakes') & ~d.is_corridor]
    c = d[d.scope.eq('corridor')]
    d = pd.concat([a,c],ignore_index=True)
    d['v2_ml_challenger_log'] = d.v2_ml_log
    d['v3_log'] = np.log10(d.selected_bod_mgl)
    d['v3_prob'] = np.where(d.is_corridor,d.c_hgb_prob,d.c_logistic_prob)
    d['v2_pollution_prob'] = d.v2_prob
    d['persistence_log'] = np.log10(d.r_persistence_mgl)
    d['persistence_prob'] = d.c_persistence_prob
    assert len(d)==98 and d.is_corridor.sum()==11
    return d


def development_rows():
    dev = pd.read_csv(V3/'results/rolling_validation_predictions.csv',parse_dates=['date','origin_date'])
    v2 = pd.read_csv(V2/'fresh_results/frozen_v2_rolling_predictions.csv',parse_dates=['date','origin_date'])
    v2 = v2[v2.source.eq('KSPCB_direct_monthly_report')]
    cols = ['lake_id','date','origin_date','actual_bod_mgl','v2_selected_log','v2_ml_challenger_log','v2_pollution_prob']
    d = dev.merge(v2[cols],on=cols[:4],validate='one_to_one')
    d['v3_log'] = d.r_hgb_delta
    d['v3_prob'] = np.where(d.is_corridor,d.c_hgb,d.c_logistic)
    d['persistence_log'] = d.r_persistence
    d['persistence_prob'] = d.c_persistence
    assert len(d)==645 and d.is_corridor.sum()==68
    return d


def score_temporal():
    summaries=[]; predictions=[]
    for period,d in [('dec2025_jun2026_development',development_rows()),('july2026_post_selection_retrospective',july_rows())]:
        assert not d.duplicated(['lake_id','date']).any()
        assert d.is_corridor.eq(d.lake_id.isin(CORRIDOR)).all()
        d['hybrid_reg_log'] = np.where(d.is_corridor,d.v2_ml_challenger_log,d.v3_log)
        d['hybrid_prob'] = d.v3_prob
        d['hybrid_flag'] = (d.hybrid_prob >= .45).astype(int)
        d['period'] = period
        predictions.append(d[['period','lake_id','date','origin_date','is_corridor','actual_bod_mgl','v2_selected_log','v2_ml_challenger_log','v3_log','hybrid_reg_log','v2_pollution_prob','hybrid_prob','hybrid_flag']])
        for scope,s in [('corridor',d[d.is_corridor]),('all_matched_lakes',d),('noncorridor',d[~d.is_corridor])]:
            for model,p in [('persistence',s.persistence_log),('v2_selected',s.v2_selected_log),('v2_ml_challenger',s.v2_ml_challenger_log),('v3_routed',s.v3_log),('hybrid',s.hybrid_reg_log)]:
                summaries.append(dict(period=period,scope=scope,model=model,task='BOD',**new.regression_metrics(s.actual_bod_mgl,p)))
            for model,p,t in [('persistence',s.persistence_prob,.5),('v2',s.v2_pollution_prob,.30),('v3_routed',s.v3_prob,.45),('hybrid',s.hybrid_prob,.45)]:
                summaries.append(dict(period=period,scope=scope,model=model,task='pollution',**new.classification_metrics(s.actual_bod_mgl,p,t)))
    pd.concat(predictions).to_csv(OUT/'same_row_temporal_predictions.csv',index=False)
    r=pd.DataFrame(summaries); r.to_csv(OUT/'same_row_temporal_metrics.csv',index=False)
    return r


def score_spatial():
    # Isolate method effects by giving both methods identical measured records
    # and exactly the same lake-disjoint folds. This is not prospective testing.
    data=pd.read_csv(V3/'results/cold_start_reference.csv',parse_dates=['date'])
    fold = np.zeros(len(data),dtype=int);p2 = np.zeros(len(data)); p3 = np.zeros(len(data)); base = np.zeros(len(data))
    for n,(a,b) in enumerate(GroupKFold(n_splits=5).split(data,groups=data.lake_id),1):
        train,test=data.iloc[a],data.iloc[b]
        assert set(train.lake_id).isdisjoint(test.lake_id)
        fold[b]=n
        p2[b]=old.cold_predict('spatial_neighbor',train,test)
        p3[b]=new.cold_predict('neighbor_seasonal',train,test)
        base[b]=train.log_bod_mgl.mean()
    d=data.assign(fold=fold,v2_neighbor_log=p2,v3_seasonal_neighbor_log=p3,global_mean_log=base)
    d['is_corridor']=d.lake_id.isin(CORRIDOR)
    d.to_csv(OUT/'same_fold_spatial_predictions.csv',index=False)
    r=[]
    for scope,s in [('all_matched_lakes',d),('corridor',d[d.is_corridor])]:
        for label,c in [('global_mean','global_mean_log'),('v2_neighbor_method','v2_neighbor_log'),('hybrid_v3_seasonal_neighbor','v3_seasonal_neighbor_log')]:
            r.append(dict(scope=scope,model=label,**new.regression_metrics(s.bod_mgl,s[c])))
    r=pd.DataFrame(r);r.to_csv(OUT/'same_fold_spatial_metrics.csv',index=False)
    return r


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    t=score_temporal();s=score_spatial()
    print(t[t.scope.ne('noncorridor')][['period','scope','task','model','n','mae_mgl','f1']].to_string(index=False))
    print(s.to_string(index=False))
