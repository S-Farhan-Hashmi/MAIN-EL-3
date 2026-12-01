"""Lake V2–V3 routing: frozen V2 BOD for original corridor, V3 for other tasks."""
from pathlib import Path
import argparse
import sys

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
V2, V3 = ROOT.parent / 'lake_v2', ROOT.parent / 'lake_v3'
sys.path[:0] = [str(V2), str(V3)]
import lake_v2_pipeline as old
import train_v3 as new

CORRIDOR, BYRA = new.CORRIDOR, new.BYRA


def load_inputs():
    # Only trusted locally generated bundles, not arbitrary user-supplied pickle files.
    b2 = joblib.load(V2 / 'results/lake_v2_model.joblib')
    b3 = joblib.load(V3 / 'results/lake_v3_model.joblib')
    measured = pd.read_csv(V3 / 'data/v3_model_ready_observations.csv', parse_dates=['date'])
    legacy = old.read_clean(V2 / 'inputs/lake_clean_train.csv')
    # Preserve V2's training-era history and feature semantics; use directly
    # measured KSPCB months after the frozen V2 cutoff, not old July labels.
    fresh = pd.read_csv(V3 / 'data/measured_kspcb_matched.csv', parse_dates=['date'])
    fresh = fresh[fresh.date.gt(pd.Timestamp(b2['training_last_target']))]
    h2 = pd.concat([legacy, fresh], ignore_index=True)
    if b2['ml_challenger_variant'] == 'with_historical':
        extra = pd.read_csv(V2 / 'results/matched_historical_lake_months.csv', parse_dates=['date'])
        h2 = pd.concat([extra, h2], ignore_index=True)
    return b2, b3, h2, measured


def add_observations(path, h2, h3, as_of):
    d = pd.read_csv(path, parse_dates=['date'])
    if not {'lake_id', 'date', 'lat', 'lon', 'bod_mgl'}.issubset(d):
        raise ValueError('Missing required observed lake-month columns')
    for col in ['lat', 'lon', 'bod_mgl']:
        d[col] = pd.to_numeric(d[col], errors='raise')
    if (not d.date.dt.day.eq(1).all() or not d.date.ge('1900-01-01').all()
        or not d.date.lt(as_of.to_period('M').to_timestamp()).all()
        or not np.isfinite(d[['lat', 'lon', 'bod_mgl']]).all().all()
        or not d.bod_mgl.gt(0).all() or not d.lat.between(-90,90).all()
        or not d.lon.between(-180,180).all() or d.lake_id.isna().any()):
        raise ValueError('Require positive measured BOD, valid coordinates and completed YYYY-MM-01 months')
    d['source'] = 'new_measured_observation'
    d['log_bod_mgl'] = np.log10(d.bod_mgl)
    for raw, log in [('cod_mgl','log_cod_mgl'), ('conductivity','log_conductivity'), ('nitrate_n','log_nitrate_n')]:
        if raw in d:
            x = pd.to_numeric(d[raw], errors='coerce')
            d[log] = np.log10(x.where(x.gt(0)))
    for col, bounds in [('do_mgl',(0,25)), ('ph',(0,14)), ('temperature_c',(0,50))]:
        if col in d:
            x = pd.to_numeric(d[col], errors='coerce')
            d[col] = x.where(x.between(*bounds))
    for h in (h2, h3):
        if pd.concat([h[['lake_id','date']], d[['lake_id','date']]]).duplicated().any():
            raise ValueError('Reconcile duplicate lake-months before inference')
    return pd.concat([h2,d], ignore_index=True), pd.concat([h3,d], ignore_index=True)


