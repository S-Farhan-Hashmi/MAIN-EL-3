"""Evaluate the frozen V2 models on newly located reports, without retraining."""
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from lake_v2_pipeline import (ROOT, read_clean, make_pairs, reg_predict, cls_predict,
                              reg_metrics, cls_metrics, THRESHOLD)

CORRIDOR = {'kengeritank','nayandanahallitank','herohallitank','anchepalyalake',
            'kachohallilake','machohallilake','chinnakurchikere','hosakerehallilake',
            'gubbalallake','sompuralake','ullalulake'}


def main():
    out=ROOT/'fresh_results'
    train=read_clean(ROOT/'inputs/lake_clean_train.csv')
    july=read_clean(ROOT/'inputs/lake_clean_test.csv');july['source']='legacy_july_cleaned'
    new=pd.read_csv(out/'monthly_matched_observations.csv',parse_dates=['date'])
    hist=pd.read_csv(ROOT/'results/matched_historical_lake_months.csv',parse_dates=['date'])
    bundle=joblib.load(ROOT/'results/lake_v2_model.joblib')
    assert new.date.min()>pd.Timestamp(bundle['training_last_target'])
    assert new.date.max()<july.date.min()
    base=pd.concat([train,new,july],ignore_index=True)
    assert not base.duplicated(['lake_id','date']).any()
    versions={'original_only':base,'with_historical':pd.concat([hist,base],ignore_index=True)}
    pairs={k:make_pairs(v) for k,v in versions.items()}
    pairs={k:v[v.source.isin(['KSPCB_direct_monthly_report','legacy_july_cleaned'])].copy() for k,v in pairs.items()}
    reg=pairs[bundle['regression_variant']].copy()
    ml=pairs[bundle['ml_challenger_variant']].copy()
    clf=pairs[bundle['classification_variant']].copy()
    ids=['lake_id','date','origin_date','actual_bod_mgl','source']
    pd.testing.assert_frame_equal(reg[ids].reset_index(drop=True),ml[ids].reset_index(drop=True))
    pd.testing.assert_frame_equal(reg[ids].reset_index(drop=True),clf[ids].reset_index(drop=True))
    pred=reg[ids].copy()
    pred['is_corridor']=pred.lake_id.isin(CORRIDOR)
    pred['persistence_log']=reg.lag_bod.to_numpy()
    pred['fixed_lake_mean_log']=reg.lake_id.map(train.groupby('lake_id').log_bod_mgl.mean()).fillna(train.log_bod_mgl.mean()).to_numpy()
    pred['v2_selected_log']=reg_predict(bundle['regression_name'],bundle['regression'],reg)
    pred['v2_ml_challenger_log']=reg_predict(bundle['ml_challenger_name'],bundle['ml_challenger'],ml)
    pred['persistence_prob']=(reg.lag_bod>=np.log10(THRESHOLD)).astype(float).to_numpy()
    pred['fixed_lake_share_prob']=reg.lake_id.map(train.assign(polluted=train.bod_mgl>=THRESHOLD).groupby('lake_id').polluted.mean()).fillna((train.bod_mgl>=THRESHOLD).mean()).to_numpy()
    pred['v2_pollution_prob']=cls_predict(bundle['classification_name'],bundle['classification'],clf)
    pred['v2_pollution_flag']=(pred.v2_pollution_prob>=bundle['threshold']).astype(int)
    pred.to_csv(out/'frozen_v2_rolling_predictions.csv',index=False)
    rows=[]
    for period, subset in [('new_reports_Dec2025_Jun2026',pred.source=='KSPCB_direct_monthly_report'),
                           ('July2026_legacy_labels_with_June_origin',pred.source=='legacy_july_cleaned')]:
        for scope,mask in [('all_matched_lakes',subset),('corridor_only',subset&pred.is_corridor)]:
            d=pred[mask]
            if not len(d):continue
            for name in ['persistence','fixed_lake_mean','v2_selected','v2_ml_challenger']:
                rows.append(dict(period=period,scope=scope,task='regression',model=name,
                                 **reg_metrics(d.actual_bod_mgl,d[name+'_log'])))
            for name,threshold in [('persistence',.5),('fixed_lake_share',.5),('v2_pollution',bundle['threshold'])]:
                rows.append(dict(period=period,scope=scope,task='classification',model=name,
                                 **cls_metrics(d.actual_bod_mgl,d[name+'_prob'],threshold)))
    results=pd.DataFrame(rows)
    results.to_csv(out/'frozen_v2_fresh_metrics.csv',index=False)
    print(results.to_string(index=False))


if __name__=='__main__':main()
