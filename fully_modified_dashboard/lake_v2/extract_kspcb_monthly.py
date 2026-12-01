"""Extract measured monthly KSPCB lake chemistry from the newly located PDFs.

Run with pdfplumber. Retain station name/code, file and page, raw BOD, match
method and rejection reason. Do not invent coordinates or impute target BOD.
"""
from pathlib import Path
import csv
import math
import re
from collections import defaultdict
from difflib import SequenceMatcher
import pdfplumber

ROOT = Path(__file__).resolve().parent
CORRIDOR = {'kengeritank','nayandanahallitank','herohallitank','anchepalyalake',
            'kachohallilake','machohallilake','chinnakurchikere','hosakerehallilake',
            'gubbalallake','sompuralake','ullalulake'}
FIELDS = {'bod_mgl':'bod','cod_mgl':'cod','do_mgl':'dissolvedo2','ph':'ph',
          'nitrate_n':'nitraten','temperature_c':'temperature','conductivity':'conductivity'}
MONTHS = ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']


def key(x):
    return re.sub('[^a-z0-9]','',str(x or '').lower())


def tidy(x):
    return re.sub(r'\s+',' ',str(x or '')).strip()


def num(x):
    s=tidy(x).replace(',','')
    # Reported BDL/NA/garbled values remain missing, not measured zero.
    if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?',s):
        return None
    return float(s)


def distance(a,b):
    x=(a[0]-b[0])*111.32
    y=(a[1]-b[1])*111.32*math.cos(math.radians(b[0]))
    return math.hypot(x,y)


def write(path, rows):
    path.parent.mkdir(exist_ok=True,parents=True)
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(rows)


def read_refs():
    refs={}
    for f in [ROOT/'inputs/lake_clean_train.csv',ROOT/'inputs/lake_clean_test.csv']:
        for r in csv.DictReader(f.open(encoding='utf-8')):
            lid=r['lake_id']; coords=(float(r['lat']),float(r['lon']))
            if lid in refs and distance(refs[lid],coords)>.25:
                raise ValueError(f'Existing coordinate ambiguity for {lid}; review first')
            refs[lid]=coords
    return refs


def header_map(row):
    h=[key(x) for x in row]
    if not any(x.startswith('nameofmonitoringlocation') for x in h) or not any(x.startswith('bodmgl') for x in h):
        return None
    prefixes={'station_code':'stncode','sample_month':'sampling','lake_name':'nameofmonitoringlocation',
              'lat':'latitude','lon':'longitude','use_class':'usebasedclass',**FIELDS}
    return {k:next((i for i,x in enumerate(h) if x.startswith(v)),None) for k,v in prefixes.items()}


def extract_all():
    rows=[]; summary=[]
    for file in sorted((ROOT/'monthly_reports').glob('KSPCB_Bengaluru_Lakes_*.pdf')):
        period=file.stem[-7:]; expected_month=MONTHS[int(period[-2:])-1]
        count0=len(rows); header=None; ncols=None
        with pdfplumber.open(file) as p:
            for pn,page in enumerate(p.pages,1):
                for table in page.extract_tables():
                    for row_num,row in enumerate(table,1):
                        hm=header_map(row)
                        if hm is not None:
                            header,ncols=hm,len(row);continue
                        if header is None or len(row)!=ncols:continue
                        def val(k):
                            i=header.get(k);return tidy(row[i]) if i is not None else ''
                        name=val('lake_name'); month=val('sample_month'); code=val('station_code')
                        if not name or not month.lower().startswith(expected_month):continue
                        raw={'date':period+'-01','source_pdf':file.name,'source_page':pn,'table_row':row_num,
                             'station_code':code,'lake_name':name,'sampling_month_raw':month,
                             'lat_raw':val('lat'),'lon_raw':val('lon'),'use_class':val('use_class')}
                        for k in FIELDS:
                            raw[k+'_raw']=val(k);raw[k]=num(val(k))
                        rows.append(raw)
        summary.append({'date':period,'pages':len(p.pages),'table_records':len(rows)-count0})
    return rows,summary


def match(r,refs,code_map):
    name=key(r['lake_name']); lat=num(r['lat_raw']); lon=num(r['lon_raw']); code=r['station_code']
    if lat is not None and lon is not None:
        if name in refs and distance((lat,lon),refs[name])<=1.0:
            return name,'exact_name_and_coordinates',distance((lat,lon),refs[name])
        candidates=[(lid,distance((lat,lon),xy)) for lid,xy in refs.items()
                    if distance((lat,lon),xy)<=.2 and SequenceMatcher(None,name,lid).ratio()>=.7]
        if len(candidates)==1:
            return candidates[0][0],'similar_name_and_within_200m',candidates[0][1]
        return None,'no_unambiguous_name_coordinate_match',None
    if code and len(code_map.get(code,set()))==1:
        lid=next(iter(code_map[code]))
        if name==lid or SequenceMatcher(None,name,lid).ratio()>=.7:
            return lid,'station_code_corroborated_by_coordinates_in_other_reports',None
    return None,'no_corroborated_station_id_or_coordinates',None


def main():
    refs=read_refs()
    raw,summary=extract_all()
    code_map=defaultdict(set)
    for r in raw:
        lid,method,_=match(r,refs,{})
        if lid and r['station_code']:
            code_map[r['station_code']].add(lid)
    matched=[];rejected=[]
    for r in raw:
        lid,method,dist=match(r,refs,code_map)
        if not lid or not r['bod_mgl'] or r['bod_mgl']<=0:
            rejected.append(dict(r,reason=method if not lid else 'BOD missing/censored/nonpositive'));continue
        la,lo=refs[lid]
        def lval(k):
            v=r[k];return math.log10(v) if v is not None and v>0 else None
        matched.append(dict(r,lake_id=lid,lat=la,lon=lo,match_method=method,match_distance_km=dist,
                            is_corridor=int(lid in CORRIDOR),log_bod_mgl=math.log10(r['bod_mgl']),
                            log_cod_mgl=lval('cod_mgl'),log_nitrate_n=lval('nitrate_n'),
                            log_conductivity=lval('conductivity'),source='KSPCB_direct_monthly_report'))
    # Ambiguous duplicate lake/month observations require review, not implicit averaging.
    groups=defaultdict(list)
    for r in matched:groups[(r['lake_id'],r['date'])].append(r)
    unique=[]
    for g in groups.values():
        if len(g)==1:unique.extend(g)
        else:rejected.extend(dict(x,reason='duplicate lake-month match: review required') for x in g)
    out=ROOT/'fresh_results';write(out/'monthly_raw_observations.csv',raw)
    write(out/'monthly_matched_observations.csv',unique)
    write(out/'corridor_monthly_observations.csv',[r for r in unique if r['is_corridor']])
    write(out/'monthly_rejected_observations.csv',rejected)
    for s in summary:
        m=[r for r in unique if r['date'].startswith(s['date'])]
        s.update(matched_lakes=len(m),corridor_lakes=sum(r['is_corridor'] for r in m))
    write(out/'monthly_coverage.csv',summary)
    print('MONTHLY COVERAGE',*summary,sep='\n')
    print('Unique model-ready rows:',len(unique),'Corridor:',sum(r['is_corridor'] for r in unique))


if __name__=='__main__':main()
