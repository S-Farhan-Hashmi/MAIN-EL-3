"""Rebuild measured lake targets from the 31 original monthly KSPCB PDFs.

No median-imputed BOD from legacy cleaned files. Existing IDs/coordinates are
reference points only, never target values. Historical CPCB records remain a
separate source. Run with pdfplumber in a suitable Python environment.
"""
import csv
import math
import re
import hashlib
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
import pdfplumber

ROOT=Path(__file__).resolve().parent
V2=ROOT.parent/'lake_v2'
OUT=ROOT/'data'
CORRIDOR={'kengeritank','nayandanahallitank','herohallitank','anchepalyalake','kachohallilake',
          'machohallilake','chinnakurchikere','hosakerehallilake','gubbalallake','sompuralake','ullalulake'}
MONTHS=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec']
NUMERIC=['bod_mgl','do_mgl','ph','conductivity','nitrate_n','cod_mgl','temperature_c']


def key(x):return re.sub('[^a-z0-9]','',str(x or '').lower())
def tidy(x):return re.sub(r'\s+',' ',str(x or '')).strip()


def num(x):
    x=tidy(x).replace(',','')
    return float(x) if re.fullmatch(r'[+-]?\d+(?:\.\d+)?',x) else None


def distance(a,b):
    return math.hypot((a[0]-b[0])*111.32,(a[1]-b[1])*111.32*math.cos(math.radians(b[0])))


def write(path,rows):
    cols=list(dict.fromkeys(k for x in rows for k in x))
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,cols);w.writeheader();w.writerows(rows)


def references():
    ref={}
    for path in [V2/'inputs/lake_clean_train.csv',V2/'inputs/lake_clean_test.csv']:
        with path.open(encoding='utf-8') as f:
            for r in csv.DictReader(f):
                lid=r['lake_id'];xy=(float(r['lat']),float(r['lon']))
                if lid in ref and distance(xy,ref[lid])>.25:raise ValueError(f'Ambiguous reference coordinate: {lid}')
                ref[lid]=xy
    return ref


def header_map(row):
    h=[key(x) for x in row]
    def locate(pattern):return next((i for i,x in enumerate(h) if re.search(pattern,x)),None)
    ph=locate(r'^ph$')
    name=locate(r'^nameofmonitoringlocation|^nameolof|^monitnoraimnge|^name.*monitor|^monitoringlocation|^meofmonitoringlocation|^locationofmonitoring')
    if name is None or ph is None or ph+2>=len(h):return None
    # Garbled glyph order in the early-2024 PDFs: the BOD header still has the
    # same letters as BOD mg/L (observed example: '(mBOg/DL)'). Cross-check its
    # position immediately after conductivity, rather than assume arbitrary column.
    b=h[ph+2]
    if not (b.startswith('bod') or sorted(b)==sorted('bodmgl')):return None
    nitrate=locate(r'^nitraten|^nimtragt|^nmitrgat|^nimtrgat|^nmitrga|^nitrateg')
    if nitrate is None and ph+3<len(h) and 'n' in h[ph+3] and 'tr' in h[ph+3]:nitrate=ph+3
    cod=locate(r'^codmgl$|^mcogdl$|^cmogdl$|^cod')
    if cod is None:cod=next((i for i,x in enumerate(h) if sorted(x)==sorted('codmgl')),None)
    return {'station_code':locate(r'^stncode$|^cstodne$|^csotdne$|^cstodne'),
            'sample_month':locate(r'^sampling|^smamopnltihng|^samopnltinhg|^sammopnltinhg'),
            'lake_name':name,'lat':locate(r'^latitude'),'lon':locate(r'^longitude'),
            'use_class':locate(r'^usebasedclass|^useclbaasssed'),
            'temperature_c':locate(r'^temperature|^traetmupree|^tetmurpeera|^tetmupere'),
            'do_mgl':ph-1,'ph':ph,'conductivity':ph+1,'bod_mgl':ph+2,'nitrate_n':nitrate,'cod_mgl':cod}


