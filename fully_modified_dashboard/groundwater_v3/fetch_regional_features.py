"""Read published CHIRPS, DEM and land-cover raster windows for the training buffer.

Only region pixels are downloaded. Each rainfall month is cached separately;
outputs retain coordinates, source and dates. No missing rainfall is invented.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse, json, time
import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds
import requests
from pyproj import Transformer

ROOT=Path(__file__).resolve().parent;OUT=ROOT/'regional_v4'; CACHE=OUT/'rain_cache'; BOUNDS=(77.02,12.4,77.88,13.25)
CHIRPS='https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/global/cogs/chirps-v3.0.{year}.{month:02d}.cog'
WORLD='https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N12E075_Map.tif'
DEM='https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{lat:02d}_00_E077_00_DEM/Copernicus_DSM_COG_10_N{lat:02d}_00_E077_00_DEM.tif'

def env():return rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',GDAL_HTTP_TIMEOUT='22',GDAL_HTTP_CONNECTTIMEOUT='8',GDAL_HTTP_MAX_RETRY='1',CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.cog,.tif')

def rain_month(m):
    path=CACHE/f'{m:%Y-%m}.csv'
    if path.exists():return m,'cached'
    u=CHIRPS.format(year=m.year,month=m.month)
    for attempt in range(2):
        try:
            with env(), rasterio.open('/vsicurl/'+u) as ds:
                if ds.crs.to_epsg()!=4326 or not np.isclose(ds.res[0],.05):raise ValueError('Unexpected CHIRPS grid')
                w=from_bounds(*BOUNDS,ds.transform).round_offsets().round_lengths();a=ds.read(1,window=w,masked=True); tr=ds.window_transform(w)
                rows=[]
                for i in range(a.shape[0]):
                    for j in range(a.shape[1]):
                        v=a[i,j]
                        if np.ma.is_masked(v) or not np.isfinite(v) or v<0:continue
                        lon,lat=tr*(j+.5,i+.5);rows.append((str(m.date()),round(lat,6),round(lon,6),float(v)))
                if len(rows)<a.size*.95:raise ValueError('Incomplete rainfall window')
            pd.DataFrame(rows,columns=['date','grid_lat','grid_lon','rainfall_mm']).to_csv(path,index=False);return m,'ok'
        except Exception as e:err=str(e)
    return m,'error: '+err

def read_region(url,name,bounds):
    # Extract native pixels for accurate station neighbourhood features later.
    p=OUT/name
    if p.exists():return
    with env(),rasterio.open('/vsicurl/'+url) as src:
        w=from_bounds(*bounds,src.transform).round_offsets().round_lengths();a=src.read(1,window=w,masked=True)
        profile=src.profile.copy();profile.update(driver='GTiff',width=a.shape[1],height=a.shape[0],transform=src.window_transform(w),compress='deflate',tiled=True)
        with rasterio.open(p,'w',**profile) as dst:dst.write(a.filled(src.nodata if src.nodata is not None else 0),1)

def soil(prop):
    url='https://maps.isric.org/mapserv';p=OUT/f'soil_{prop}_5_15cm.tif'
    tr=Transformer.from_crs('EPSG:4326','ESRI:54052',always_xy=True);corners=[tr.transform(x,y) for x in (BOUNDS[0],BOUNDS[2]) for y in (BOUNDS[1],BOUNDS[3])];xs,ys=zip(*corners);crs='http://www.opengis.net/def/crs/EPSG/0/152160'
    params=[('map',f'/map/{prop}.map'),('SERVICE','WCS'),('VERSION','2.0.1'),('REQUEST','GetCoverage'),('COVERAGEID',f'{prop}_5-15cm_mean'),('FORMAT','GEOTIFF_INT16'),('SUBSET',f'X({int(min(xs)-750)},{int(max(xs)+750)})'),('SUBSET',f'Y({int(min(ys)-750)},{int(max(ys)+750)})'),('SUBSETTINGCRS',crs),('OUTPUTCRS',crs)]
    res=requests.get(url,params=params,timeout=30);res.raise_for_status()
    with rasterio.MemoryFile(res.content) as m, m.open() as d:
        if d.crs is None or d.width<50 or d.height<50:raise ValueError('Unexpected soil grid')
    p.write_bytes(res.content);print(p.name,'ok',flush=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--start',default='2005-01');ap.add_argument('--end',default='2026-10');ap.add_argument('--workers',type=int,default=12);ap.add_argument('--terrain-only',action='store_true');ap.add_argument('--soil-only',action='store_true');a=ap.parse_args();OUT.mkdir(exist_ok=True);CACHE.mkdir(exist_ok=True)
    if a.soil_only:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for f in as_completed([pool.submit(soil,p) for p in ('clay','sand')]):
                try:f.result()
                except Exception as e:print('Soil fetch failed:',e,flush=True)
        return
    if a.terrain_only:
        for url,name,b in [(WORLD,'worldcover_2021.tif',BOUNDS),(DEM.format(lat=12),'dem_n12.tif',(BOUNDS[0],BOUNDS[1],BOUNDS[2],13)),(DEM.format(lat=13),'dem_n13.tif',(BOUNDS[0],13,BOUNDS[2],BOUNDS[3]))]:
            try:read_region(url,name,b);print(name,'ok',flush=True)
            except Exception as e:print(name,'failed',str(e),flush=True)
        return
    months=pd.date_range(a.start,a.end,freq='MS');results=[]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for i,f in enumerate(as_completed([pool.submit(rain_month,m) for m in months]),1):
            m,s=f.result();results.append((m,s));
            if i%20==0 or s.startswith('error') or i==len(months):print(i,len(months),m.date(),s,flush=True)
    pd.DataFrame(results,columns=['date','status']).sort_values('date').to_csv(OUT/'rain_fetch_audit.csv',index=False)
    files=sorted(CACHE.glob('*.csv'));d=pd.concat([pd.read_csv(f) for f in files],ignore_index=True);d.to_csv(OUT/'regional_chirps_monthly.csv',index=False);print('Rainfall',len(d),'pixel-months,',d.date.nunique(),'months',flush=True)

if __name__=='__main__':main()
