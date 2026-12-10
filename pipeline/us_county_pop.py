"""US Census PEP county/state population. Source staging, not an active app feed."""
import csv, io, json, re, urllib.request, urllib.error, time, datetime as dt
from pathlib import Path
from wdi_collect import digest, json_bytes, need

ROOT=Path(__file__).resolve().parents[1]/'pilot'/'us-county-pop'
def vintage_url(year):
    return f'https://www2.census.gov/programs-surveys/popest/datasets/2020-{year}/counties/totals/co-est{year}-alldata.csv'
SOURCE='https://www.census.gov/data/datasets/time-series/demo/popest/2020s-counties-total.html'
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
def fetch(url):
    for i in range(3):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'WealthAtlas-public-data/1.0'})
            with urllib.request.urlopen(req,timeout=60) as r:
                need(r.status==200 and r.geturl()==url,'unexpected HTTP response')
                raw=r.read(10000001)
            need(100000<len(raw)<=10000000,'invalid source size')
            return raw
        except urllib.error.HTTPError as e:
            if e.code in (404,410) or i==2:raise
            time.sleep(2**i)
        except OSError:
            if i==2: raise
            time.sleep(2**i)

def parse(raw,vintage,url):
    YEARS=range(2020,vintage+1)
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
    return {'schema':'wealthatlas-us-census-pop-candidate-v1','productionFeed':False,'source':{'organization':'U.S. Census Bureau','dataset':f'CO-EST{vintage}-ALLDATA','vintage':vintage,'sourceUrl':url,'datasetPage':SOURCE,'citationPolicy':'https://www.census.gov/about/policies/citation.html','rawSHA256':digest(raw),'rawBytes':len(raw)},'metric':{'id':'population','unit':'people','status':'official_estimate','scope':f'resident population on July 1, Census PEP Vintage {vintage}'},'geography':{'codeSystem':'US Census state/county FIPS','vintage':vintage,'scope':'50 states and DC, county and county equivalents; other rows excluded and counted','countyCount':len(counties),'stateCount':len(states),'excludedRows':other,'stateMinusCountiesByPeriod':checks,'note':f'County-equivalent FIPS preserved. NYC five boroughs are county equivalents, not additive duplicate city rows. Historical estimates are Vintage {vintage}, not historic boundaries.'},'states':states,'counties':counties,'observationCount':(len(counties)+len(states))*len(YEARS)}
def collect():
    ROOT.mkdir(parents=True,exist_ok=True)
    old=ROOT/'latest-candidate.json'
    prior=json.loads(old.read_text()) if old.exists() else None
    floor=prior['source']['vintage'] if prior else 2025
    # Official release page, not guessed future file paths (which may return HTTP 200 HTML).
    req=urllib.request.Request(SOURCE,headers={'User-Agent':'WealthAtlas-public-data/1.0'})
    with urllib.request.urlopen(req,timeout=30) as res:
        need(res.status==200 and res.geturl()==SOURCE,'unexpected release page response')
        html=res.read(5000001)
    need(0<len(html)<=5000000,'invalid release page size')
    text=html.decode('utf-8',errors='strict')
    found=set()
    for year in re.findall(r'co-est(20[2-3][0-9])-alldata\.csv',text,re.I):
        found.add(int(year))
    need(bool(found),'official county data link not found; retain prior')
    vintage=max(found)
    need(floor<=vintage<=min(dt.datetime.now(dt.timezone.utc).year,2029),'official vintage regressed or decade ended')
    url=vintage_url(vintage)
    raw=fetch(url);d=parse(raw,vintage,url)
    print('Official release page lists Vintage',vintage,flush=True)
    if prior:
        need(set(prior['counties'])<=set(d['counties']),'county boundary/coverage changed; crosswalk required')
        if vintage==floor and prior['source']['rawSHA256']==d['source']['rawSHA256']:
            need(prior==d,'unchanged source parsed differently')
    need(all(v==0 for p in d['geography']['stateMinusCountiesByPeriod'].values() for v in p.values()),'state/county partition difference; inspect source scope')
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