def raw_rows():
    out=[];counts=[]
    for file in sorted((ROOT/'raw_reports').glob('KSPCB_Bengaluru_Lakes_*.pdf')):
        month=file.stem[-7:];expected=MONTHS[int(month[-2:])-1];start=len(out);header=None;ncols=None;headers=0;errors=[]
        try:
            with pdfplumber.open(file) as doc:
                for page_no,page in enumerate(doc.pages,1):
                    for table in page.extract_tables():
                        for row_no,row in enumerate(table,1):
                            hm=header_map(row)
                            if hm is not None:
                                header,ncols=hm,len(row);headers+=1;continue
                            if header is None or len(row)!=ncols:continue
                            def val(k):
                                i=header.get(k);return tidy(row[i]) if i is not None else ''
                            name=val('lake_name');code=val('station_code');sampling=val('sample_month')
                            if len(name)<5 or key(name).startswith(('nameofmonitor','waterqualitydata')):continue
                            if sampling and not sampling.lower().startswith(expected):continue
                            if header.get('station_code') is not None and not re.fullmatch(r'\d+',code):continue
                            # Exclude title/footer rows without any measurement-like information.
                            if not any(val(k) for k in NUMERIC):continue
                            r={'date':month+'-01','source_pdf':file.name,'page':page_no,'table_row':row_no,
                               'station_code':code,'lake_name':name,'lat_raw':val('lat'),'lon_raw':val('lon'),
                               'sampling_month_raw':sampling,'month_basis':'reported_month' if sampling else 'linked_report_month',
                               'use_class':val('use_class')}
                            for metric in NUMERIC:
                                r[metric+'_raw']=val(metric);r[metric]=num(val(metric))
                            out.append(r)
                pages=len(doc.pages)
        except Exception as e:
            pages=None;errors.append(str(e)[:200])
        counts.append({'month':month,'source_pdf':file.name,'pages':pages,'headers_matched':headers,
                       'raw_rows':len(out)-start,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'error':'; '.join(errors)})
        print(month,'raw',len(out)-start,'headers',headers,flush=True)
    return out,counts


def direct_match(r,ref):
    n=key(r['lake_name']);la=num(r['lat_raw']);lo=num(r['lon_raw'])
    if la is None or lo is None:return None,None,None
    xy=(la,lo)
    if n in ref and distance(xy,ref[n])<=1:return n,'exact_name_and_coordinates',distance(xy,ref[n])
    candidates=[(lid,distance(xy,v)) for lid,v in ref.items() if distance(xy,v)<=.2 and SequenceMatcher(None,n,lid).ratio()>=.7]
    if len(candidates)==1:return candidates[0][0],'similar_name_and_within_200m',candidates[0][1]
    return None,None,None


def matched_rows(raw,refs):
    codes=defaultdict(set);names=defaultdict(set)
    for r in raw:
        lid,_,_=direct_match(r,refs)
        if lid:
            if r['station_code']:codes[r['station_code']].add(lid)
            names[key(r['lake_name'])].add(lid)
    keep=[];rejected=[]
    for r in raw:
        lid,method,dist=direct_match(r,refs);n=key(r['lake_name']);code=r['station_code']
        has_coords=num(r['lat_raw']) is not None and num(r['lon_raw']) is not None
        if not lid and not has_coords:
            candidates=codes.get(code,set()) if code else set()
            if len(candidates)==1:
                proposed=next(iter(candidates))
                if SequenceMatcher(None,n,proposed).ratio()>=.65:
                    lid,method=proposed,'station_code_corroborated_by_coordinate_report'
            elif not candidates and len(names.get(n,set()))==1:
                lid,method=next(iter(names[n])),'exact_name_corroborated_by_coordinate_report'
        if not lid or not r['bod_mgl'] or r['bod_mgl']<=0:
            rejected.append(dict(r,rejected_reason='unverified_station_match' if not lid else 'missing_censored_nonpositive_BOD'));continue
        la,lo=refs[lid]
        def log(c):return math.log10(r[c]) if r[c] is not None and r[c]>0 else None
        keep.append(dict(r,lake_id=lid,lat=la,lon=lo,match_method=method,match_distance_km=dist,
                         is_corridor=int(lid in CORRIDOR),source='KSPCB_measured_pdf',log_bod_mgl=math.log10(r['bod_mgl']),
                         log_cod_mgl=log('cod_mgl'),log_nitrate_n=log('nitrate_n'),log_conductivity=log('conductivity')))
    grouped=defaultdict(list)
    for r in keep:grouped[(r['lake_id'],r['date'])].append(r)
    final=[]
    for records in grouped.values():
        if len(records)==1:final.extend(records)
        else:rejected.extend(dict(r,rejected_reason='ambiguous_duplicate_lake_month') for r in records)
    return final,rejected


def main():
    OUT.mkdir(exist_ok=True)
    refs=references();raw,counts=raw_rows();matched,rejected=matched_rows(raw,refs)
    write(OUT/'raw_kspcb_extracted.csv',raw);write(OUT/'measured_kspcb_matched.csv',matched)
    write(OUT/'kspcb_rejected_records.csv',rejected)
    for s in counts:
        subset=[r for r in matched if r['date'].startswith(s['month'])]
        s.update(matched_bod_rows=len(subset),corridor_rows=sum(r['is_corridor'] for r in subset))
    write(OUT/'monthly_coverage.csv',counts)
    print('Measured matched:',len(matched),'corridor:',sum(r['is_corridor'] for r in matched))


if __name__=='__main__':main()
