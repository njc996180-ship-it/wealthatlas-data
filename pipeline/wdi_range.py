"""Collect five CC-BY WDI series with original pages and independent annual coverage.
Staging only. No signed app manifest or private/user data.
"""
import datetime as dt
import json
import math
import re
from pathlib import Path
from wdi_collect import API, LICENSE, TERMS, digest, json_bytes, request, metadata, need

ROOT = Path(__file__).resolve().parents[1] / 'pilot' / 'wdi-range'
SPECS = {
    'SL.TLF.TOTL.IN': ('people', 'Labor force, total', 'ILO modelled estimates / WDI'),
    'NV.IND.TOTL.CD': ('USD', 'Industry including construction, value added, current USD', 'National accounts / WDI staff estimates'),
    'NV.SRV.TOTL.CD': ('USD', 'Services, value added, current USD', 'National accounts / WDI staff estimates'),
    'NV.AGR.TOTL.CD': ('USD', 'Agriculture, forestry and fishing, value added, current USD', 'National accounts / WDI staff estimates'),
    'FI.RES.XGLD.CD': ('USD', 'Total reserves excluding gold, current USD', 'IMF IFS / WDI'),
}
def collect_one(code, codes, fetch, today, prior=None):
    unit, label, origin = SPECS[code]
    url = API + 'country/all/indicator/' + code + '?date=2022:' + str(today.year-1) + '&format=json&source=2&per_page=400&page='
    archive, records, seen, pages = {}, {}, set(), []
    page, total, count, release = 1, None, None, None
    while True:
        raw = fetch(url + str(page))
        j = json.loads(raw)
        need(isinstance(j,list) and len(j)==2 and isinstance(j[0],dict) and isinstance(j[1],list), 'bad response')
        h, rows = j
        n, t = int(h['pages']), int(h['total'])
        need(int(h['page'])==page and str(h['sourceid'])=='2' and 0<n<=100 and 0<t<=40000, 'bad pagination/source')
        need(0<len(rows)<=400 and len(rows)==min(400,t-400*(page-1)) and n==(t+399)//400, 'page size mismatch')
        rel=h['lastupdated']
        need(dt.date.fromisoformat(rel).isoformat()==rel and '2026-04-08'<=rel<=today.isoformat(), 'bad release date')
        if page==1: count,total,release=n,t,rel
        need((n,t,rel)==(count,total,release), 'mixed batch')
        sha=digest(raw); archive[sha]=raw
        pages.append({'page':page,'sha256':sha,'bytes':len(raw),'url':url+str(page)})
        for row in rows:
            need(row['indicator']['id']==code, 'mixed indicator')
            year=row['date']
            need(isinstance(year,str) and re.fullmatch('[0-9]{4}',year) and 2022<=int(year)<today.year,'bad year')
            c=row['countryiso3code']
            if not c: continue
            need(re.fullmatch('[A-Z0-9]{3}',c) and (c,year) not in seen,'duplicate or invalid code/year')
            seen.add((c,year))
            v=row['value']
            if v is None: continue
            need(type(v) in (int,float) and math.isfinite(v),'invalid number')
            if code in ('SL.TLF.TOTL.IN','FI.RES.XGLD.CD'):
                need(v>=0,'negative count or reserve')
            if code=='SL.TLF.TOTL.IN': need(type(v) is int and v<=9007199254740991,'invalid labour count')
            kind=codes.get(c,'unclassified')
            records.setdefault(year,{'economy':{},'aggregate':{},'unclassified':{}})[kind][c]=v
        if page==count: break
        page+=1
    need(sum(len(r['economy']) for r in records.values())>0,'empty economy series')
    if prior:
        need(release>=prior['release'],'older release')
        for year,old in prior['annual'].items():
            new=records.get(year,{})
            for kind in ('economy','aggregate','unclassified'):
                need(set(old[kind])<=set(new.get(kind,{})), 'coverage regression '+year+' '+kind)
                if release==prior['release']:
                    need(all(new[kind][c]==v for c,v in old[kind].items()), 'same-release revision conflict')
    coverage={y:{k:len(v) for k,v in rows.items()} for y,rows in records.items()}
    union=set().union(*(set(r['economy']) for r in records.values()))
    return {'indicator':code,'label':label,'unit':unit,'originalSource':origin,'source':'World Bank WDI','license':LICENSE,'terms':TERMS,'licensePage':'https://data.worldbank.org/indicator/'+code,'release':release,'periodStart':2022,'periodEnd':today.year-1,'pages':pages,'annual':records,'coverage':coverage,'economyCount':len(union),'observationCount':sum(len(r['economy']) for r in records.values())},archive

def collect(root=ROOT, fetch=request, today=None):
    today=today or dt.datetime.now(dt.timezone.utc).date()
    root.mkdir(parents=True,exist_ok=True)
    latest=root/'latest-candidate.json'
    old=json.loads(latest.read_text()) if latest.exists() else {'indicators':{}}
    meta=fetch(API+'country/all?format=json&per_page=400')
    codes=metadata(meta)
    archives={digest(meta):meta}
    result={'schema':'wealthatlas-wdi-range-candidate-v1','productionFeed':False,'geographyRawSHA256':digest(meta),'indicators':dict(old['indicators']),'blocked':{'MS.MIL.XPND.CD':'SIPRI redistribution terms; retain direct official API on app pending permission review'}}
    failed={}
    for code in SPECS:
        try:
            series,raw=collect_one(code,codes,fetch,today,old['indicators'].get(code))
            result['indicators'][code]=series
            archives.update(raw)
            print(code,series['release'],series['economyCount'],series['observationCount'],'VALIDATED',flush=True)
        except (ValueError,KeyError,TypeError,OSError,OverflowError) as e:
            failed[code]=str(e)[:1000]
            print(code,'REJECTED',failed[code],flush=True)
    result['failures']=failed
    rawdir=root/'raw';rawdir.mkdir(exist_ok=True)
    for sha,raw in archives.items():
        p=rawdir/(sha+'.json')
        if p.exists(): need(p.read_bytes()==raw,'raw archive collision')
        else:
            tmp=p.with_suffix('.tmp');tmp.write_bytes(raw);tmp.replace(p)
        need(digest(p.read_bytes())==sha,'archive hash mismatch')
    body=json_bytes(result)
    tmp=latest.with_suffix('.tmp');tmp.write_bytes(body);need(tmp.read_bytes()==body,'readback');tmp.replace(latest)
    print('Staged',len(result['indicators']),'series; current run failures:',len(failed),'candidate SHA256',digest(body),flush=True)
    return result

if __name__=='__main__': collect()
