"""Download publicly available local telemetry records through the NWDP API."""
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent
API = 'https://nwdp.nwic.gov.in/api/3/action/datastore_search'
RESOURCES = {'2018_2020':'fd55abe4-e4b6-4134-ba2c-c4101a4a561b',
             '2021_2022':'6eca0a82-4a9d-4fe9-97e5-efaeef520c7e',
             '2023_2024':'5e71786c-227c-4057-9e5c-ab561168b49d',
             '2025_1':'3f61f64b-0bd1-49f9-b9cf-d1623409fb38',
             '2025_2':'011ee100-8310-42e4-aa2d-ad04585b1e5c',
             '2026_1':'a2540dd2-6248-4a3e-95b5-d9f76f2a8c2c',
             '2026_2':'efd53393-7adf-4471-9f8c-9b7eebe3b41d'}
DISTRICTS = ['Bengaluru Urban','Bengaluru Rural','Ramanagara','Bangalore Urban','Bangalore Rural','Ramanagaram']
BOUNDS = (12.72,12.97,77.29,77.57)


def get_period(period):
    resource=RESOURCES[period]; offset=0; kept=[]; fields=None; total=None
    while True:
        q = urlencode({'resource_id':resource,'filters':json.dumps({'District':DISTRICTS,'Sub Basin':'Arkavati'}),
                       'limit':10000,'offset':offset,'sort':'_id asc'})
        with urlopen(API+'?'+q,timeout=45) as resp: result=json.load(resp)['result']
        if total is None: total=result['total']; fields=[f['id'] for f in result['fields']]
        if result['total']!=total: raise RuntimeError('Resource changed while downloading; rerun the period')
        records=result['records']
        if not records: break
        for r in records:
            try: lat,lon=float(r['Latitude']),float(r['Longitude'])
            except (ValueError,TypeError): continue
            if BOUNDS[0]<=lat<=BOUNDS[1] and BOUNDS[2]<=lon<=BOUNDS[3]: kept.append(r)
        offset+=len(records)
        if offset>=total: break
    if offset!=total: raise RuntimeError(f'Incomplete filtered API response ({offset}/{total})')
    path=ROOT/'raw'/('telemetry_'+period+'_local.csv')
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(kept)
    record={'period':period,'resource_id':resource,'districts':DISTRICTS,'sub_basin':'Arkavati','bounds':BOUNDS,
            'district_and_basin_rows':total,'local_rows':len(kept),'api':API,'file':path.name}
    path.with_suffix('.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(record,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('periods',nargs='+',choices=list(RESOURCES));a=p.parse_args()
    (ROOT/'raw').mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool: list(pool.map(get_period,a.periods))
