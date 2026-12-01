"""Compare the new causal ridge against the old retrospective ridge reference."""
from pathlib import Path
import argparse
import zipfile
import pandas as pd
import numpy as np
import joblib
import refine_seasonal_v3 as r
import seasonal_v3 as s
from prepare_groundwater import PREFIX


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--original-zip',type=Path,required=True);a=ap.parse_args()
    with zipfile.ZipFile(a.original_zip) as z:
        old=pd.read_csv(z.open(PREFIX+'data/processed/groundwater/baseline_predictions.csv'),dtype={'station_id':str})
    old.to_csv(s.DATA/'original_ridge_test_predictions.csv',index=False)
    p=pd.read_csv(s.OUT/'seasonal_pairs.csv',dtype={'station_id':str},parse_dates=['origin_date','issue_date','target_date','target_available_date'],float_precision='round_trip')
    raw=pd.read_csv(s.DATA/'quarterly_observations.csv',dtype={'station_id':str},parse_dates=['date']);d=r.add_legacy_features(p,s.panel(raw),raw)
    selection=pd.read_csv(r.OUT/'pre2013_candidate_selection.csv');choice=selection[selection.model.eq('ridge_v2style')].sort_values('robust_score').iloc[0]
    # Development-only choice; fit on all qualified pre-2021 outcomes for the point model.
    train=r.train_scope(d[d.target_available_date.lt('2021-01-01')],choice.scope)
    m=r.fit('ridge_v2style',train)
    legacy=pd.read_csv(s.DATA/'original_v2_regression_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
    test=legacy[['station_id','origin_date','target_date']].merge(d,on=['station_id','origin_date','target_date'],validate='one_to_one')
    test['year']=test.target_date.dt.year;test['season']=test.target_season
    test=test.merge(old[['station_id','year','season','depth_to_water_m','predicted_depth_m']],on=['station_id','year','season'],validate='one_to_one')
    assert len(test)==47 and np.allclose(test.depth_to_water_m,test.target_depth_m,atol=.005)
    test['v3_causal_ridge']=r.pred('ridge_v2style',m,test)
    scores=[]
    for name,x in [('all_47',test),('primary_44',test[test.horizon_days.le(365)])]:
        for model,p in [('v1_ridge_retrospective_reference',x.predicted_depth_m),('v3_causal_ridge',x.v3_causal_ridge),('persistence',x.depth_now)]:
            scores.append(dict(scope=name,model=model,**s.reg_metrics(x.target_depth_m,p)))
    test[['station_id','origin_date','target_date','target_depth_m','predicted_depth_m','v3_causal_ridge','depth_now']].to_csv(r.OUT/'ridge_same_row_predictions.csv',index=False)
    pd.DataFrame(scores).to_csv(r.OUT/'ridge_same_row_metrics.csv',index=False);joblib.dump(dict(model=m,scope=choice.scope,features=r.NUM+r.CAT,training_cutoff='2020-12-31'),r.OUT/'causal_ridge.joblib')
    print('V3 ridge scope selected on pre-2013 folds:',choice.scope);print(pd.DataFrame(scores).to_string(index=False))


if __name__=='__main__':main()
