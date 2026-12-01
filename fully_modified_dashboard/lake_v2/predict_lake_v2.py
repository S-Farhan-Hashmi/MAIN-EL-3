"""Generate next-month estimates from the locally trained V2 bundle.

Only load the model produced by lake_v2_pipeline.py; joblib is not trusted input.
Supply new observed lake-months, not simulated measurements.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import joblib
import pandas as pd

from lake_v2_pipeline import ROOT, read_clean, present_latest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--new-observations', type=Path, help='Optional cleaned CSV: date, lake_id, lat, lon, bod_mgl; optional origin chemistry')
    ap.add_argument('--as-of', default=pd.Timestamp.today().strftime('%Y-%m-%d'))
    ap.add_argument('--out', type=Path, default=ROOT/'results'/'inference_v2.csv')
    ap.add_argument('--ml-challenger', action='store_true', help='Use validation-selected ML challenger instead of the conservative selected regression')
    args = ap.parse_args()
    as_of = pd.Timestamp(args.as_of)
    bundle = joblib.load(ROOT/'results'/'lake_v2_model.joblib')
    if as_of < pd.Timestamp(bundle['training_last_target']):
        raise ValueError('As-of date predates fitted training records')
    train = read_clean(ROOT/'inputs'/'lake_clean_train.csv')
    latest = read_clean(ROOT/'inputs'/'lake_clean_test.csv')
    base = pd.concat([train,latest],ignore_index=True)
    if args.new_observations:
        new = read_clean(args.new_observations)
        if not new.date.dt.day.eq(1).all():
            raise ValueError('Dates must denote lake-months as YYYY-MM-01')
        if new[['lat','lon']].isna().any().any():
            raise ValueError('Verified lake coordinates required')
        base = pd.concat([base,new],ignore_index=True)
    if base.duplicated(['lake_id','date']).any():
        raise ValueError('Duplicate lake-months: reconcile measurements before inference')
    # Month labels are not exact sample availability dates. Conservatively use completed months.
    base = base[base.date<as_of.to_period('M').to_timestamp()]
    ext = pd.read_csv(ROOT/'results'/'matched_historical_lake_months.csv',parse_dates=['date'])
    augmented = pd.concat([base,ext[ext.date<as_of.to_period('M').to_timestamp()]],ignore_index=True)
    if augmented.duplicated(['lake_id','date']).any():
        raise ValueError('New observations overlap matched historical months')
    histories = {'original_only':base, 'with_historical':augmented}
    rkey = 'ml_challenger' if args.ml_challenger else 'regression'
    rn, reg = bundle[rkey+'_name'], bundle[rkey]
    cn, cls = bundle['classification_name'], bundle['classification']
    pair = (rn,reg,cn,cls,bundle['threshold'])
    reg_result = present_latest(histories[bundle[rkey+'_variant']],pair,as_of)
    cls_result = present_latest(histories[bundle['classification_variant']],pair,as_of)
    result = reg_result.drop(columns=['prob_polluted','pred_polluted']).merge(
        cls_result[['lake_id','prob_polluted','pred_polluted']],on='lake_id',validate='one_to_one')
    result['regression_model'] = rn
    result['classification_model'] = cn
    result['pollution_probability_threshold'] = bundle['threshold']
    args.out.parent.mkdir(parents=True,exist_ok=True)
    result.to_csv(args.out,index=False)
    print(f'Wrote {len(result)} lake-month forecasts to {args.out}; {result.forecast_status.value_counts().to_dict()}')


if __name__ == '__main__':
    main()
