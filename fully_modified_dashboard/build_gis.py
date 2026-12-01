"""Integrate the supplied GIS/AHP handoff with the packaged model station IDs.
No hydrological connectivity, verified supply or new model score is inferred.
Uses only Python's standard library; source GeoJSON and CSVs remain unchanged.
"""
from pathlib import Path
import csv, json, math

ROOT=Path(__file__).resolve().parent
HANDOFF=ROOT/'gis_handoff'
def rows(name):
    with (HANDOFF/'gis'/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
def num(v): return float(v) if v not in (None,'') else None
def write(name,key,data):
    (ROOT/name).write_text('window.'+key+' = '+json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False)+';\n',encoding='utf-8')
def load_snapshot():
    s=(ROOT/'dashboard_snapshot.js').read_text(encoding='utf-8').strip()
    return json.loads(s.split('=',1)[1].rstrip('; '))
def inside_ring(lon,lat,ring):
    inside=False
    for a,b in zip(ring,ring[1:]+ring[:1]):
        if (a[1]>lat)!=(b[1]>lat) and lon<(b[0]-a[0])*(lat-a[1])/(b[1]-a[1])+a[0]: inside=not inside
    return inside
def in_polygon(lon,lat,rings): return inside_ring(lon,lat,rings[0]) and not any(inside_ring(lon,lat,r) for r in rings[1:])
def km(a,b):
    p,q=map(math.radians,(a[0],b[0])); dp=q-p; dl=math.radians(b[1]-a[1]); h=math.sin(dp/2)**2+math.cos(p)*math.cos(q)*math.sin(dl/2)**2
    return 6371*2*math.asin(min(1,math.sqrt(h)))

D=load_snapshot()
source_geo=json.loads((HANDOFF/'data/watersheds.geojson').read_text(encoding='utf-8'))
scores={r['watershed_id']:{k:(num(v) if k not in ('watershed_id','zone_type','recharge_class','risk_class') else v) for k,v in r.items()} for r in rows('watershed_ahp_summary.csv')}
assert len(scores)==18 and len(source_geo['features'])==18
features=[]
for f in source_geo['features']:
    p=f['properties']; wid=p['watershed_id']; assert wid in scores and f['geometry']['type']=='Polygon'
    assert abs(float(p['integrated_risk_score'])-scores[wid]['integrated_risk_score'])<1e-6
    # Rounded only for browser display, not point-in-polygon calculations.
    features.append({'id':wid,'rings':[[[round(x,6),round(y,6)] for x,y,*_ in ring] for ring in f['geometry']['coordinates']]})
assert len({f['id'] for f in features})==18
well={w['station_id']:w for w in D['wells']}; lake={l['id']:l for l in D['lakes']}; plant={p['stp_id']:p for p in D['stp']['plants']}
plant_alias={'doddabele_stp_20_mld_':'BWSSB-VV-DOD-20','doddabele_stp_40_mld_':'BWSSB-VV-DOD-40'}
assets=[]
for r in rows('asset_watershed_mapping.csv'):
    a={**r,'lat':num(r['lat']),'lon':num(r['lon']),'capacity_mld':num(r['capacity_mld'])}; id=r['asset_id']; kind=r['asset_type']; assert a['watershed_id'] in scores
    a['model_id']=None; a['observation']=None; a['model_link']='unmodeled_asset'; a['coordinate_difference_km']=None
    if kind=='well' and id in well:
        w=well[id]; a.update(model_id=id,model_link='exact_station_id',observation={'value':w['latest_reading']['depth_m'],'date':w['latest_reading']['date'],'unit':'m bgl','parameter':'Groundwater depth','status':'archived manual observation'})
        a['coordinate_difference_km']=round(km((a['lat'],a['lon']),(w['lat'],w['lon'])),3)
    elif kind=='lake' and id in lake:
        l=lake[id]; o=l['latest']; a.update(model_id=id,model_link='exact_lake_id',observation={'value':o['bod_mgl'],'date':o['date'],'unit':'mg/L','parameter':'BOD','status':'archived measured sample'})
        a['coordinate_difference_km']=round(km((a['lat'],a['lon']),(l['lat'],l['lon'])),3)
    elif kind=='stp' and id in plant_alias:
        pid=plant_alias[id]; p=plant[pid]; assert p['design_capacity_mld']==a['capacity_mld']
        a.update(model_id=pid,model_link='name_capacity_crosswalk_coordinates_differ',observation={'value':p['latest']['inlet_flow_mld'],'date':p['latest']['date'],'unit':'MLD','parameter':'Reported inflow','status':'archived model input; not a current supply'})
        a['coordinate_difference_km']=round(km((a['lat'],a['lon']),(p['lat'],p['lon'])),3)
    a['polygon_contains']=any(f['properties']['watershed_id']==a['watershed_id'] and in_polygon(a['lon'],a['lat'],f['geometry']['coordinates']) for f in source_geo['features'])
    assets.append(a)
asset_by_id={a['asset_id']:a for a in assets}; assert len(asset_by_id)==51
distances=[]
for r in rows('stp_sink_distances.csv'):
    i,t=r['InputID'],r['TargetID']; assert i in asset_by_id and t in asset_by_id
    # Preserve original all-to-all distances, not only STP-to-target pairs.
    distances.append({'from':i,'to':t,'km':num(r['Distance_km']),'m':num(r['Distance_m'])})
assert len(distances)==2550
telemetry=[]
for sid,rr in D['telemetry'].items():
    last=rr[-1]; matches=[f['properties']['watershed_id'] for f in source_geo['features'] if in_polygon(last['lon'],last['lat'],f['geometry']['coordinates'])]
    telemetry.append({'id':sid,'lat':last['lat'],'lon':last['lon'],'watershed_id':matches[0] if len(matches)==1 else None,'matches':matches,'match':'computed_from_handoff_polygon' if len(matches)==1 else 'unassigned_or_ambiguous','date':last['day'],'depth_m':last['depth_m'],'anchor_hint':last['anchor_hint']})
counts={'watersheds':len(scores),'assets':len(assets),'exact':sum(a['spatial_match']=='exact_within' for a in assets),'snapped':sum(a['spatial_match']=='nearest_edge_snap' for a in assets),'linked_wells':sum(a['asset_type']=='well' and bool(a['model_id']) for a in assets),'linked_lakes':sum(a['asset_type']=='lake' and bool(a['model_id']) for a in assets),'linked_stps':sum(a['asset_type']=='stp' and bool(a['model_id']) for a in assets),'distances':len(distances),'containment_disagreements':sum(a['spatial_match']=='exact_within' and not a['polygon_contains'] for a in assets)}
data={'scores':list(scores.values()),'features':features,'assets':assets,'distances':distances,'telemetry':telemetry,'counts':counts,'source':'User-supplied GIS/AHP handoff; provenance and AHP weights not independently validated.'}
write('gis_snapshot.js','GIS_DATA',data)
farmer={'scores':data['scores'],'features':features,'assets':[{k:a[k] for k in ['asset_id','asset_name','asset_type','watershed_id','spatial_match','polygon_contains','capacity_mld','observation','model_link','coordinate_difference_km','lat','lon']} for a in assets], 'distances':[d for d in distances if asset_by_id[d['from']]['asset_type']=='stp' and asset_by_id[d['to']]['asset_type'] in ('well','lake')], 'counts':counts,'source':data['source']}
write('farmer_snapshot.js','FARMER_DATA',farmer)
print(json.dumps(counts,indent=2)); print('GIS snapshot and separate farmer snapshot generated.')
