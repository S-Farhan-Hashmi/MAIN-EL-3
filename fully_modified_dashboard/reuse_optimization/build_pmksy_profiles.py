"""Intersect downloaded KGIS taluk geometry with actual WorldCover class 40.
Historical administrative-area ratios are sensitivity proxies, not measured irrigation.
Run with the statewide parquet path; the clipped geometry also supports offline rebuilding.
"""
from pathlib import Path
import csv, json, sys, hashlib

P=Path(__file__).resolve().parent
ROOT=P.parent
DATA=P/'data'
SUP=DATA/'supplementary'
for deps in (ROOT.parent/'groundwater_v3'/'.deps',ROOT.parent/'tmp/reuse_geodata_deps'):
    if deps.is_dir():sys.path.insert(0,str(deps))
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import shape, mapping, box
from pyproj import Geod

def read(name):
    with (SUP/name).open(encoding='utf8',newline='') as f:return list(csv.DictReader(f))
def write(name,rows):
    with (SUP/name).open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

ag=[f for f in json.loads((ROOT/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))['features'] if f['properties']['zone_type']=='agricultural']
ratios={r['taluk']:int(r['net_irrigated_ha'])/int(r['net_sown_ha']) for r in read('pmksy_taluk_irrigation.csv')}
seasons={r['season']:r for r in read('pmksy_field_seasons.csv')}
fallback=sum(int(r['net_irrigated_ha']) for r in read('pmksy_taluk_irrigation.csv'))/sum(int(r['net_sown_ha']) for r in read('pmksy_taluk_irrigation.csv'))
annual=int(seasons['Annual']['irrigated_ha'])/int(seasons['Annual']['gross_field_cropped_ha'])
peak=int(seasons['Kharif']['gross_field_cropped_ha'])
seasonal={s:int(seasons[s]['irrigated_ha'])/peak for s in ('Kharif','Rabi','Summer')}
clipped=SUP/'kgis_taluks_corridor.geojson'
with rasterio.open(DATA/'esa_worldcover_2021_corridor.tif') as src:
    tr=src.transform; crop=src.read(1)==40
    if len(sys.argv)>1:
        import geopandas as gpd
        path=Path(sys.argv[1]); df=gpd.read_parquet(path).to_crs(4326)
        roi=box(*src.bounds)
        f=[]
        for _,r in df[df.intersects(roi)].iterrows():
            geom=r.geometry.intersection(roi)
            if geom.is_empty:continue
            assert geom.is_valid
            f.append({'type':'Feature','geometry':mapping(geom),'properties':{'taluk':r.KGISTalukN,'kgis_taluk_code':str(r.KGISTalukC),'district_code':str(r.KGISDistri),'lgd_taluk_code':str(r.LGD_TalukC)}})
        clipped.write_text(json.dumps({'type':'FeatureCollection','features':f},separators=(',',':')),encoding='utf8')
        (SUP/'kgis_boundary_provenance.json').write_text(json.dumps({'source':'https://data.source.coop/krishnaglodha/ksrsac-gis/main/Taluk.parquet','publisher':'Source Cooperative mirror of Karnataka GIS taluk geometry; not an official direct delivery','statewide_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'source_crs':'EPSG:32643','output_crs':'EPSG:4326','clipping':'WorldCover raster bounds; original geometry not simplified','retrieved':'2026-11-28'},indent=2),encoding='utf8')
    features=json.loads(clipped.read_text(encoding='utf8'))['features']
    g=Geod(ellps='WGS84')
    area=np.array([abs(g.polygon_area_perimeter([tr.c,tr.c+tr.a,tr.c+tr.a,tr.c],[y,y,y+tr.e,y+tr.e])[0])/10000 for y in tr.f+np.arange(src.height)*tr.e])
    measure=lambda mask:float(np.dot(mask.sum(axis=1),area))
    taluk_masks={f['properties']['taluk']:geometry_mask([f['geometry']],crop.shape,tr,invert=True) for f in features}
    rows=[]; profile={}; summaries=[]
    for f in ag:
        wid=f['properties']['watershed_id']
        mask=crop&geometry_mask([f['geometry']],crop.shape,tr,invert=True)
        total=measure(mask); seen=np.zeros(crop.shape,dtype=bool); weighted=known=0.0
        for name,tmask in sorted(taluk_masks.items()):
            part=mask&tmask; ha=measure(part)
            assert not (part&seen).any(),f'Overlapping taluk pixel in {wid}'
            seen|=part
            if ha==0:continue
            matched=name in ratios
            fraction=ratios.get(name,fallback)
            known+=ha if matched else 0
            weighted+=ha*fraction
            rows.append(dict(watershed_id=wid,taluk=name,cropland_ha=round(ha,6),share_of_cropland=ha/total,irrigation_share_proxy=fraction,proxy_source='2016 matching taluk net ratio' if matched else '2016 district fallback; no same-name historical taluk'))
        unknown=measure(mask&~seen)
        if unknown>0:
            weighted+=unknown*fallback
            rows.append(dict(watershed_id=wid,taluk='Uncovered boundary',cropland_ha=round(unknown,6),share_of_cropland=unknown/total,irrigation_share_proxy=fallback,proxy_source='2016 district fallback; no boundary match'))
        assert abs(sum(r['share_of_cropland'] for r in rows if r['watershed_id']==wid)-1)<1e-8
        profile[wid]=weighted/total
        summaries.append(dict(watershed_id=wid,cropland_ha=round(total,6),matched_taluk_fraction=known/total,fallback_fraction=1-known/total,irrigation_share_proxy=weighted/total))
    write('pmksy_cropland_taluk_overlay.csv',rows)
    write('pmksy_watershed_proxies.csv',summaries)
    result={'annual_field_share':annual,'seasonal_field_shares':seasonal,'taluk_share_by_watershed':profile,'district_fallback_share':fallback,'watershed_summary':summaries,'overlay':rows,'historical_effective_rain_fraction':.30,'season_month_mapping':{'Kharif':[6,7,8,9,10],'Rabi':[11,12,1,2],'Summer':[3,4,5]},'source':'PMKSY Ramanagara District Irrigation Plan 2016, PDF pages 45, 47, 50; rainfall assumption 30%; KGIS boundary mirror. Seasonal mapping is an illustrative assumption. All-crop ratios include horticulture; field shares exclude separately reported horticulture and mulberry. Seasonal shares use peak Kharif field area denominator.'}
    (SUP/'pmksy_profiles.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(summaries,indent=2))
