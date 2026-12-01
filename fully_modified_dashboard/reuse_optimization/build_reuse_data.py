"""Build auditable watershed inputs; no inferred land ownership, verified reuse or pipe routes."""
from pathlib import Path
import csv, json, sys, math, collections, statistics, calendar
P=Path(__file__).resolve().parent; ROOT=P.parent; DATA=P/'data'
deps=ROOT.parent/'groundwater_v3'/'.deps'
if deps.is_dir():sys.path.insert(0,str(deps))
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from pyproj import Geod
from shapely.geometry import shape
GEOD=Geod(ellps='WGS84')
def rows(name):
    with (DATA/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def csv_out(name,rr):
    if not rr:return
    with (DATA/name).open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]));w.writeheader();w.writerows(rr)
def dist(a,b):return GEOD.inv(a[1],a[0],b[1],b[0])[2]/1000
def js_out(name,key,obj): (ROOT/name).write_text('window.'+key+' = '+json.dumps(obj,ensure_ascii=True,separators=(',',':'),allow_nan=False)+';\n',encoding='utf-8')

geo=json.loads((ROOT/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf-8'))
ag=[f for f in geo['features'] if f['properties']['zone_type']=='agricultural']; assert len(ag)==4
geom=[shape(f['geometry']) for f in ag]
assert all(x.is_valid for x in geom)
assert all(a.intersection(b).area<1e-9 for i,a in enumerate(geom) for b in geom[i+1:]),'Overlapping agricultural polygons; resolve before allocation'
et=json.loads((DATA/'era5_et0_daily_2021_2025.json').read_text(encoding='utf-8')); et_by={x['watershed_id']:x for x in et}
rain_by=collections.defaultdict(dict); rain_geometry={}
with (ROOT/'groundwater_v3/data/chirps_v3_monthly.csv').open(encoding='utf-8-sig',newline='') as f:
    for r in csv.DictReader(f):
        id=r['station_id']; rain_geometry[id]=(float(r['grid_lat']),float(r['grid_lon']))
        if '2021-01'<=r['date'][:7]<='2025-12':rain_by[id][r['date'][:7]]=float(r['rainfall_mm'])

land=[]; monthly=[]
with rasterio.open(DATA/'esa_worldcover_2021_corridor.tif') as src:
    assert src.crs.to_epsg()==4326
    arr=src.read(1); tr=src.transform; assert tr.b==0 and tr.d==0 and tr.a>0 and tr.e<0
    # Geodesic area of a single pixel in each latitude row; center-in-polygon rasterization.
    row_y=tr.f+np.arange(src.height)*tr.e; ax=tr.c; bx=ax+tr.a
    pixel_area=np.array([abs(GEOD.polygon_area_perimeter([ax,bx,bx,ax],[y,y,y+tr.e,y+tr.e])[0]) for y in row_y])
    seen=np.zeros(arr.shape,dtype=bool)
    for f in ag:
        wid=f['properties']['watershed_id']; mask=geometry_mask([f['geometry']],arr.shape,tr,invert=True,all_touched=False)
        assert not (mask&seen).any(); seen|=mask
        crop=mask&(arr==40); rr,cc=np.nonzero(crop); assert len(rr)>0
        measured_area=float(np.dot(mask.sum(axis=1),pixel_area))/10000; crop_area=float(np.dot(crop.sum(axis=1),pixel_area))/10000
        valid=float(np.dot((mask&(arr!=0)).sum(axis=1),pixel_area))/10000
        assert 0<crop_area<measured_area and valid/measured_area>.99
        yy=tr.f+(rr+.5)*tr.e; xx=tr.c+(cc+.5)*tr.a; ww=pixel_area[rr]
        lat=float(np.average(yy,weights=ww)); lon=float(np.average(xx,weights=ww)); center=shape(f['geometry']).centroid
        nearest=min(rain_geometry,key=lambda k:dist((center.y,center.x),rain_geometry[k])); rdist=dist((center.y,center.x),rain_geometry[nearest]);assert len(rain_by[nearest])==60
        row={'watershed_id':wid,'watershed_area_ha':round(measured_area,3),'cropland_ha':round(crop_area,3),'cropland_pct':round(100*crop_area/measured_area,3),'valid_coverage_pct':round(100*valid/measured_area,3),'crop_pixels':int(len(rr)),'cropland_reference_lat':round(lat,6),'cropland_reference_lon':round(lon,6),'polygon_centroid_lat':round(center.y,6),'polygon_centroid_lon':round(center.x,6),'chirps_reference_id':nearest,'chirps_grid_lat':rain_geometry[nearest][0],'chirps_grid_lon':rain_geometry[nearest][1],'chirps_grid_distance_km':round(rdist,3),'risk_class':f['properties']['risk_class'],'landcover_year':2021,'landcover_class':40,'source':'ESA WorldCover 10m 2021 v200'}
        land.append(row)
        d=et_by[wid]['response']; et_month=collections.defaultdict(list)
        row['et0_grid_lat']=float(d['latitude']);row['et0_grid_lon']=float(d['longitude']);row['et0_grid_distance_km']=round(dist((center.y,center.x),(row['et0_grid_lat'],row['et0_grid_lon'])),3)
        for date,v in zip(d['daily']['time'],d['daily']['et0_fao_evapotranspiration']):
            assert v is not None and math.isfinite(v) and v>=0; et_month[date[:7]].append(v)
        assert len(et_month)==60
        for ym,vv in sorted(et_month.items()):
            y,m=map(int,ym.split('-')); days=calendar.monthrange(y,m)[1]; assert len(vv)==days
            monthly.append({'watershed_id':wid,'month':ym,'days':days,'et0_mm':round(sum(vv),4),'rain_mm':round(rain_by[nearest][ym],4),'et0_source':'Open-Meteo ERA5 historical FAO ET0 at polygon centroid','et0_grid_lat':row['et0_grid_lat'],'et0_grid_lon':row['et0_grid_lon'],'et0_grid_distance_km':row['et0_grid_distance_km'],'rain_source':'CHIRPS v3 nearest existing grid','rain_grid_distance_km':round(rdist,3)})
csv_out('cropland_by_watershed.csv',land);csv_out('monthly_climate_2021_2025.csv',monthly)
crop_rows=rows('district_crop_area.csv'); crop=[{**r,'area_ha':float(r['area_ha']),'fao_midseason_kc':float(r['fao_midseason_kc'])} for r in crop_rows if r['report_year']=='2023-24']; composite=sum(r['area_ha']*r['fao_midseason_kc'] for r in crop)/sum(r['area_ha'] for r in crop)
irr=rows('district_irrigated_area.csv')[0]; irrigated=float(irr['net_irrigated_ha'])/float(irr['net_sown_ha'])
reports=rows('stp_reporting_2026.csv'); report_lookup={(r['stp_id'],r['report_month']):r for r in reports}
gis=json.loads((ROOT/'gis_snapshot.js').read_text(encoding='utf-8').strip().split('=',1)[1].rstrip('; '))
model_data=collections.defaultdict(list)
with (ROOT/'doddabele_stp_model/doddabele_master_stp_training.csv').open(encoding='utf-8-sig',newline='') as f:
    for r in csv.DictReader(f):model_data[r['stp_id']].append(r)
plants=[]; edges=[]; quality=[]
for pid in ['BWSSB-VV-DOD-20','BWSSB-VV-DOD-40']:
    asset=next(a for a in gis['assets'] if a['model_id']==pid); feb,mar=report_lookup[pid,'2026-02'],report_lookup[pid,'2026-03']; ratios=[]
    for r in model_data[pid]:
        inlet,out=float(r['inlet_flow_mld']),float(r['outlet_flow_mld'])
        if inlet>0 and 0<=out<=inlet:ratios.append(out/inlet)
    rec=statistics.median(ratios); cap=float(feb['design_capacity_mld']); utilisation=float(feb['reported_utilization_mld']); reused=float(feb['reported_reuse_mld']); max_resid=max(0,min(cap,utilisation)*rec-reused)
    for key,parameter,unit in [('outlet_ph','pH','pH units'),('outlet_bod_mg_l','BOD','mg/L'),('outlet_cod_mg_l','COD','mg/L'),('outlet_tss_mg_l','TSS','mg/L')]:
        vals=[float(r[key]) for r in model_data[pid] if r.get(key) not in ('',None) and math.isfinite(float(r[key]))]
        quality.append({'stp_id':pid,'parameter':parameter,'unit':unit,'sample_rows':len(vals),'median':round(statistics.median(vals),4) if vals else None,'p90':round(float(np.percentile(vals,90)),4) if vals else None,'first_report_date':min(r['date'] for r in model_data[pid]),'last_report_date':max(r['date'] for r in model_data[pid]),'status':'archived training-source samples; not current reuse certification'})
    plants.append({'id':pid,'name':asset['asset_name'],'lat':asset['lat'],'lon':asset['lon'],'capacity_mld':cap,'utilization_feb_mld':utilisation,'reported_reused_feb_mld':reused,'utilization_mar_mld':float(mar['reported_utilization_mld']),'historical_recovery_fraction':round(rec,6),'recovery_rows':len(ratios),'source_rows':len(model_data[pid]),'excluded_recovery_rows':len(model_data[pid])-len(ratios),'screened_hydraulic_residual_mld':round(max_resid,6),'verified_available_mld':None,'quality_and_delivery_verified':False,'coordinate_difference_km':asset['coordinate_difference_km']})
    for a in land:
        km=dist((asset['lat'],asset['lon']),(a['cropland_reference_lat'],a['cropland_reference_lon']))
        edges.append({'stp_id':pid,'watershed_id':a['watershed_id'],'distance_km':round(km,6),'route_status':'unverified straight-line to cropland-weighted reference (not a farm or pipeline)','verified_delivery':False})
csv_out('stp_supply_screening.csv',plants);csv_out('candidate_connection_distances.csv',edges);csv_out('stp_quality_archive_summary.csv',quality)
obj={'land':land,'climate':monthly,'plants':plants,'edges':edges,'crop':crop,'defaults':{'kc':round(composite,5),'irrigated_share':round(irrigated,6),'efficiency':.75,'effective_rain_fraction':.7,'diversion_fraction':.25,'max_distance_km':30,'month':3,'weather':'typical','mode':'verified'},'sources':{'land':'ESA WorldCover 2021 v200, class 40; https://esa-worldcover.org/en/data-access','crop':'NABARD Ramanagara PLP 2025-26, PDF p.23; district-level major crops only','kc':'FAO-56 Table 12 generic mid-season coefficients; https://www.fao.org/4/x0490e/x0490e0b.htm','et0':'Open-Meteo historical ERA5 ET0 2021–2025; https://open-meteo.com/en/docs/historical-weather-api','supply':'Karnataka February 2026 Table XXII p.17 and March 2026 Annexure 1 p.27 (user-provided PDFs; report month, not sampling dates)'},'verified_supply_available':False,'as_of':'2026-11-28'}
obj['quality_archive']=quality
# Current stress is unavailable for the four agricultural watersheds. Preserve the exact
# archived observation-based reference label, but permit it only as an opt-in research priority.
water=json.loads((ROOT/'dashboard_snapshot.js').read_text(encoding='utf-8').strip().split('=',1)[1].rstrip('; '))
priorities=[]
for a in land:
    wid=a['watershed_id']; exact=[q for q in gis['assets'] if q['watershed_id']==wid and q['asset_type']=='well' and q['spatial_match']=='exact_within' and q['model_id']]
    historical=[q for q in water['stressTest'] if any(w['model_id']==q['station_id'] for w in exact) and q.get('reference_v3') in ('safe','watch','critical')]
    latest=max(historical,key=lambda q:q['target_date']) if historical else None
    station=next((w for w in exact if latest and w['model_id']==latest['station_id']),None)
    sensors=[q for q in gis['telemetry'] if q.get('watershed_id')==wid]
    sensor_note='; '.join(f"{q['id']} ({q['date']}, {q['depth_m']} m; unclassified)" for q in sensors)
    eligible=bool(latest and latest['reference_v3']=='critical')
    priorities.append({'watershed_id':wid,'current_stress':'unknown','historical_reference_label':latest['reference_v3'] if latest else None,'historical_reference_date':latest['target_date'] if latest else None,'historical_reference_depth_m':latest['target_depth_m'] if latest else None,'station_id':station['model_id'] if station else None,'station_name':station['asset_name'] if station else None,'historical_priority_eligible':eligible,'sensor_evidence':sensor_note or None,'reason':'Archived observed/reference critical label only; current status unverified' if eligible else 'No current validated stress label; neutral weight, not safe','ahp_risk_class':a['risk_class']})
csv_out('watershed_priority_evidence.csv',priorities)
obj['priority_evidence']=priorities
obj['defaults'].update(policy='balanced',fairness_strength=1.0,historical_stress_multiplier=1.25)
obj['defaults']['demand_profile']='manual'
obj['demand_profiles']=json.loads((DATA/'supplementary/pmksy_profiles.json').read_text(encoding='utf8'))
obj['sources']['pmksy']='Ramanagara District Irrigation Plan 2016, historical field and taluk data; https://pmksy.gov.in/mis/Uploads/2016/20161224054326271-1.pdf'
js_out('reuse_snapshot.js','REUSE_DATA',obj)
js_out('farmer_reuse_snapshot.js','FARMER_REUSE_DATA',{'land':land,'climate':monthly,'defaults':obj['defaults'],'sources':obj['sources'],'verified_supply_available':False})
print('WorldCover cropland (ha):',[(r['watershed_id'],r['cropland_ha']) for r in land]);print('Crop coefficient proxy',composite,'district irrigation fraction',irrigated);print('Climate rows',len(monthly),'Plant screening',plants)
