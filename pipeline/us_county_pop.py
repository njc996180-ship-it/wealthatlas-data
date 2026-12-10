"""US Census PEP county/state population. Source staging, not an active app feed."""
import csv, io, json, re, urllib.request, time
from pathlib import Path
from wdi_collect import digest, json_bytes, need

ROOT=Path(__file__).resolve().parents[1]/'pilot'/'us-county-pop'
URL='https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/counties/totals/co-est2025-alldata.csv'
SOURCE='https://www.census.gov/data/datasets/time-series/demo/popest/2020s-counties-total.html'
YEARS=range(2020,2026)
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
def fetch():
    for i in range(3):
        try:
            req=urllib.request.Request(URL,headers={'User-Agent':'WealthAtlas-public-data/1.0'})
            with urllib.request.urlopen(req,timeout=60) as r:
                need(r.status==200 and r.geturl()==URL,'unexpected HTTP response')
                raw=r.read(10000001)
            need(100000<len(raw)<=10000000,'invalid source size')
            return raw
        except OSError:
            if i==2: raise
            time.sleep(2**i)

def parse(raw):
    text=raw.decode('utf-8-sig') if raw.startswith(b'\xef\xbb\xbf') else raw.decode('cp1252')
    reader=csv.DictReader(io.StringIO(text))
    need(set(['SUMLEV','STATE','COUNTY','STNAME','CTYNAME']+['POPESTIMATE'+str(y) for y in YEARS])<=set(reader.fieldnames or []),'missing columns')
    states, counties, other={}, {}, []
    for row in reader:
        need(None not in row,'invalid CSV width')
        lev,s,c=row['SUMLEV'],row['STATE'],row['COUNTY']
        if lev not in ('040','050') or s not in STATES:
            other.append({'sumlev':lev,'state':s,'county':c});continue
        need(re.fullmatch('[0-9]{3}',c) and row['STNAME'] and row['CTYNAME'],'invalid geo')
        vals={}
        for y in YEARS:
            v=row['POPESTIMATE'+str(y)]
            need(re.fullmatch('[0-9]+',v) is not None,'invalid population')
            vals[str(y)+'-07-01']=int(v)
        key=s if lev=='040' else s+c
        dst=states if lev=='040' else counties
        need(key not in dst,'duplicate FIPS')
        need((lev=='040')==(c=='000'),'inconsistent summary level')
        dst[key]={'fips':key,'name':row['STNAME'] if lev=='040' else row['CTYNAME'],'stateFips':s,'stateName':row['STNAME'],'population':vals}
    need(set(states)==STATES and 3000<=len(counties)<=3300,'incomplete state/county catalogue')
    need(all(x in counties for x in ('36005','36047','36061','36081','36085')),'missing NYC county equivalents')
    checks={}
    for s in sorted(STATES):
        children=[r for r in counties.values() if r['stateFips']==s]
        need(bool(children),'missing county partition')
        checks[s]={p:states[s]['population'][p]-sum(x['population'][p] for x in children) for p in states[s]['population']}
    return {'schema':'wealthatlas-us-census-pop-candidate-v1','productionFeed':False,'source':{'organization':'U.S. Census Bureau','dataset':'CO-EST2025-ALLDATA','vintage':2025,'sourceUrl':URL,'datasetPage':SOURCE,'citationPolicy':'https://www.census.gov/about/policies/citation.html','rawSHA256':digest(raw),'rawBytes':len(raw)},'metric':{'id':'population','unit':'people','status':'official_estimate','scope':'resident population on July 1, Census PEP Vintage 2025'},'geography':{'codeSystem':'US Census state/county FIPS','vintage':2025,'scope':'50 states and DC, county and county equivalents; other rows excluded and counted','countyCount':len(counties),'stateCount':len(states),'excludedRows':other,'stateMinusCountiesByPeriod':checks,'note':'County-equivalent FIPS preserved. NYC five boroughs are county equivalents, not additive duplicate city rows. Historical estimates are Vintage 2025, not historic boundaries.'},'states':states,'counties':counties,'observationCount':(len(counties)+len(states))*len(YEARS)}
def collect():
    raw=fetch();d=parse(raw)
    ROOT.mkdir(parents=True,exist_ok=True)
    old=ROOT/'latest-candidate.json'
    if old.exists():
        prior=json.loads(old.read_text())
        need(set(prior['counties'])<=set(d['counties']),'county coverage regression')
    archive=ROOT/'raw';archive.mkdir(exist_ok=True)
    f=archive/(digest(raw)+'.csv')
    if f.exists():need(f.read_bytes()==raw,'raw collision')
    else:
        tmp=f.with_suffix('.tmp');tmp.write_bytes(raw);tmp.replace(f)
    need(digest(f.read_bytes())==digest(raw),'raw readback')
    body=json_bytes(d);tmp=old.with_suffix('.tmp');tmp.write_bytes(body);need(tmp.read_bytes()==body,'candidate readback');tmp.replace(old)
    print('US Census VALIDATED',d['geography']['stateCount'],'state equivalents',d['geography']['countyCount'],'county equivalents',d['observationCount'],'observations',digest(body),flush=True)
    print('Nonzero state/county differences:',sum(v!=0 for p in d['geography']['stateMinusCountiesByPeriod'].values() for v in p.values()),flush=True)
if __name__=='__main__': collect()
