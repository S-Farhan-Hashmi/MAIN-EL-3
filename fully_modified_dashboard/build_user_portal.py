"""Build a public, read-only summary from the local project snapshots.

Do not grant public access to developer raw datasets or model artifacts. This export
contains mapped research outputs and the precomputed, conditional allocation scenarios.
"""
from pathlib import Path
import json, sys, math, csv
from shapely.geometry import shape, Point
from pyproj import Geod

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/'reuse_optimization'))
from multiobjective import solve

def load(name):
    return json.loads((ROOT/name).read_text(encoding='utf8').split('=',1)[1].strip().rstrip(';'))

def pick(row, keys):
    return {k: row.get(k) for k in keys.split()}

def main():
    gis, water, reuse = [load(n) for n in ('gis_snapshot.js','dashboard_snapshot.js','reuse_snapshot.js')]
    source_geo=json.loads((ROOT/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))
    polygons={f['properties']['watershed_id']:shape(f['geometry']) for f in source_geo['features']}
    assert len(polygons)==18 and all(g.is_valid for g in polygons.values())
    def matches(lon,lat):
        point=Point(lon,lat)
        return [wid for wid,geometry in polygons.items() if geometry.covers(point)]
    def locate(row,preferred=None):
        result=matches(row['lon'],row['lat'])
        row['handoff_watershed_id']=preferred
        row['geographic_matches']=result
        if len(result)==1:
            row.update(watershed_id=result[0],spatial_match='exact_within',polygon_contains=True)
        elif len(result)>1:
            # A boundary point touching multiple polygons is not forced into a zone.
            row.update(watershed_id=None,spatial_match='ambiguous_boundary',polygon_contains=False)
        elif preferred in polygons:
            row.update(watershed_id=preferred,spatial_match='nearest_edge_snap',polygon_contains=False)
        else:
            row.update(watershed_id=None,spatial_match='outside_handoff_no_assignment',polygon_contains=False)
        return row
    wells={w['station_id']:w for w in water['wells']}
    lakes={l['id']:l for l in water['lakes']}
    plants={p['stp_id']:p for p in water['stp']['plants']}
    stress={}
    for r in water['stressTest']:
        sid=r['station_id']
        if r.get('reference_v3') is not None and (sid not in stress or r['target_date']>stress[sid]['target_date']):
            stress[sid]=r
    data={'as_of':'2026-11-29','features':gis['features'],'zones':[
        pick(r,'watershed_id zone_type area_km2 recharge_class ahp_recharge_score integrated_risk_score risk_class')
        for r in gis['scores']], 'assets':[], 'telemetry':[], 'agriculture':[
        pick(a,'watershed_id cropland_ha cropland_pct cropland_reference_lat cropland_reference_lon')
        for a in reuse['land']], 'plants':[], 'scenarios':{},'counts':gis['counts'],'rainfall':{},'map_audit':{}}
    for a in gis['assets']:
        out=pick(a,'asset_id asset_name asset_type lat lon watershed_id spatial_match polygon_contains model_id coordinate_difference_km capacity_mld')
        out['observation']=a['observation']
        mid=a['model_id']
        if a['asset_type']=='well' and mid in wells:
            out.update(lat=wells[mid]['lat'],lon=wells[mid]['lon'],coordinate_source='manual_well_monitoring_location')
            out['forecast']=pick(wells[mid]['forecast'],'target_date q10 q50 q90 forecast_status level_stable')
            out['stress_reference']=pick(stress[mid],'target_date target_depth_m reference_v3 forecast_v3') if mid in stress else None
        if a['asset_type']=='lake' and mid in lakes:
            l=lakes[mid]
            out.update(lat=l['lat'],lon=l['lon'],coordinate_source='audited_lake_monitoring_location')
            out['forecast']=pick(l['forecast'],'forecast_month pred_bod_mgl prob_polluted pred_polluted forecast_status') if l.get('forecast') else None
        if a['asset_type']=='stp' and mid in plants:
            out['historical_stp']=pick(plants[mid],'start_date end_date mean_inflow_mld overflow_rate_pct')
        out.setdefault('coordinate_source','supplied_GIS_handoff')
        locate(out,a['watershed_id'])
        data['assets'].append(out)
    # Audit all available measured lake locations against the actual watershed polygons.
    # Include true within-polygon stations regardless of their separate model-scope flag.
    # Keep original corridor sites outside the handoff as unassigned monitoring points.
    linked={a['model_id'] for a in data['assets']}
    for l in water['lakes']:
        if l['id'] in linked or (not l['corridor'] and not matches(l['lon'],l['lat'])):continue
        o=l['latest']
        data['assets'].append(locate(dict(asset_id=l['id'],asset_name=l['name'],asset_type='lake',lat=l['lat'],lon=l['lon'],
            coordinate_source='audited_lake_monitoring_location',model_id=l['id'],coordinate_difference_km=None,capacity_mld=None,
            observation=dict(value=o['bod_mgl'],date=o['date'],unit='mg/L',parameter='BOD',status='archived measured sample'),
            forecast=pick(l['forecast'],'forecast_month pred_bod_mgl prob_polluted pred_polluted forecast_status') if l.get('forecast') else None)))
    for t in gis['telemetry']:
        row=pick(t,'id lat lon watershed_id match date depth_m anchor_hint')
        locate(row)
        row['forecasts']=[pick(f,'horizon_days origin_date target_date forecast_status q10 q50 q90 stress_label') for f in water['telemetryForecasts'] if f['sensor']==t['id']]
        data['telemetry'].append(row)
    for p in reuse['plants']:
        row=pick(p,'id name lat lon capacity_mld utilization_feb_mld reported_reused_feb_mld utilization_mar_mld screened_hydraulic_residual_mld coordinate_difference_km')
        row['coordinate_source']='GIS screening reference used in V2 distance model'
        data['plants'].append(locate(row))
    # CHIRPS analogue month, for all watersheds rather than only agricultural demand.
    # Agricultural rows retain the identical reference used by the existing V2 model.
    geod=Geod(ellps='WGS84')
    rain={}
    for rid,records in water['rain'].items():
        months={a['date'][:7]:a['rainfall_mm'] for a in records if '2021-01'<=a['date'][:7]<='2025-12' and a['rainfall_mm'] is not None}
        if len(months)==60:
            rain[rid]={'lat':records[-1]['grid_lat'],'lon':records[-1]['grid_lon'],'months':months}
    assert rain
    land={a['watershed_id']:a for a in reuse['land']}
    for wid,p in polygons.items():
        centroid=p.centroid
        distance=lambda r:geod.inv(centroid.x,centroid.y,r['lon'],r['lat'])[2]/1000
        rid=land[wid]['chirps_reference_id'] if wid in land else min(rain,key=lambda k:distance(rain[k]))
        assert rid in rain
        q=rain[rid]
        data['rainfall'][wid]=dict(reference_id=rid,grid_lat=q['lat'],grid_lon=q['lon'],distance_km=round(distance(q),3),months=q['months'],source='CHIRPS v3 nearest existing grid; historical area proxy, not a point measurement')
    for zone in data['zones']:
        wid=zone['watershed_id']
        ls=[a for a in data['assets'] if a['asset_type']=='lake' and a['watershed_id']==wid]
        ws=[a for a in data['assets'] if a['asset_type']=='well' and a['watershed_id']==wid]
        exact_bod=[a for a in ls if a['spatial_match']=='exact_within' and a.get('observation') and a['observation']['value'] is not None]
        exact_wells=[a for a in ws if a['spatial_match']=='exact_within' and a.get('observation') and a['observation']['value'] is not None]
        telemetry=[a for a in data['telemetry'] if a['watershed_id']==wid and a['spatial_match']=='exact_within']
        zone['coverage']=dict(lake_direct_bod=len(exact_bod),lake_approx_bod=sum(a['spatial_match']=='nearest_edge_snap' and a.get('observation') is not None and a['observation']['value'] is not None for a in ls),lake_mapped=len(ls),
            lake_exact_mapped=sum(a['spatial_match']=='exact_within' for a in ls),well_direct=len(exact_wells),telemetry_direct=len(telemetry),agriculture_modeled=wid in land,rainfall_available=wid in data['rainfall'])
    data['map_audit']={'coordinate_method':'Full supplied watershed geometry, exact point containment; approximate handoff associations remain separate.',
        'lake_zones_with_direct_bod':sum(z['coverage']['lake_direct_bod']>0 for z in data['zones']),
        'groundwater_zones_with_direct_observation':sum(z['coverage']['well_direct']+z['coverage']['telemetry_direct']>0 for z in data['zones']),
        'rainfall_zones':len(data['rainfall']),'agricultural_zones':len(land),'lake_station_inventory_checked':len(water['lakes']),
        'lake_added_by_geometry':[a['asset_id'] for a in data['assets'] if a['asset_type']=='lake' and a['handoff_watershed_id'] is None and a['spatial_match']=='exact_within']}
    # Independent, dated observed-depth screening; never overwrite official stress.
    stress_path=ROOT/'groundwater_v3/current_stress/current_stress_summary.json'
    stress=json.loads(stress_path.read_text(encoding='utf8'))
    assert set(stress['zones'])=={z['watershed_id'] for z in data['zones']}
    assert all(z['official_stress']=='unknown' for z in stress['zones'].values())
    data['current_stress']={k:stress[k] for k in ('as_of','baseline_cutoff','method','stations','zones','counts','limitations')}
    corridor_screen=json.loads((ROOT/'groundwater_v3/current_stress/corridor_stress_screen.json').read_text(encoding='utf8'))
    assert set(corridor_screen['zones'])==set(stress['zones'])
    assert all(v['official_stress']=='unknown' for v in corridor_screen['zones'].values())
    data['corridor_stress_screen']=corridor_screen
    model_stress=json.loads((ROOT/'groundwater_v3/current_stress/model_stress_summary.json').read_text(encoding='utf8'))
    assert set(model_stress['zones'])==set(stress['zones'])
    assert all(v['official_stress']=='unknown' for v in model_stress['zones'].values())
    regional_root=ROOT/'groundwater_v3/regional_v4'
    regional=json.loads((regional_root/'regional_summary.json').read_text(encoding='utf8'))
    assert set(regional['zones'])==set(stress['zones']) and all(v['official_stress']=='unknown' for v in regional['zones'].values())
    locations={}
    with (regional_root/'training_labels.csv').open(encoding='utf8',newline='') as f:
        for row in csv.DictReader(f):
            key=(round(float(row['lat']),5),round(float(row['lon']),5),row['watershed_id']!='outside_training_region')
            locations[key]=locations.get(key,0)+1
    regional['training_locations']=[dict(lat=a,lon=b,in_corridor=c,label_rows=n) for (a,b,c),n in locations.items()]
    regional_view={**model_stress,'model_family':'Regional-trained groundwater stress model','spatial_model':regional['model'],'spatial_train_rows':regional['all_label_rows'],'spatial_train_stations':regional['station_series'],'spatial_holdout':regional['matched_test'],'spatial_baseline':regional['majority_baseline'],'zones':regional['zones'],'counts':regional['counts'],'regional_version':True}
    data['model_stress']=regional_view if regional['promoted'] else model_stress
    data['model_stress_alternate']=model_stress if regional['promoted'] else regional_view
    data['regional_model']=regional
    upgrade_root=ROOT/'lake_upgrade/results'
    if (upgrade_root/'summary.json').exists():
        upgrade=json.loads((upgrade_root/'summary.json').read_text(encoding='utf8'))
        with (upgrade_root/'corridor_spatial_estimates.csv').open(encoding='utf8',newline='') as f:
            es={r['asset_id']:r for r in csv.DictReader(f)}
        attached=0
        for a in data['assets']:
            if a['asset_type']!='lake' or a['asset_id'] not in es:continue
            r=es[a['asset_id']];assert a['spatial_match']=='exact_within' and r['watershed_id']==a['watershed_id']
            assert abs(float(r['lat'])-a['lat'])<1e-5 and abs(float(r['lon'])-a['lon'])<1e-5
            a['spatial_estimate']=dict(pred_bod_mgl=float(r['pred_bod_mgl']),target_month=r['date'][:7],model=r['model'],observed_training_site=r['observed_training_site']=='True',status=r['status'])
            attached+=1
        assert attached==len(es)==upgrade['spatial']['mapped_estimates']
        data['lake_upgrade']=upgrade
    # Reuse the unchanged solver, not a second approximation of the allocation.
    for profile in ('manual','pmksy_field_annual','pmksy_field_seasonal','pmksy_taluk'):
        for month in range(1,13):
            for weather in ('wet','typical','dry'):
                r=solve(reuse,dict(month=month,weather=weather,mode='conditional',policy='balanced',demand_profile=profile))
                rows=[]
                for d in r['demands']:
                    wid=d['watershed_id']; delivered=sum(e['allocated_m3_day'] for e in r['flows'] if e['watershed_id']==wid)
                    rows.append(dict(watershed_id=wid,demand_mld=d['demand_m3_day']/1000,allocated_mld=delivered/1000,
                        remaining_mld=max(0,d['demand_m3_day']-delivered)/1000,coverage=r['coverage_by_watershed'][wid],
                        rain_mm=d['rain_mm'],et0_mm=d['et0_mm'],irrigated_area_proxy_ha=d['irrigated_area_proxy_ha']))
                for row in rows:
                    assert abs(row['rain_mm']-data['rainfall'][row['watershed_id']]['months'][r['historical_weather_month']])<1e-3
                data['scenarios'][f'{profile}:{month}:{weather}']=dict(historical_month=r['historical_weather_month'],
                    demand_mld=r['total_demand_m3_day']/1000,allocated_mld=r['total_allocated_m3_day']/1000,
                    verified_mld=0,rows=rows,flows=[dict(stp_id=e['stp_id'],watershed_id=e['watershed_id'],
                        allocation_mld=e['allocated_m3_day']/1000,distance_km=e['distance_km']) for e in r['flows']],
                    supply_mld=sum(r['conditional_supply_m3_day'].values())/1000,irrigated_share=r['options']['irrigated_share'])
    assert len(data['scenarios'])==144 and len(data['zones'])==18
    assert 'byramangalatank_cpcb' in data['map_audit']['lake_added_by_geometry']
    (ROOT/'user_snapshot.js').write_text('window.USER_DATA = '+json.dumps(data,separators=(',',':'),allow_nan=False)+';\n',encoding='utf8')
    print(f"User snapshot: {len(data['zones'])} zones, {len(data['assets'])} mapped/research points, {len(data['telemetry'])} telemetry sensors, {len(data['scenarios'])} scenario combinations.")

if __name__=='__main__':
    main()
