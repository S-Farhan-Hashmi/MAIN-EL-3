"""Build an offline dashboard snapshot from the packaged model outputs (stdlib only)."""
import csv
import json
import collections
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def read_json(name):
    return json.loads((ROOT / 'data' / name).read_text(encoding='utf-8'))

def read_csv(name, numeric=(), fields=None):
    with (ROOT / name).open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    return [{k: (None if v == '' else float(v) if k in numeric else v)
             for k,v in row.items() if fields is None or k in fields} for row in rows]

def grouped(rows, key):
    result = collections.defaultdict(list)
    for row in rows:
        result[row[key]].append(row)
    return dict(result)

G = 'groundwater_v3/'
L = 'lake_hybrid/results/'
lake_old = read_json('lake_quality.json')
lake_fields = ['lake_id','date','lat','lon','bod_mgl','cod_mgl','do_mgl','ph','nitrate_n','conductivity','temperature_c','source','is_corridor','sample_count']
lake_upgrade='lake_upgrade/results/'
lake_history_path=lake_upgrade+'original_lake_observations.csv' if (ROOT/(lake_upgrade+'original_lake_observations.csv')).exists() else 'lake_v3/data/v3_model_ready_observations.csv'
lake_forecast_path=lake_upgrade+'recommended_forecasts.csv' if (ROOT/(lake_upgrade+'recommended_forecasts.csv')).exists() else L+'next_month_forecast_hybrid.csv'
lakes = grouped(read_csv(lake_history_path, lake_fields[2:10]+['sample_count'],lake_fields),'lake_id')
forecast = {r['lake_id']:r for r in read_csv(lake_forecast_path, ['pred_bod_mgl','prob_polluted','pred_polluted','v3_bod_challenger_mgl','pollution_probability_threshold'])}
lake_catalog = []
for id, rows in lakes.items():
    rows.sort(key=lambda r:r['date'])
    old = lake_old['lakes'].get(id,{})
    name = old.get('lake_name',id.replace('_',' ').title())
    if 'byramangala' in id: name = 'Byramangala (official CPCB monitoring site)'
    lake_catalog.append(dict(id=id,name=name,lat=rows[-1]['lat'],lon=rows[-1]['lon'],corridor=rows[-1]['is_corridor']=='True',n=len(rows),latest=rows[-1],forecast=forecast.get(id)))
lake_catalog.sort(key=lambda r:(not r['corridor'],r['name']))

