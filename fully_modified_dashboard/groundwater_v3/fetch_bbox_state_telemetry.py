"""Retrieve state telemetry in candidate districts and retain exact bbox rows.

Uses the public datastore API's documented district filter for economical
retrieval; no station-name or sub-basin filter. The statewide CSV datasets for
CGWB and KGWA manual readings are filtered locally and independently.
"""
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
import json
import csv
from fetch_telemetry import ROOT,API,RESOURCES,DISTRICTS

OUT=ROOT/'bbox_audit'/'state_telemetry_raw'
BOUNDS=(12.74,12.95,77.30,77.55)


def fetch(period):
    offset=0;kept=[];total=None;fields=None;rid=RESOURCES[period]
    while True:
        q=urlencode({'resource_id':rid,'filters':json.dumps({'District':DISTRICTS}),'limit':10000,'offset':offset,'sort':'_id asc'})
        with urlopen(API+'?'+q,timeout=45) as response:r=json.load(response)['result']
        if total is None:total=r['total'];fields=[x['id'] for x in r['fields']]
        if total!=r['total']:raise RuntimeError('Resource changed during retrieval; rerun this period')
        for row in r['records']:
            try:lat,lon=float(row['Latitude']),float(row['Longitude'])
            except (ValueError,TypeError):continue
            if BOUNDS[0]<=lat<=BOUNDS[1] and BOUNDS[2]<=lon<=BOUNDS[3]:kept.append(row)
        offset+=len(r['records'])
        if offset>=total:break
        if not r['records']:raise RuntimeError('Incomplete filtered response')
    path=OUT/f'state_telemetry_{period}.csv'
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(kept)
    a=dict(period=period,resource_id=rid,district_filter=DISTRICTS,box=BOUNDS,district_rows=total,box_rows=len(kept))
    path.with_suffix('.json').write_text(json.dumps(a,indent=2),encoding='utf-8');print(a,flush=True)


if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as e:list(e.map(fetch,RESOURCES))
