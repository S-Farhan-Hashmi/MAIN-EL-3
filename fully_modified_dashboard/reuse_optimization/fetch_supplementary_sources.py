"""Retrieve the user's additional public sources; don't bypass access restrictions or logins."""
from pathlib import Path
import requests,json,hashlib
ROOT=Path(__file__).resolve().parent/'data'/'supplementary';ROOT.mkdir(parents=True,exist_ok=True)
session=requests.Session();session.headers['User-Agent']='Mozilla/5.0 (compatible; WaterIntelligenceResearch/1.0)'
records=[]
def get_pdf(url,name,description,timeout=60):
    p=ROOT/name
    try:
        if not p.exists():
            r=session.get(url,timeout=timeout);r.raise_for_status()
            if not r.content.startswith(b'%PDF'):raise ValueError('response is not a PDF')
            p.write_bytes(r.content)
        records.append({'source':description,'url':url,'file':name,'status':'downloaded','bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()});print(description,p.stat().st_size,flush=True)
    except Exception as exc:
        records.append({'source':description,'url':url,'status':'unavailable','reason':str(exc)[:300]});print(description,'unavailable:',str(exc)[:160],flush=True)

get_pdf('https://pmksy.gov.in/mis/Uploads/2016/20161224054326271-1.pdf','pmksy_ramanagara_2016.pdf','PMKSY Ramanagara District Irrigation Plan (2016)')
# Official public training institute report reprinting the PMKSY source-wise taluk irrigation table.
get_pdf('https://www.lbsnaa.gov.in/storage/uploads/pdf_data/1739860802_Disaster%20Governance%20in%20India-%20Series%20-7.pdf','lbsnaa_ramanagara_irrigation_context.pdf','LBSNAA case study; reprinted 2016 irrigation table')
try:
    api='https://data.opencity.in/api/3/action/package_show?id=doddabele-stp-effluent-data'
    r=session.get(api,timeout=25);r.raise_for_status();d=r.json();assert d['success']
    rr=d['result']['resources'];(ROOT/'opencity_resource_manifest.json').write_text(json.dumps([{'name':x.get('name'),'url':x.get('url'),'description':x.get('description'),'format':x.get('format'),'id':x.get('id')} for x in rr],indent=2),encoding='utf8')
    print('OpenCity resources',[(x.get('name'),x.get('url')) for x in rr],flush=True)
    for x in rr:
        name=(x.get('name') or '').lower()
        if '20 mld' in name and '2023' in name and 'october' not in name:
            get_pdf(x['url'],'opencity_doddabele_20_2023.pdf','OpenCity BWSSB 20 MLD 2023 daily effluent PDF')
except Exception as e:records.append({'source':'OpenCity resource listing','url':api,'status':'unavailable','reason':str(e)[:300]});print('OpenCity listing unavailable',str(e)[:150],flush=True)
get_pdf('https://data.opencity.in/dataset/e13b8d9f-3788-4d2d-9f00-a23fbe921609/resource/84587a64-f414-425c-97ad-0642378a89c7/download/777426a9-be28-477f-afcb-bda7667280ad.pdf','opencity_ocems_audit_2023.pdf','Independent Bengaluru STP online-monitoring audit (historical)')
(ROOT/'supplementary_download_manifest.json').write_text(json.dumps(records,indent=2),encoding='utf8')
