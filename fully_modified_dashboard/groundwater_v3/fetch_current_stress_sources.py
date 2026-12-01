"""Acquire public groundwater records for the actual 18 watershed bounding box.

The public NWDP datastore is queried by coordinate bounds. No station-name filter,
credentials or access-control bypass is used. Full-precision polygon containment
is checked separately during evidence construction.
"""
from pathlib import Path
import csv, json, hashlib, time
from datetime import datetime, timezone
import requests

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'current_stress'/'raw'
API='https://nwdp.nwic.gov.in/api/3/action/'
RESOURCES={
    'kgwa_normalized_2021_2025':'f6178453-cbc0-4005-98b3-8408e6dfc19a',
    'kgwa_normalized_2026':'97fc90ea-7275-436d-8202-cfcfe089c7f8',
    'kgwa_legacy_state_2026_1':'a2540dd2-6248-4a3e-95b5-d9f76f2a8c2c',
    'kgwa_legacy_state_2026_2':'efd53393-7adf-4471-9f8c-9b7eebe3b41d',
    'cgwb_2026':'b9a76d29-078e-4551-8092-e22f0e60bb45',
    'kgwa_manual_2026':'4e393536-9a75-4ae8-a246-64a2530e16a9',
    'cgwb_manual_quarterly_2026':'84bb8743-79e9-4856-95ee-b79c96126fcf',
}
GEO=json.loads((ROOT.parent/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))
points=[p for f in GEO['features'] for ring in f['geometry']['coordinates'] for p in ring]
BOUNDS=(min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points))
DISTRICTS=['Bengaluru Urban','Bengaluru Rural','Ramanagara','Bangalore Urban','Bangalore Rural','Ramanagaram','Bengaluru South','Bangalore','Tumakuru']

def action(name,params):
    r=requests.get(API+name,params=params,timeout=75)
    r.raise_for_status()
    result=r.json()
    if not result.get('success'): raise RuntimeError('Public API returned unsuccessful response')
    return result['result']

def inside(row):
    try: lat,lon=float(row['Latitude']),float(row['Longitude'])
    except (ValueError,TypeError,KeyError):return False
    return BOUNDS[0]<=lon<=BOUNDS[2] and BOUNDS[1]<=lat<=BOUNDS[3]

def sql_where():
    # Stored fields are text and Karnataka coordinate values use positive two-digit
    # decimal notation. Query a slightly expanded rectangle then check numeric bounds.
    return '"Latitude" BETWEEN \'12.70\' AND \'12.99\' AND "Longitude" BETWEEN \'77.27\' AND \'77.59\''

def fetch(name,rid):
    fields=action('datastore_search',{'resource_id':rid,'limit':0})
    resource_total=fields['total']
    columns=[f['id'] for f in fields['fields']]
    rows=[]; method='coordinate_range_sql'; page=10000
    if resource_total:
        q=f'SELECT count(*) as n FROM "{rid}" WHERE {sql_where()}'
        try:
            total=int(action('datastore_search_sql',{'sql':q})['records'][0]['n'])
        except (requests.HTTPError,RuntimeError,KeyError,ValueError,IndexError) as e:
            print(name,'coordinate SQL unavailable; using documented district filters',type(e).__name__,flush=True)
            method='district_filter_then_exact_bbox'
            total=None
        if method=='coordinate_range_sql':
            offset=0
            while offset<total:
                q=f'SELECT * FROM "{rid}" WHERE {sql_where()} ORDER BY "_id" ASC LIMIT {page} OFFSET {offset}'
                result=action('datastore_search_sql',{'sql':q})['records']
                if not result:raise RuntimeError('Incomplete coordinate result')
                rows.extend(x for x in result if inside(x))
                offset+=len(result)
            scanned=offset
        else:
            offset=0;previous_total=None
            while True:
                result=action('datastore_search',{'resource_id':rid,'filters':json.dumps({'District':DISTRICTS}),'limit':page,'offset':offset,'sort':'_id asc'})
                total=result['total']
                if previous_total is not None and total!=previous_total:raise RuntimeError('Dataset changed mid-download; rerun resource')
                previous_total=total
                rows.extend(x for x in result['records'] if inside(x))
                offset+=len(result['records'])
                if offset>=total:break
                if not result['records']:raise RuntimeError('Incomplete district response')
            scanned=offset
    else: scanned=0
    path=OUT/(name+'.csv')
    with path.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns,extrasaction='ignore');w.writeheader();w.writerows(rows)
    meta=dict(resource_id=rid,source_url='https://nwdp.nwic.gov.in/dataset/resource/'+rid,
              retrieved_utc=datetime.now(timezone.utc).isoformat(),statewide_rows=resource_total,
              selection_method=method,queried_rows=scanned,local_rows=len(rows),bbox=BOUNDS,
              sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    path.with_suffix('.json').write_text(json.dumps(meta,indent=2),encoding='utf8')
    print(name,meta['local_rows'],'local rows; source',resource_total,'statewide',flush=True)

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('sources',nargs='+',choices=RESOURCES)
    args=p.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    for name in args.sources:
        fetch(name,RESOURCES[name])
