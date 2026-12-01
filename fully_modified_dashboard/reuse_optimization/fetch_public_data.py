"""Fetch only public corridor data. Run with rasterio, requests and numpy installed.
The 3-degree WorldCover tile is window-read; only the local cutout is stored.
"""
from pathlib import Path
import json, sys, hashlib, time
ROOT=Path(__file__).resolve().parents[1]
WORK=Path(__file__).resolve().parent/'data'
WORK.mkdir(parents=True,exist_ok=True)
deps=ROOT.parent/'groundwater_v3'/'.deps'
if deps.is_dir():sys.path.insert(0,str(deps))
import rasterio
from rasterio.windows import from_bounds, Window
from rasterio.env import Env
import requests
URL='https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N12E075_Map.tif'
geo=json.loads((ROOT/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf-8'))
ag=[f for f in geo['features'] if f['properties']['zone_type']=='agricultural']
coords=[p for f in ag for ring in f['geometry']['coordinates'] for p in ring]
west,south,east,north=min(p[0] for p in coords),min(p[1] for p in coords),max(p[0] for p in coords),max(p[1] for p in coords)
out=WORK/'esa_worldcover_2021_corridor.tif'
if not out.exists():
    print('Reading official ESA WorldCover COG window',flush=True)
    with Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif',GDAL_HTTP_CONNECTTIMEOUT='25',GDAL_HTTP_TIMEOUT='120'):
        with rasterio.open(URL) as src:
            raw=from_bounds(west-.001,south-.001,east+.001,north+.001,src.transform)
            import math
            col,row=math.floor(raw.col_off),math.floor(raw.row_off)
            window=Window(col,row,math.ceil(raw.col_off+raw.width)-col,math.ceil(raw.row_off+raw.height)-row)
            data=src.read(1,window=window); profile=src.profile.copy()
            profile.update(height=data.shape[0],width=data.shape[1],transform=src.window_transform(window),driver='GTiff',compress='deflate',tiled=True,blockxsize=256,blockysize=256,nodata=0)
            with rasterio.open(out,'w',**profile) as dst:
                dst.write(data,1); dst.update_tags(source_url=URL,source_year=2021,source_class='ESA WorldCover v200 10m')
    print('Saved local raster cutout:',out.stat().st_size,flush=True)
else: print('Using existing cutout',flush=True)

session=requests.Session()
session.headers['User-Agent']='WaterIntelligenceResearch/1.0 (public-data collection)'

# Public government/official crop source. Do not collect parcel owners or individual farmer data.
pdf_url='https://www.nabard.org/auth/writereaddata/tender/pub_1301250418341330.pdf'
pdf=WORK/'nabard_ramanagara_plp.pdf'
if not pdf.exists():
    try:
        r=session.get(pdf_url,timeout=50); r.raise_for_status()
        if r.content[:4]!=b'%PDF':raise ValueError('Not a PDF')
        pdf.write_bytes(r.content);print('NABARD district planning report downloaded',flush=True)
    except Exception as exc:print('NABARD download unavailable:',type(exc).__name__,str(exc)[:150],flush=True)

# ERA5-derived historical reference evapotranspiration; data sampled at each watershed centroid.
# Uses only public geographic coordinates from the supplied polygon; no user/private data.
from shapely.geometry import shape
climate=WORK/'era5_et0_daily_2021_2025.json'
if not climate.exists():
    centers=[(f['properties']['watershed_id'],shape(f['geometry']).centroid.y,shape(f['geometry']).centroid.x) for f in ag]
    records=[]
    for id,lat,lon in centers:
        try:
            params={'latitude':round(lat,5),'longitude':round(lon,5),'start_date':'2021-01-01','end_date':'2025-12-31','daily':'et0_fao_evapotranspiration','timezone':'Asia/Kolkata','models':'era5'}
            r=session.get('https://archive-api.open-meteo.com/v1/archive',params=params,timeout=60);r.raise_for_status(); d=r.json()
            assert len(d['daily']['time'])==1826 and len(d['daily']['et0_fao_evapotranspiration'])==1826
            assert all(v is not None and v>=0 for v in d['daily']['et0_fao_evapotranspiration']), 'ET0 response contains missing or invalid values'
            records.append({'watershed_id':id,'query_lat':lat,'query_lon':lon,'source_url':r.url,'response':d})
            print('ET0',id,len(d['daily']['time']),flush=True)
        except Exception as exc:print('ET0 unavailable for',id,type(exc).__name__,str(exc)[:150],flush=True)
    if len(records)==len(ag):climate.write_text(json.dumps(records,separators=(',',':')),encoding='utf-8')
    elif records:(WORK/'era5_et0_daily_partial.json').write_text(json.dumps(records,separators=(',',':')),encoding='utf-8')

manifest={p.name:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in WORK.iterdir() if p.is_file() and p.name!='download_manifest.json'}
(WORK/'download_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
