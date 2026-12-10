"""Reuse existing Z.1 adapter; archive exact official pages, compare revisions."""
import datetime as dt, json, re, urllib.request
from pathlib import Path
from wdi_collect import digest,json_bytes,need
from fed_collect import collect, ROOT as FEDROOT
ROOT=Path(__file__).resolve().parents[1]/'pilot'/'fed-z1'
def run():
    archive={}
    def fetch(url):
        need(url.startswith(FEDROOT+'current/html/'),'unexpected source URL')
        req=urllib.request.Request(url,headers={'User-Agent':'WealthAtlas public statistical data/1.0','Accept':'text/html'})
        with urllib.request.urlopen(req,timeout=30) as res:
            need(res.status==200 and res.geturl().startswith(FEDROOT),'unexpected response')
            raw=res.read(5_000_001)
        need(0<len(raw)<=5_000_000,'invalid source size')
        sha=digest(raw);archive[url]=(sha,raw)
        return raw.decode('utf-8',errors='strict')
    snap=collect(fetch)
    need(dt.date.fromisoformat(snap['date'])<=dt.datetime.now(dt.timezone.utc).date(),'future period')
    release=re.search(r'/(\d{8})/html/',snap['url']).group(1)
    need(dt.datetime.strptime(release,'%Y%m%d').date()<=dt.datetime.now(dt.timezone.utc).date(),'future release')
    ROOT.mkdir(parents=True,exist_ok=True)
    target=ROOT/'latest-candidate.json'
    prior=json.loads(target.read_text()) if target.exists() else None
    if prior:
        need(snap['date']>=prior['snapshot']['date'] and release>=prior['release'],'older snapshot')
        for key in ('series','currency','scale','basis'):need(snap[key]==prior['snapshot'][key],'incompatible series')
        if snap['date']==prior['snapshot']['date'] and release==prior['release']:need(snap==prior['snapshot'],'same-release conflict')
    sources=[]
    for url,(sha,raw) in archive.items():
        folder=ROOT/'raw';folder.mkdir(exist_ok=True)
        path=folder/(sha+'.html')
        if path.exists():need(path.read_bytes()==raw,'raw collision')
        else:
            tmp=path.with_suffix('.tmp');tmp.write_bytes(raw);tmp.replace(path)
        need(digest(path.read_bytes())==sha,'raw readback')
        sources.append({'url':url,'sha256':sha,'bytes':len(raw)})
    result={'schema':'wealthatlas-fed-financial-accounts-candidate-v1','productionFeed':False,'source':'Board of Governors of the Federal Reserve System, Financial Accounts of the United States (Z.1)','release':release,'snapshot':snap,'sources':sources,'policy':'https://www.federalreserve.gov/disclaimer.htm'}
    body=json_bytes(result);tmp=target.with_suffix('.tmp');tmp.write_bytes(body);need(tmp.read_bytes()==body,'readback');tmp.replace(target)
    print('FED VALIDATED',snap['date'],release,len(snap['sectors']),'sectors',len(sources),'source tables',digest(body),flush=True)
if __name__=='__main__':run()