def predict(b2, b3, h2, h3, as_of):
    as_of = pd.Timestamp(as_of)
    last_fit = max(pd.Timestamp(b2['training_last_target']), pd.Timestamp(b3['training_last_target']))
    if as_of < last_fit:
        raise ValueError('As-of predates the fitted hybrid models')
    cutoff = as_of.to_period('M').to_timestamp()
    h2, h3 = h2[h2.date.lt(cutoff)], h3[h3.date.lt(cutoff)]
    if any(h.duplicated(['lake_id','date']).any() for h in (h2,h3)):
        raise ValueError('Duplicate lake-month history')
    result = new.latest_predictions(h3,b3,as_of)
    # A forecast for the current month is not automatically expired on day one.
    current = result.forecast_month.eq(as_of.strftime('%Y-%m')) & result.forecast_status.ne('stale_origin_model_trained_after_target')
    result.loc[current,'forecast_status'] = 'current_target_month_verify_input_freshness'
    result['v3_bod_challenger_mgl'] = result.pred_bod_mgl
    result['bod_model_version'] = 'v3'
    result['classification_model_version'] = 'v3'
    result['pollution_probability_threshold'] = result.scope.map({s: p['cls_threshold'] for s,p in b3['scopes'].items()})
    result['model_version'] = 'lake_hybrid_v2_v3'
    result['routing_reason'] = 'v3_measured_scope'
    for i, row in result.iterrows():
        if row.lake_id not in CORRIDOR:
            if row.lake_id == BYRA:
                result.loc[i,'routing_reason'] = 'separate_byramangala_station_v3'
            continue
        g = h2[h2.lake_id.eq(row.lake_id)].sort_values('date')
        origin = pd.Timestamp(row.latest_month + '-01')
        # Never silently mix forecasts issued from different origin months.
        if g.empty or g.date.max() != origin:
            result.loc[i,'routing_reason'] = 'v3_fallback_v2_origin_unavailable'
            continue
        result.loc[i,['bod_model_version','regression_model','routing_reason']] = ['v2', b2['ml_challenger_name'], 'v2_frozen_corridor_bod']
        if row.forecast_status == 'stale_origin_model_trained_after_target':
            continue
        f = pd.DataFrame([old.features(g,origin + pd.offsets.MonthBegin(1))])
        p = old.reg_predict(b2['ml_challenger_name'],b2['ml_challenger'],f)[0]
        result.loc[i,'pred_bod_mgl'] = round(float(10**np.clip(p,-3,3.5)),3)
    return result


def spatial_estimates(path, as_of):
    d = pd.read_csv(path,parse_dates=['date'])
    h = pd.read_csv(V3 / 'data/v3_model_ready_observations.csv',parse_dates=['date'])
    ref = pd.read_csv(V3 / 'results/cold_start_reference.csv',parse_dates=['date'])
    if set(d.lake_id) & set(h.lake_id):
        raise ValueError('Existing station IDs require measured-history inference')
    if (not d.date.dt.day.eq(1).all() or not d.date.gt(ref.date.max()).all()
        or pd.Timestamp(as_of) < ref.date.max() or not np.isfinite(d[['lat','lon']]).all().all()
        or not d.lat.between(-90,90).all() or not d.lon.between(-180,180).all()):
        raise ValueError('Require valid coordinates and month targets after the spatial reference period')
    d['month'] = d.date.dt.month
    d['pred_bod_mgl'] = 10**new.cold_predict('neighbor_seasonal',ref,d)
    d['model_version'] = 'v3_neighbor_seasonal'
    d['forecast_status'] = 'spatial_estimate_not_independently_validated'
    return d


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--as-of',default=pd.Timestamp.today().strftime('%Y-%m-%d'))
    p.add_argument('--new-observations',type=Path)
    p.add_argument('--unseen-locations',type=Path)
    p.add_argument('--out',type=Path,default=ROOT/'results/next_month_forecast_hybrid.csv')
    a = p.parse_args(); as_of = pd.Timestamp(a.as_of)
    if a.unseen_locations:
        if a.new_observations: p.error('Use separate calls for spatial estimates and measured forecasts')
        result = spatial_estimates(a.unseen_locations, as_of)
    else:
        b2,b3,h2,h3 = load_inputs()
        if a.new_observations: h2,h3=add_observations(a.new_observations,h2,h3,as_of)
        result = predict(b2,b3,h2,h3,as_of)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    result.to_csv(a.out,index=False)
    print(f'Wrote {len(result)} rows to {a.out}; statuses: {result.forecast_status.value_counts().to_dict()}')


if __name__=='__main__': main()
