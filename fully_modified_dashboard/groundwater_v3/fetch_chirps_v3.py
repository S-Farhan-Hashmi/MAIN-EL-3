"""Read only a study-area window from the official monthly CHIRPS v3 COGs.

The Climate Hazards Center publishes final monthly totals in millimeters.
Each extracted pixel carries its grid center and source URL. No fallback
interpolation or artificial rainfall is used. Per-month files make retries safe.
"""
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import argparse
import sys
import time

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
if (ROOT/'.deps').is_dir():sys.path.insert(0,str(ROOT/'.deps'))
import rasterio
from rasterio.windows import Window

BASE='https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/global/cogs'
OUT=ROOT/'raw'/'chirps_v3_local'


def sample(month,stations):
    out=OUT/f'{month:%Y-%m}.csv'
    if out.exists():
        d=pd.read_csv(out,dtype={'station_id':str})
        if len(d)==len(stations) and set(d.station_id)==set(stations.station_id) and d.rainfall_mm.notna().all():return str(month.date()),'cached'
    url=f'{BASE}/chirps-v3.0.{month:%Y.%m}.cog'
    for attempt in range(2):
        try:
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_HTTP_TIMEOUT='20',GDAL_HTTP_CONNECTTIMEOUT='10',
                              GDAL_HTTP_MAX_RETRY='1',CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.cog'):
                with rasterio.open('/vsicurl/'+url) as src:
                    if src.crs.to_epsg()!=4326 or not np.isclose(src.res[0],.05) or not np.isclose(src.res[1],.05):
                        raise ValueError('Unexpected CHIRPS grid')
                    rc=[src.index(r.lon,r.lat) for r in stations.itertuples()]
                    rows,cols=zip(*rc);rmin,cmin=min(rows),min(cols)
                    w=Window(cmin,rmin,max(cols)-cmin+1,max(rows)-rmin+1)
                    a=src.read(1,window=w,masked=True)
                    records=[]
                    for station,(i,j) in zip(stations.itertuples(),rc):
                        val=a[i-rmin,j-cmin];lon,lat=src.xy(i,j)
                        if np.ma.is_masked(val) or not np.isfinite(val) or val<0:raise ValueError('Missing CHIRPS local pixel')
                        records.append(dict(station_id=station.station_id,date=month,lat=station.lat,lon=station.lon,
                                            grid_lat=lat,grid_lon=lon,rainfall_mm=float(val),source_url=url,source='CHIRPS_v3_final_monthly'))
            pd.DataFrame(records).to_csv(out,index=False)
            return str(month.date()),'ok'
        except Exception as e:
            error=str(e)
            if attempt==0:time.sleep(1)
    return str(month.date()),'error: '+error


def main():
    p=argparse.ArgumentParser();p.add_argument('--start',default='1981-01');p.add_argument('--end',default='2026-10');p.add_argument('--workers',type=int,default=4);a=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    stations=pd.read_csv(ROOT/'data/station_inventory.csv',dtype={'station_id':str})[['station_id','lat','lon']].drop_duplicates('station_id')
    months=pd.date_range(a.start,a.end,freq='MS')
    statuses=[]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures={pool.submit(sample,m,stations):m for m in months}
        for i,f in enumerate(as_completed(futures),1):
            status=f.result();statuses.append(status)
            if status[1].startswith('error') or i%20==0 or i==len(months):print(i,len(months),status,flush=True)
    pd.DataFrame(statuses,columns=['month','status']).sort_values('month').to_csv(ROOT/'data/chirps_v3_fetch_status.csv',index=False)
    frames=[pd.read_csv(p,dtype={'station_id':str},parse_dates=['date']) for p in sorted(OUT.glob('*.csv'))]
    if frames:
        d=pd.concat(frames,ignore_index=True);assert not d.duplicated(['station_id','date']).any();d.to_csv(ROOT/'data/chirps_v3_monthly.csv',index=False)
        print('Extracted',len(d),'station-months, across',d.date.nunique(),'months; from',d.date.min(),'to',d.date.max(),flush=True)
    if any(s[1].startswith('error') for s in statuses):print('Some months were unavailable; do not assume complete coverage.',flush=True)


if __name__=='__main__':main()
