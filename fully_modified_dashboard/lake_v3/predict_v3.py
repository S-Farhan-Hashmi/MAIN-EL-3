"""Use the local V3 model and optionally append new measured lake-months."""
from pathlib import Path
import argparse
import joblib
import numpy as np
import pandas as pd
from train_v3 import ROOT,CORRIDOR,BYRA,latest_predictions,cold_predict


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--new-observations',type=Path);ap.add_argument('--unseen-locations',type=Path)
    ap.add_argument('--as-of',default=pd.Timestamp.today().strftime('%Y-%m-%d'));ap.add_argument('--out',type=Path,default=ROOT/'results/inference_v3.csv')
    args=ap.parse_args();as_of=pd.Timestamp(args.as_of)
    if args.unseen_locations:
        d=pd.read_csv(args.unseen_locations,parse_dates=['date']);d['month']=d.date.dt.month
        d['target_sin']=np.sin(2*np.pi*d.month/12);d['target_cos']=np.cos(2*np.pi*d.month/12)
        ref=pd.read_csv(ROOT/'results/cold_start_reference.csv',parse_dates=['date'])
        if set(d.lake_id)&set(ref.lake_id):raise ValueError('Use observed-history forecast for existing lake IDs')
        if not d.date.gt(ref.date.max()).all():raise ValueError('Unseen estimate target must postdate reference training observations')
        metrics=pd.read_csv(ROOT/'results/unseen_lake_group_metrics.csv')
        selected=metrics[metrics.scope.eq('all_lakes')].sort_values('mae_mgl').model.iloc[0]
        d['pred_bod_mgl']=10**cold_predict(selected,ref,d)
        d['model']=selected;d['forecast_status']='spatial_estimate_not_independently_validated'
        d.to_csv(args.out,index=False);print('Wrote spatial estimates',len(d));return
    bundle=joblib.load(ROOT/'results/lake_v3_model.joblib')
    if as_of<pd.Timestamp(bundle['training_last_target']):raise ValueError('As-of predates fitted model')
    data=pd.read_csv(ROOT/'data/v3_model_ready_observations.csv',parse_dates=['date'])
    if args.new_observations:
        new=pd.read_csv(args.new_observations,parse_dates=['date'])
        for c in ['bod_mgl','lat','lon']:new[c]=pd.to_numeric(new[c],errors='raise')
        if not new.bod_mgl.gt(0).all() or not new.date.dt.day.eq(1).all() or new[['lat','lon']].isna().any().any():
            raise ValueError('Require positive measured BOD, verified coordinates, YYYY-MM-01 date')
        new['log_bod_mgl']=np.log10(new.bod_mgl);new['source']='new_measured_observation'
        for raw,log in [('cod_mgl','log_cod_mgl'),('nitrate_n','log_nitrate_n'),('conductivity','log_conductivity')]:
            if raw in new:new[log]=np.log10(new[raw].where(new[raw]>0))
        data=pd.concat([data,new],ignore_index=True)
    if data.duplicated(['lake_id','date']).any():raise ValueError('Reconcile duplicate lake-months before inference')
    # Only completed month labels are eligible as forecast origins.
    data=data[data.date<as_of.to_period('M').to_timestamp()]
    p=latest_predictions(data,bundle,as_of);p.to_csv(args.out,index=False)
    print('Wrote',len(p),'forecasts; status',p.forecast_status.value_counts().to_dict())


if __name__=='__main__':main()
