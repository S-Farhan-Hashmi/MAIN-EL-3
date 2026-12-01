"""Discover and download linked original public KSPCB reports, not guessed URLs."""
from html.parser import HTMLParser
from urllib.parse import urljoin
import argparse, json, re, hashlib
from pathlib import Path
import requests

ROOT=Path(__file__).resolve().parent
INDEX='https://lakesofbendakaluru.filtercoffee.dev/sources'

class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[];self.active=None
    def handle_starttag(self,tag,attrs):
        if tag=='a':self.active=[dict(attrs).get('href',''),'']
    def handle_data(self,text):
        if self.active:self.active[1]+=text
    def handle_endtag(self,tag):
        if tag=='a' and self.active:self.links.append(self.active);self.active=None

def index():
    r=requests.get(INDEX,timeout=30);r.raise_for_status();p=Links();p.feed(r.text)
    return [{'url':urljoin(INDEX,a),'label':b.strip()} for a,b in p.links if '.pdf' in a.lower() or 'report' in a.lower()]

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--discover',action='store_true');a=ap.parse_args();links=index()
    if a.discover:print(json.dumps(links,indent=2)[:20000]);return
    out=ROOT/'raw_reports';out.mkdir(exist_ok=True);audit=[]
    # Official PDF links actually exposed by the source index. Older 2023
    # reports were not included in the V3 measured training collection.
    months='january february march april may june july august september october november december'.split()
    for item in links:
        label=item['label'].lower();url=item['url']
        if 'water quality' not in label or '.pdf' not in url.lower():continue
        match=re.search(r'month of\s+([a-z]+)\s*[- ]*\s*(2023|2026)',label)
        if not match or match.group(1) not in months:continue
        yr=int(match.group(2));mo=months.index(match.group(1))+1
        if yr==2026 and mo<=7:continue
        month=f'{yr}-{mo:02d}';path=out/f'KSPCB_Bengaluru_Lakes_{month}.pdf'
        try:
            resp=requests.get(url,timeout=40);resp.raise_for_status()
            if not resp.content.startswith(b'%PDF'):raise ValueError('not PDF')
            path.write_bytes(resp.content);audit.append(dict(month=month,source_url=url,sha256=hashlib.sha256(resp.content).hexdigest(),status='downloaded',bytes=len(resp.content)));print(month,len(resp.content),flush=True)
        except Exception as e:audit.append(dict(month=month,source_url=url,status=str(e)));print(month,'failed',str(e),flush=True)
    (ROOT/'report_fetch_audit.json').write_text(json.dumps({'index':INDEX,'all_report_links':links,'downloaded':audit},indent=2),encoding='utf8')

if __name__=='__main__':main()