rain = grouped(read_csv(G+'data/chirps_v3_monthly.csv',['lat','lon','grid_lat','grid_lon','rainfall_mm'],['station_id','date','lat','lon','grid_lat','grid_lon','rainfall_mm']),'station_id')
telemetry = grouped(read_csv(G+'telemetry_results/telemetry_daily_model_ready.csv',['depth_m','n_samples','lat','lon'],['station_key','sensor','network','anchor_hint','evidence','day','depth_m','n_samples','lat','lon','flag_one_day_jump_gt3m']),'sensor')
tf = read_csv(G+'telemetry_refined_results/refined_latest_forecast.csv',['lat','lon','horizon_days','origin_age_days','observed_origin_depth_m','q10','q50','q90','p_critical','p_critical_initial'])
metric_paths = {
    'seasonal': G+'refined_seasonal_results/same_row_metrics.csv',
    'ridge': G+'refined_seasonal_results/ridge_same_row_metrics.csv',
    'stress': G+'stress_fallback_results/same_label_and_coverage_metrics.csv',
    'telemetry': G+'telemetry_refined_results/combined_refined_regression.csv',
    'telemetryStress': G+'telemetry_results/combined_stress_metrics.csv',
    'atlas': G+'final_sources/new_round_evaluation_metrics.csv',
    'lakeTemporal': L+'same_row_temporal_metrics.csv',
    'lakeSpatial': L+'same_fold_spatial_metrics.csv',
}
metrics = {key:read_csv(path) for key,path in metric_paths.items()}
bundle = dict(wells=read_json('wells.json'),series=read_json('time_series.json'),legacyRain=read_json('rainfall.json'),legacyModels=read_json('models.json'),legacyLake=lake_old,stp=read_json('stp_data.json'),
    lakes=lake_catalog,lakeSeries=lakes,rain=rain,telemetry=telemetry,telemetryForecasts=tf,metrics=metrics,metricPaths=metric_paths,
    seasonalTest=read_csv(G+'data/original_v2_regression_test.csv',['target_depth_m','q10','q50','q90','persistence_depth_m'],['station_id','target_date','target_depth_m','q10','q50','q90','persistence_depth_m']),
    stressTest=read_csv(G+'stress_fallback_results/predictions.csv',['target_depth_m','q50','p_critical_v3','watch_v3','critical_v3'],['station_id','target_date','target_depth_m','q50','reference_v3','forecast_v3','p_critical_v3','watch_v3','critical_v3','threshold_rule','forecast_label_raw','forecast_label']),
    telemetryTest={str(h):read_csv(G+f'telemetry_refined_results/refined_test_predictions_{h}d.csv',['actual_depth_m','refined_q50','refined_q10','refined_q90','persistence_depth_m'],['sensor','target_date','actual_depth_m','refined_q50','refined_q10','refined_q90','persistence_depth_m']) for h in [30,90]},
    lakeTest=read_csv(L+'same_row_temporal_predictions.csv',['actual_bod_mgl','hybrid_reg_log','v2_selected_log','v3_log','hybrid_prob','hybrid_flag']),
    inventory=read_csv(G+'data/station_inventory.csv',['lat','lon','observations','min_depth_m','max_depth_m']),
    atlas=read_csv(G+'final_sources/atlas_new_round_candidates.csv',['lat','lon','atlas_depth_m','distance_m']),
    byramangala=read_csv('lake_v2/byramangala/mappingmalnad_outlet_bod_approximate.csv'),
    metadata=read_json('metadata.json'))
expected_lake_rows=4248
if lake_history_path.startswith(lake_upgrade):expected_lake_rows+=json.loads((ROOT/(lake_upgrade+'data_audit.json')).read_text(encoding='utf8'))['added_known_station_rows']
assert len(bundle['wells'])==8 and len(bundle['lakes'])==102 and sum(map(len,lakes.values()))==expected_lake_rows
assert len(tf)==8 and sum(map(len,rain.values()))==24200 and len(bundle['stp']['plants'])==2
out=ROOT/'dashboard_snapshot.js'
out.write_text('window.WATER_DATA = '+json.dumps(bundle,ensure_ascii=True,separators=(',',':'),allow_nan=False)+';\n',encoding='utf-8')
print(f'Built {out.name}: {out.stat().st_size:,} bytes; {len(lakes)} lakes, {len(telemetry)} telemetry sensors, {len(rain)} rainfall locations.')

# A small, independent landing-page preview avoids loading the full dashboard snapshot.
preview_sensor = sorted(telemetry['Thalaghattapurapz_1'], key=lambda r:r['day'])[-90:]
preview_lake = [r for r in lakes['kengeritank'] if r['bod_mgl'] is not None][-15:]
preview = {
    'as_of': '2026-11-27',
    'groundwater': [{'date':r['day'],'value':r['depth_m']} for r in preview_sensor if r['depth_m'] is not None],
    'lake': [{'date':r['date'],'value':r['bod_mgl']} for r in preview_lake],
    'plants': [{'id':r['stp_id'],'capacity':r['design_capacity_mld']} for r in bundle['stp']['plants']],
    'counts': {'wells':len(bundle['wells']),'sensors':len(telemetry),'lakes':len(lakes),'rain':len(rain)},
}
assert preview['groundwater'] and preview['lake'] and preview['plants']
landing_out=ROOT/'landing_preview.js'
landing_out.write_text('window.WATER_PREVIEW = '+json.dumps(preview,ensure_ascii=True,separators=(',',':'),allow_nan=False)+';\n',encoding='utf-8')
print(f'Built {landing_out.name}: {landing_out.stat().st_size:,} bytes')

if (ROOT/'gis_handoff').is_dir():
    import subprocess, sys
    subprocess.run([sys.executable,str(ROOT/'build_gis.py')],check=True)
