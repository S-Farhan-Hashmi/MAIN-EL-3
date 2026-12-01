"""Assemble Byramangala *station-specific* historical evidence.

Do not merge the CPCB tank station with dam outlet chart estimates or academic
samples. Only the exact CPCB observations are exported as candidate model rows.
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from PIL import Image

ROOT=Path(__file__).resolve().parent
EXT=ROOT.parent/'external'
STATION='BYRAMANGALA TANK'
KEY=['Station','Agency','Latitude','Longitude','Data Acquisition Time']
BIO_COLS={'Biochemical Oxygen Demand (mg/L)':'bod_mgl','Chemical Oxygen Demand (mg/L)':'cod_mgl'}
CHEM_COLS={'Dissolved oxygen (mg/L)':'do_mgl','Potential of Hydrogen (pH)':'ph',
           'Nitrate N (mgN/L)':'nitrate_n','Amonia N (mgN/L)':'ammonia_n','Total Dissolved Solids (mg/L)':'tds_mgl'}
PHYS_COLS={'Electric Conductivity (μS/cm)':'conductivity_us_cm','Temperature (ºC)':'temperature_c','Turbidity (NTU)':'turbidity_ntu'}


def load(files,columns,prefix):
    frames=[]
    for f in files:
        d=pd.read_csv(f)
        d=d[d.Station.eq(STATION)].copy()
        d=d[KEY+list(columns)].rename(columns=columns)
        d[prefix+'_source_file']=f.name
        for c in columns.values():d[c]=pd.to_numeric(d[c],errors='coerce')
        frames.append(d)
    data=pd.concat(frames,ignore_index=True)
    assert not data.duplicated(KEY).any()
    return data


def exact_station_data():
    bio=load([EXT/'cpcb_ka_historical.csv',EXT/'cpcb_ka_2021_2025.csv'],BIO_COLS,'bod')
    chem=load([ROOT/'chemical_historical.csv',ROOT/'chemical_2021.csv'],CHEM_COLS,'chem')
    phys=load([ROOT/'physical_historical.csv',ROOT/'physical_2021.csv'],PHYS_COLS,'phys')
    # Exact station, agency, reported coordinates and acquisition timestamp only.
    d=bio.merge(chem,on=KEY,how='left',validate='one_to_one').merge(phys,on=KEY,how='left',validate='one_to_one')
    d['sample_datetime']=pd.to_datetime(d['Data Acquisition Time'],format='%d-%m-%Y %H:%M',errors='raise')
    d['date']=d.sample_datetime.dt.to_period('M').dt.to_timestamp()
    d['lake_id']='byramangalatank_cpcb'
    d['source']='CPCB_NWDP_measured_station'
    d['spatial_unit']='CPCB_named_tank_monitoring_station'
    d=d.rename(columns={'Latitude':'lat','Longitude':'lon'})
    d=d.sort_values('date').reset_index(drop=True)
    assert not d.duplicated(['lake_id','date']).any()
    d.to_csv(ROOT/'cpcb_byramangala_station_all_samples.csv',index=False)
    ready=d[d.bod_mgl.gt(0)].copy()
    ready['log_bod_mgl']=np.log10(ready.bod_mgl)
    for raw,name in [('cod_mgl','log_cod_mgl'),('nitrate_n','log_nitrate_n'),('conductivity_us_cm','log_conductivity')]:
        ready[name]=np.log10(ready[raw].where(ready[raw]>0))
    ready.to_csv(ROOT/'cpcb_byramangala_model_ready.csv',index=False)
    return d,ready


def chart_estimates():
    """Digitize colored bar heights using chart axes. Estimates, not raw records."""
    img=np.array(Image.open(ROOT/'mappingmalnad_bod_2020_24.jpg').convert('RGB'),dtype=float)
    assert img.shape[:2]==(1304,2100), 'Chart dimensions changed; re-calibrate'
    xs=[129,153,177,201,225]
    colors=np.array([img[1140,x] for x in xs])
    scale=(1158-182)/90
    absent={(2020,3),(2021,5),(2021,12)}
    obs=[]
    for month in range(1,13):
        for offset,year in enumerate(range(2020,2025)):
            x=round(xs[offset]+(month-1)*156.4)
            vals=img[180:1157,x-3:x+4]
            dist=np.linalg.norm(vals-colors[offset],axis=2)
            good=(dist<38).sum(axis=1)>=5
            run=np.convolve(good.astype(int),np.ones(5,dtype=int),mode='valid')
            tops=np.flatnonzero(run==5)
            bod=None if (year,month) in absent or not len(tops) else round((1158-(int(tops[0])+180))/scale,1)
            obs.append({'month':f'{year}-{month:02d}','station_id':'byramangala_dam_outlet_chart',
                        'station_description':'Byramangala Dam overflow (river outlet)',
                        'estimated_bod_mgl':bod,'value_status':'missing_in_chart' if bod is None else 'chart_digitized_approximate',
                        'use_for_training':False,'source_url':'https://mappingmalnad.com/state-of-vrishabhavathi-river/',
                        'method':'colored bar height; raster chart axis calibration'})
    d=pd.DataFrame(obs).sort_values('month')
    assert d.estimated_bod_mgl.notna().sum()==57
    d.to_csv(ROOT/'mappingmalnad_outlet_bod_approximate.csv',index=False)
    return d


def profile_samples():
    # Published measured lake/channel entries from Tables 1 and 2 only. Article
    # mentions March and June but gives no confirmed sample year or phase dates.
    data=[{'phase':'1','sample_type':'lake','bod_mgl':108.,'cod_mgl':1024.,'do_reported':'Absent','nitrate_reported_mgl':39.,'ph':7.6},
          {'phase':'1','sample_type':'channel','bod_mgl':91.7,'cod_mgl':992.,'do_reported':'Absent','nitrate_reported_mgl':85.,'ph':7.9},
          {'phase':'2','sample_type':'lake','bod_mgl':112.2,'cod_mgl':1008.,'do_reported':'Absent','nitrate_reported_mgl':41.,'ph':7.6},
          {'phase':'2','sample_type':'channel','bod_mgl':108.,'cod_mgl':976.,'do_reported':'Absent','nitrate_reported_mgl':87.,'ph':7.9}]
    for row in data:
        row.update(publication_year=2024,sample_year=None,sample_month=None,source_table='Table '+row['phase'],
                   source_doi='10.53555/AJBR.v27i4S.7554',use_for_monthly_training=False,
                   reason='phase dates and sampling coordinates not given; separate evidence; COD inconsistencies in summary Table 4')
    pd.DataFrame(data).to_csv(ROOT/'academic_lake_channel_reference_2024.csv',index=False)


def main():
    allrows,ready=exact_station_data(); chart=chart_estimates();profile_samples()
    overlap=ready.assign(month=ready.date.dt.strftime('%Y-%m')).merge(chart[['month','estimated_bod_mgl']],on='month')
    overlap=overlap.dropna(subset=['estimated_bod_mgl'])
    overlap['difference_mgl']=overlap.bod_mgl-overlap.estimated_bod_mgl
    overlap[['month','bod_mgl','estimated_bod_mgl','difference_mgl']].to_csv(ROOT/'chart_station_overlap_review.csv',index=False)
    audit={'station':STATION,'reported_coordinates':[float(allrows.lat.iloc[0]),float(allrows.lon.iloc[0])],
           'sample_records':len(allrows),'measured_bod_records':len(ready),'missing_bod_records':int(allrows.bod_mgl.isna().sum()),
           'first_sample':str(allrows.sample_datetime.min()),'last_sample':str(allrows.sample_datetime.max()),
           'measured_bod_with_do':int(ready.do_mgl.notna().sum()),'measured_bod_with_ph':int(ready.ph.notna().sum()),
           'measured_bod_with_conductivity':int(ready.conductivity_us_cm.notna().sum()),
           'measured_bod_with_cod':int(ready.cod_mgl.notna().sum()),'chart_estimates':int(chart.estimated_bod_mgl.notna().sum()),
           'chart_missing_months':int(chart.estimated_bod_mgl.isna().sum()),'overlap_comparable_months':len(overlap),
           'overlap_abs_difference_gt_2_mgl':int(overlap.difference_mgl.abs().gt(2).sum()),
           'notes':['No station identity claim between CPCB tank point and dam outlet chart; not merged.',
                    'The chart is approximate; excluded from training until source table and matching station are verified.',
                    'Academic measurements are reference evidence only, not dated monthly series.']}
    (ROOT/'data_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    print(json.dumps(audit,indent=2));print(chart.pivot(index='month',columns='station_id',values='estimated_bod_mgl').to_string())


if __name__=='__main__':main()
