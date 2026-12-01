"""Verify user-provided public NWDP resources and fetch a separate CGWB GIS extract."""
from pathlib import Path
import hashlib
import json
from urllib.parse import urlencode
from urllib.request import Request,urlopen
import pandas as pd

ROOT=Path(__file__).resolve().parent;OUT=ROOT/'final_sources';RAW=OUT/'raw'
BOUNDS=(12.74,12.95,77.30,77.55)
LAYER='https://livingatlas.esri.in/server1/rest/services/Water/Pre_Post_Monsoon_DTWL_CGWB_2014_2024/MapServer/0'
SOURCES=[('cgwb_tel_2026_2030.csv','https://nwdp.nwic.gov.in/dataset/3782ba15-9b12-46a8-ae44-410b1f84020e/resource/b9a76d29-078e-4551-8092-e22f0e60bb45/download/gwl_tel_6_hourly_cgwb_ka_2026_2030.csv'),
         ('kgwa_2026_2030.csv','https://nwdp.nwic.gov.in/dataset/1cbc78e5-42e2-4140-a584-ec752c994955/resource/4e393536-9a75-4ae8-a246-64a2530e16a9/download/karnataka_man_gw_wl_monthly_data_2026_2030.csv')]
ACRE='https://acrenkey.com/blogs/assets/data/bengaluru-groundwater-depth-by-area-cgwb-wells'


def get(url,params=None,timeout=60):
    if params:url+='?'+urlencode(params)
    with urlopen(Request(url,headers={'User-Agent':'Groundwater research data audit/1.0'}),timeout=timeout) as r:return r.read()


def sha(b):return hashlib.sha256(b).hexdigest()


def fetch_layer():
    metadata=json.loads(get(LAYER,{'f':'json'}));(RAW/'living_atlas_layer_metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    params={'where':'1=1','geometry':f'{BOUNDS[2]},{BOUNDS[0]},{BOUNDS[3]},{BOUNDS[1]}','geometryType':'esriGeometryEnvelope','inSR':'4326',
            'spatialRel':'esriSpatialRelIntersects','outSR':'4326','outFields':'objectid,state,district,block,village,lat,long,date,dwl_mbgl,season','f':'json'}
    count=json.loads(get(LAYER+'/query',dict(params,returnCountOnly='true')))
    if 'count' not in count:raise RuntimeError(count)
    total=count['count'];rows=[];offset=0
    while offset<total:
        response=json.loads(get(LAYER+'/query',dict(params,returnGeometry='true',orderByFields='objectid ASC',resultOffset=offset,resultRecordCount=2000)))
        features=response.get('features',[])
        if not features:raise RuntimeError(f'Incomplete public ArcGIS query ({offset}/{total})')
        for f in features:
            d=dict(f['attributes']);geom=f.get('geometry',{});d['geometry_lon']=geom.get('x');d['geometry_lat']=geom.get('y');rows.append(d)
        offset+=len(features)
    out=pd.DataFrame(rows)
    if len(out)!=total or out.objectid.duplicated().any():raise RuntimeError('Unexpected ArcGIS row count or duplicated object IDs')
    out.to_csv(RAW/'living_atlas_coordinate_box_raw.csv',index=False)
    return dict(layer=LAYER,query=params,box_rows=len(out),metadata_name=metadata.get('name'),count=total)


def main():
    RAW.mkdir(parents=True,exist_ok=True);summary=[]
    for name,url in SOURCES:
        buf=get(url,timeout=90);existing=ROOT/'raw'/name;h=sha(buf);old=sha(existing.read_bytes()) if existing.exists() else None
        same=(h==old);path=existing if same else RAW/('new_snapshot_'+name)
        if not same:path.write_bytes(buf)
        info=dict(file=name,url=url,bytes=len(buf),sha256=h,existing_sha256=old,already_used_snapshot=same,local_file=str(path.relative_to(ROOT)))
        summary.append(info);print(info,flush=True)
    for suffix in ('csv','geojson'):
        url=ACRE+'.'+suffix;buf=get(url);path=RAW/('acrekey_premonsoon_wells.'+suffix);path.write_bytes(buf)
        summary.append(dict(file=path.name,url=url,bytes=len(buf),sha256=sha(buf),local_file=str(path.relative_to(ROOT))))
    a=fetch_layer();manifest=dict(user_resources=summary,atlas=a)
    (OUT/'source_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8');print(json.dumps(manifest,indent=2),flush=True)


if __name__=='__main__':main()
