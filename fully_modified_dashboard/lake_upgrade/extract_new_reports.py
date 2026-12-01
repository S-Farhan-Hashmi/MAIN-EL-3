"""Reuse the audited PDF parser; preserve old V3 artifacts unchanged."""
import csv, sys, re, hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parent
V3=ROOT.parent/'lake_v3'
sys.path.insert(0,str(V3))
import prepare_measured_data as p
import pdfplumber

def august_layout(path):
    """August 2023 is a borderless PDF, not extract_tables-compatible.

    Columns verified visually against first-page headers and repeated positions.
    Only rows anchored by numeric station code + printed Aug are accepted.
    """
    rows=[]
    with pdfplumber.open(path) as doc:
        for page_no,page in enumerate(doc.pages,1):
            if abs(page.width-841.92)>.5:raise ValueError('August layout width changed')
            w=page.extract_words();anchors=[x for x in w if re.fullmatch(r'\d{4}Aug',x['text'],re.I) and x['x0']<40]
            if not anchors:raise ValueError('August page lacks station anchors')
            for i,a in enumerate(anchors):
                y=a['top'];lower=(anchors[i-1]['top']+y)/2 if i else y-13;upper=(y+anchors[i+1]['top'])/2 if i+1<len(anchors) else y+13
                def words(lo,hi,yrange=3):return ' '.join(x['text'] for x in w if lo<=x['x0']<hi and abs(x['top']-y)<=yrange).strip()
                name=' '.join(x['text'] for x in w if 60<=x['x0']<149 and lower<=x['top']<upper)
                record=dict(date='2023-08-01',source_pdf=path.name,page=page_no,table_row=i+1,station_code=a['text'][:-3],lake_name=name,lat_raw='',lon_raw='',sampling_month_raw='Aug',month_basis='reported_month',use_class=words(150,200,7))
                for k,(lo,hi) in {'do_mgl':(203,233),'ph':(234,249),'conductivity':(250,276),'bod_mgl':(277,298),'nitrate_n':(299,323),'cod_mgl':(549,570)}.items():
                    value=words(lo,hi);record[k+'_raw']=value;record[k]=p.num(value)
                record['temperature_c_raw']='';record['temperature_c']=None
                if name and record['bod_mgl'] is not None:rows.append(record)
    return rows

def main():
    p.ROOT=ROOT
    rows,audit=p.raw_rows()
    august=ROOT/'raw_reports/KSPCB_Bengaluru_Lakes_2023-08.pdf'
    if august.exists() and not any(r['date']=='2023-08-01' for r in rows):
        aug=august_layout(august);rows+=aug
        for x in audit:
            if x['month']=='2023-08':x.update(raw_rows=len(aug),headers_matched=0,error='Borderless station-code positional extraction; verified header positions and date.')
    p.write(ROOT/'new_reports_extracted.csv',rows)
    p.write(ROOT/'new_reports_extraction_audit.csv',audit)
    print('Extracted',len(rows),'rows')

if __name__=='__main__':main()
