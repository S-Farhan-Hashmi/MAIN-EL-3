"""Same-row retrospective July comparison with the frozen V2 bundle."""
from pathlib import Path
import sys
import joblib
import pandas as pd
import numpy as np
from train_v3 import ROOT,V2,HOLDOUT,regression_metrics,classification_metrics
sys.path.insert(0,str(V2))
import lake_v2_pipeline as old


def main():
    base=old.read_clean(V2/'inputs/lake_clean_train.csv')
    ext=pd.read_csv(V2/'results/matched_historical_lake_months.csv',parse_dates=['date'])
    fresh=pd.read_csv(ROOT/'data/measured_kspcb_matched.csv',parse_dates=['date'])
    fresh=fresh[fresh.date.ge('2025-12-01')&fresh.date.lt(HOLDOUT)]
    history={'original_only':pd.concat([base,fresh],ignore_index=True),'with_historical':pd.concat([ext,base,fresh],ignore_index=True)}
    b=joblib.load(V2/'results/lake_v2_model.joblib')
    v3=pd.read_csv(ROOT/'results/july_2026_holdout_predictions.csv',parse_dates=['date','origin_date'])
    rows=[]
    for r in v3[v3.scope.eq('all_lakes')].itertuples():
        features={}
        for variant,d in history.items():
            g=d[d.lake_id.eq(r.lake_id)].sort_values('date')
            if g.empty or g.date.max()!=r.origin_date:break
            features[variant]=pd.DataFrame([old.features(g,HOLDOUT)])
        else:
            rn=b['regression_name'];cn=b['classification_name'];ml=b['ml_challenger_name']
            rows.append({'lake_id':r.lake_id,'actual_bod_mgl':r.actual_bod_mgl,
                         'v2_selected_log':float(old.reg_predict(rn,b['regression'],features[b['regression_variant']])[0]),
                         'v2_ml_log':float(old.reg_predict(ml,b['ml_challenger'],features[b['ml_challenger_variant']])[0]),
                         'v2_prob':float(old.cls_predict(cn,b['classification'],features[b['classification_variant']])[0])})
    p=pd.DataFrame(rows);scores=[];combined=[]
    for scope,g in v3.groupby('scope'):
        d=g.merge(p,on=['lake_id','actual_bod_mgl'],validate='one_to_one')
        for name,pred in [('persistence',np.log10(d.r_persistence_mgl)),('v2_selected',d.v2_selected_log),
                          ('v2_ml_challenger',d.v2_ml_log),('v3_selected',np.log10(d.selected_bod_mgl))]:
            scores.append(dict(scope=scope,model=name,task='regression',**regression_metrics(d.actual_bod_mgl,pred)))
        v3bundle=joblib.load(ROOT/'results/lake_v3_model.joblib')['scopes'][scope]
        cname=v3bundle['cls_name'];t=v3bundle['cls_threshold']
        for name,pred,thr in [('persistence',d.c_persistence_prob,.5),('v2_selected',d.v2_prob,b['threshold']),
                              ('v3_selected',d['c_'+cname+'_prob'],t)]:
            scores.append(dict(scope=scope,model=name,task='classification',**classification_metrics(d.actual_bod_mgl,pred,thr)))
        combined.append(d)
    pd.DataFrame(scores).to_csv(ROOT/'results/same_row_v2_v3_july_comparison.csv',index=False)
    pd.concat(combined).to_csv(ROOT/'results/same_row_v2_v3_july_predictions.csv',index=False)
    print(pd.DataFrame(scores).to_string(index=False))
    # This period participated in V3 model selection, so the comparison is
    # explicitly a rolling development experiment, not an independent holdout.
    oldrows=pd.read_csv(V2/'fresh_results/frozen_v2_rolling_predictions.csv',parse_dates=['date'])
    oldrows=oldrows[oldrows.source.eq('KSPCB_direct_monthly_report')]
    dev=pd.read_csv(ROOT/'results/rolling_validation_predictions.csv',parse_dates=['date'])
    dev=dev[dev.date.ge('2025-12-01')]
    dev=dev.merge(oldrows[['lake_id','date','actual_bod_mgl','v2_selected_log','v2_ml_challenger_log','v2_pollution_prob']],
                  on=['lake_id','date','actual_bod_mgl'],how='inner',validate='one_to_one')
    scores=[];v3b=joblib.load(ROOT/'results/lake_v3_model.joblib')
    for scope,d in [('corridor',dev[dev.is_corridor]),('all_lakes',dev)]:
        pol=v3b['scopes'][scope]
        for n,pr in [('persistence',d.r_persistence),('v2_selected',d.v2_selected_log),('v2_ml_challenger',d.v2_ml_challenger_log),('v3_selected',d['r_'+pol['reg_name']])]:
            scores.append(dict(scope=scope,task='regression',model=n,**regression_metrics(d.actual_bod_mgl,pr)))
        for n,pr,t in [('persistence',d.c_persistence,.5),('v2_selected',d.v2_pollution_prob,b['threshold']),('v3_selected',d['c_'+pol['cls_name']],pol['cls_threshold'])]:
            scores.append(dict(scope=scope,task='classification',model=n,**classification_metrics(d.actual_bod_mgl,pr,t)))
    pd.DataFrame(scores).to_csv(ROOT/'results/same_row_v2_v3_dec_jun_development.csv',index=False)


if __name__=='__main__':main()
