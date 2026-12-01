"""Full-coverage research screening of stress pressure, not actual groundwater stress.

Recent observed depth signals take precedence; otherwise use dated antecedent
rainfall deficit, a climate proxy which cannot measure water table or abstraction.
Historical reference years are fixed before 2026, with no fitting to present results.
"""
from pathlib import Path
import json, math
import numpy as np
import pandas as pd
from shapely.geometry import shape
from pyproj import Geod

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'current_stress'
GEOD=Geod(ellps='WGS84')


def rainfall_class(p3,p6):
    if p3<=10 and p6<=10:return 'elevated'
    if p3<=25 or p6<=25:return 'watch'
    return 'no_deficit_flag'


def percentile(value,reference):
    ref=np.asarray(reference,dtype=float)
    return float(100*(np.sum(ref<value)+.5*np.sum(ref==value))/len(ref))


def build():
    observed=json.loads((OUT/'current_stress_summary.json').read_text(encoding='utf8'))
    date=pd.Timestamp(observed['as_of'])
    raw=pd.read_csv(ROOT/'data/chirps_v3_monthly.csv',parse_dates=['date'])
    raw=raw[raw.source.eq('CHIRPS_v3_final_monthly') & raw.rainfall_mm.ge(0) & raw.date.lt(date.to_period('M').start_time)]
    keys=['grid_lat','grid_lon','date']
    assert raw.groupby(keys).rainfall_mm.nunique().max()==1,'Conflicting rainfall grid values'
    grid=raw.drop_duplicates(keys).pivot(index='date',columns=['grid_lat','grid_lon'],values='rainfall_mm').sort_index()
    latest=grid.index.max()
    assert (date-(latest+pd.offsets.MonthEnd())).days<=60,'Rainfall snapshot is stale'
    expected=pd.date_range(grid.index.min(),grid.index.max(),freq='MS')
    grid=grid.reindex(expected)
    windows={n:grid.rolling(n,min_periods=n).sum() for n in (3,6)}
    refs={n:g[(g.index.year>=1991)&(g.index.year<=2020)&(g.index.month==latest.month)] for n,g in windows.items()}
    geo=json.loads((ROOT.parent/'gis_handoff/data/watersheds.geojson').read_text(encoding='utf8'))
    zones={}
    for f in geo['features']:
        wid=f['properties']['watershed_id'];c=shape(f['geometry']).centroid
        def dist(x):return GEOD.inv(c.x,c.y,x[1],x[0])[2]/1000
        eligible=[x for x in grid.columns if all(refs[n][x].notna().sum()==30 and pd.notna(windows[n].loc[latest,x]) for n in windows)]
        cell=min(eligible,key=dist);distance=dist(cell)
        assert distance<=8,'No nearby complete climatic reference for '+wid
        values={n:float(windows[n].loc[latest,cell]) for n in windows}
        pct={n:percentile(values[n],refs[n][cell]) for n in windows}
        rain_class=rainfall_class(pct[3],pct[6])
        obs=observed['zones'][wid]
        direct=obs['class']!='unknown'
        # The displayed class is conditional on the evidence method: it is not
        # an imputed depth, spatial interpolation or a probability of stress.
        cls=({'within_range':'no_deficit_flag','watch':'watch','elevated':'elevated'}[obs['class']] if direct else rain_class)
        # A non-elevated local depth reading cannot erase a large climatic deficit.
        rank={'no_deficit_flag':0,'watch':1,'elevated':2}
        if direct and rank[rain_class]>rank[cls]:
            cls=rain_class;method='rainfall_proxy_with_direct_context'
        else:method='observed_local_depth' if direct else 'rainfall_proxy'
        zones[wid]={'watershed_id':wid,'class':cls,'basis':method,'rainfall_class':rain_class,
            'observed_class':obs['class'],'uncertain_sensors':obs.get('uncertain_sites',0),'qualified_sensors':obs['screened_sites'],
            'confidence':'local observation only' if method=='observed_local_depth' else 'low — climate proxy only',
            'grid_lat':float(cell[0]),'grid_lon':float(cell[1]),'grid_distance_km':distance,
            'rainfall_3m_mm':values[3],'rainfall_6m_mm':values[6],
            'rainfall_3m_percentile':pct[3],'rainfall_6m_percentile':pct[6],
            'reference_3m_median_mm':float(refs[3][cell].median()),'reference_6m_median_mm':float(refs[6][cell].median()),
            'reference_years':30,'official_stress':'unknown'}
    summary={'as_of':observed['as_of'],'rainfall_through':str((latest+pd.offsets.MonthEnd()).date()),'reference_period':'1991–2020',
        'method':'Screen strongest stable local depth observation when available; otherwise use nearest complete CHIRPS v3 grid antecedent rainfall percentile (3 and 6 months). Elevated rainfall pressure if both percentiles <=10; watch if either <=25; otherwise no deficit flag. The stronger of observed and climatic flags is retained; no official or actual watershed stress class is inferred.',
        'limitations':'A dated, unvalidated screening index. Climate deficit alone does not measure groundwater depth, storage, demand, abstraction, recharge or stress; no deficit flag does not prove low groundwater stress. Nearest grid is a local proxy, not a polygon mean. Local sensor conditions are not extrapolated across the polygon.',
        'zones':zones,'counts':{'watersheds':len(zones),'direct_based':sum(x['basis']=='observed_local_depth' for x in zones.values()),'rainfall_based':sum(x['basis']!='observed_local_depth' for x in zones.values()),
        **{k:sum(x['class']==k for x in zones.values()) for k in ('no_deficit_flag','watch','elevated')}}}
    assert len(zones)==18
    return summary


if __name__=='__main__':
    result=build()
    (OUT/'corridor_stress_screen.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')
    pd.DataFrame(result['zones'].values()).to_csv(OUT/'corridor_stress_screen.csv',index=False)
    print(json.dumps(result['counts'],indent=2))
    for x in result['zones'].values():print(x['watershed_id'],x['class'],x['basis'],round(x['rainfall_3m_percentile'],1),round(x['rainfall_6m_percentile'],1))
