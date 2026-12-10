"""Regional official GDP and US personal income candidates. Never an active app feed."""
import csv, datetime as dt, io, json, math, re, time, urllib.request, urllib.parse, zipfile
from pathlib import Path
from wdi_collect import digest, json_bytes, need

ROOT=Path(__file__).resolve().parents[1]/'pilot'/'regional-economy'
TODAY=dt.datetime.now(dt.timezone.utc).date()
YEARS=range(2020,TODAY.year)
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
EU=set('AT BE BG CY CZ DE DK EE EL ES FI FR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK'.split())
def get(url,limit=80_000_000):
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'WealthAtlas-regional-public-data/1.0','Accept':'*/*'})
            with urllib.request.urlopen(req,timeout=45) as r:
                need(r.status==200 and urllib.parse.urlsplit(r.geturl()).hostname==urllib.parse.urlsplit(url).hostname,'unexpected redirect/status')
                raw=r.read(limit+1)
            need(0<len(raw)<=limit,'invalid response size')
            return raw
        except OSError:
            if attempt==2:raise
            time.sleep(2**attempt)

def bea_periods(header,member,table,current_year):
    # Discover the published vintage from the official ZIP member and CSV header.
    # The previous year is a ceiling, not an obligation before the next release.
    match=re.fullmatch(table+r'__ALL_AREAS_(\d{4})_(\d{4})\.csv',Path(member).name,re.I)
    need(match is not None,'invalid BEA member vintage')
    start,end=map(int,match.groups())
    actual=sorted(int(y) for y in header if re.fullmatch(r'\d{4}',y))
    need(actual==list(range(start,end+1)) and end<=current_year-1,'BEA header/member vintage mismatch')
    years=[str(y) for y in actual if y>=2020]
    need(len(years)>=5,'insufficient BEA historical coverage')
    return years

def preserve_bea_history(prior,obj):
    need(prior['schema']==obj['schema'] and prior['source']['table']==obj['source']['table'],'incompatible BEA candidate')
    need(set(prior['periods'])<=set(obj['periods']),'BEA vintage regression')
    need(set(prior['series'])==set(obj['series']),'BEA metric coverage changed')
    for k,series in prior['series'].items():
        new=obj['series'][k]
        need(all(series[field]==new[field] for field in ('lineCode','sourceUnit','unit','scale')),'BEA metric definition changed')
        need(set(series['regions'])<=set(new['regions']),'geography regression; manual crosswalk needed')
        for code,region in series['regions'].items():
            need(set(region['values'])<=set(new['regions'][code]['values']),'BEA observation removed; manual review needed '+code)

def self_test():
    # Synthetic checks, not production observations.
    header=['GeoFIPS']+[str(y) for y in range(2001,2026)]
    need(bea_periods(header,'CAGDP1__ALL_AREAS_2001_2025.csv','CAGDP1',2027)[-1]=='2025','pre-release vintage test')
    def rejects(fn):
        try:fn()
        except (ValueError,RuntimeError,AssertionError):return
        raise RuntimeError('regression was accepted')
    rejects(lambda:bea_periods(header,'CAGDP1__ALL_AREAS_2001_2024.csv','CAGDP1',2027))
    import copy
    old={'schema':'test','source':{'table':'CAGDP1'},'periods':['2025'],'series':{'GDP':{'lineCode':'1','sourceUnit':'test','unit':'USD','scale':1,'regions':{'01001':{'values':{'2025':1}}}}}}
    new=copy.deepcopy(old);new['series']['GDP']['regions']['01001']['values']['2025']=2
    preserve_bea_history(old,new)
    new['series']['GDP']['regions']['01001']['values'].clear()
    rejects(lambda:preserve_bea_history(old,new))
    new=copy.deepcopy(old);new['periods']=['2024']
    rejects(lambda:preserve_bea_history(old,new))
    print('BEA vintage and historical retention tests PASS',flush=True)

def bea(table):
    url='https://apps.bea.gov/regional/zip/'+table+'.zip'
    raw=get(url)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        files=[x for x in z.infolist() if re.fullmatch(table+r'__ALL_AREAS_\d{4}_\d{4}\.csv',Path(x.filename).name,re.I)]
        need(len(files)==1 and files[0].file_size<120_000_000,'missing/ambiguous national CSV')
        member=files[0].filename
        body=z.read(files[0]).decode('utf-8-sig',errors='strict') if z.read(files[0]).startswith(b'\xef\xbb\xbf') else z.read(files[0]).decode('cp1252')
    reader=csv.DictReader(io.StringIO(body))
    need({'GeoFIPS','GeoName','LineCode','Description','Unit'}<=set(reader.fieldnames or []),'bad header')
    years=bea_periods(reader.fieldnames,member,table,TODAY.year)
    series={}
    for row in reader:
        if not row.get('Description') or not row.get('Unit'):
            need(not re.fullmatch(r'\d{5}',(row.get('GeoFIPS') or '').strip().strip('"').strip()),'incomplete geographic record')
            continue
        desc=row['Description'].strip(); unit=row['Unit'].strip()
        if table=='CAGDP1' and re.search(r'current[- ]dollar.*(?:gross domestic product|GDP)|(?:gross domestic product|GDP).*current[- ]dollar',desc,re.I) and 'thousand' in unit.lower():
            metric='gdp_current_usd';scale=1000
        elif table=='CAINC1' and row['LineCode'].strip()=='1' and re.match(r'^Personal income\b',desc,re.I) and 'thousand' in unit.lower():
            metric='personal_income_current_usd';scale=1000
        elif table=='CAINC1' and re.match(r'Per capita personal income',desc,re.I) and 'dollar' in unit.lower() and 'thousand' not in unit.lower():
            metric='personal_income_per_capita_usd';scale=1
        else:continue
        code=row['GeoFIPS'].strip().strip('"').strip()
        if not re.fullmatch(r'\d{5}',code) or (code!='00000' and code[:2] not in STATES):continue
        # Combined county areas can have special FIPS; preserve source codes, no invented crosswalk.
        level='national' if code=='00000' else 'state' if code.endswith('000') else 'county_or_area'
        group=series.setdefault(metric,{'description':desc,'sourceUnit':unit,'lineCode':row['LineCode'],'unit':'USD','scale':scale,'regions':{}})
        need(group['lineCode']==row['LineCode'] and group['sourceUnit']==unit,'mixed BEA series')
        need(code not in group['regions'],'duplicate FIPS '+code)
        values={};missing={}
        for year in years:
            s=(row.get(year) or '').strip().replace(',','')
            if re.fullmatch(r'-?\d+',s):values[year]=int(s)*scale
            else:missing[year]=s or 'blank'
        group['regions'][code]={'name':row['GeoName'].strip(),'level':level,'values':values,'missing':missing}
    expected={'gdp_current_usd'} if table=='CAGDP1' else {'personal_income_current_usd','personal_income_per_capita_usd'}
    need(set(series)==expected,'unexpected series '+str(list(series)))
    for metric,g in series.items():
        regs=g['regions'];need(all(s+'000' in regs for s in STATES) and sum(r['level']=='county_or_area' for r in regs.values())>=3000,'incomplete geographic table')
        need(all(c in regs and years[-1] in regs[c]['values'] for c in ('36005','36047','36061','36081','36085')),'missing NYC observations')
        g['regionCount']=sum(r['level']=='county_or_area' and bool(r['values']) for r in regs.values())
        g['observationCount']=sum(len(r['values']) for r in regs.values())
        print(table,metric,g['regionCount'],g['observationCount'],'VALIDATED',flush=True)
    return {'schema':'wealthatlas-bea-regional-candidate-v1','productionFeed':False,'source':{'organization':'U.S. Bureau of Economic Analysis','table':table,'url':url,'member':member,'rawSHA256':digest(raw),'rawBytes':len(raw),'policy':'https://www.bea.gov/help/faq/147','releasePage':'https://www.bea.gov/news/2026/gdp-county-and-personal-income-county-2025','accessDate':TODAY.isoformat()},'periods':years,'geographyNote':'BEA county/area codes; reconcile combined areas and boundary vintage against Census before linking. Do not sum per-capita income. GDP and income are flows, not wealth.','series':series},{digest(raw)+'.zip':raw}

def jsonstat(raw):
    d=json.loads(raw)
    ids=d['id'];sizes=d['size'];dims=d['dimension']
    need(len(ids)==len(sizes) and 'geo' in ids and 'time' in ids and d.get('class')=='dataset','invalid JSON-stat')
    axes=[]
    for k,n in zip(ids,sizes):
        idx=dims[k]['category']['index']
        a=idx if isinstance(idx,list) else [x for x,_ in sorted(idx.items(),key=lambda x:x[1])]
        need(len(a)==n and len(set(a))==n and n>0,'invalid axis')
        axes.append(a)
    need(math.prod(sizes)<2_000_000,'oversized dataset')
    if 'unit' in ids:need(axes[ids.index('unit')]==['MIO_EUR'],'unexpected unit')
    if 'freq' in ids:need(axes[ids.index('freq')]==['A'],'unexpected frequency')
    vals=d['value'];status=d.get('status',{})
    entries=vals.items() if isinstance(vals,dict) else enumerate(vals)
    result={}
    for ix,v in entries:
        if v is None:continue
        flat=int(ix);need(0<=flat<math.prod(sizes),'bad flat index')
        coords={}
        for k,n,a in reversed(list(zip(ids,sizes,axes))):
            coords[k]=a[flat%n];flat//=n
        geo,y=coords['geo'],coords['time']
        need(y.isdigit() and int(y) in YEARS,'unexpected year')
        need(type(v) in (float,int) and math.isfinite(v) and v>=0,'invalid GDP')
        if geo[:2] not in EU or not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{1,3}',geo):continue
        flag=status.get(str(ix),'') if isinstance(status,dict) else status[int(ix)] if int(ix)<len(status) else ''
        r=result.setdefault(geo,{'name':dims['geo']['category'].get('label',{}).get(geo,geo),'level':len(geo)-2,'values':{}})
        need(y not in r['values'],'duplicate region/year')
        r['values'][y]={'millionEUR':v,'status':flag}
    return d,result,axes[ids.index('geo')]

def eurostat():
    dataset='nama_10r_3gdp'
    base='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/'+dataset+'?lang=en&freq=A&unit=MIO_EUR&sinceTimePeriod=2020&untilTimePeriod='+str(TODAY.year-1)
    initial=get(base,15_000_000);d,_,geos=jsonstat(initial)
    eligible=[g for g in geos if g[:2] in EU and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{1,3}',g)]
    need(len(eligible)>=1000,'incomplete regional geography')
    # Archive only EU-filtered actual official responses; initial discovery response may contain restricted third-country data.
    rawfiles={};regions={};sources=[];updates=set()
    for i in range(0,len(eligible),80):
        chunk=eligible[i:i+80]
        url=base+'&'+urllib.parse.urlencode([('geo',g) for g in chunk])
        raw=get(url,15_000_000);j,rs,actual=jsonstat(raw)
        need(set(actual)<=set(chunk),'unexpected geographic scope')
        need(not(set(rs)&set(regions)),'duplicate chunk geography')
        regions.update(rs);sha=digest(raw);rawfiles[sha+'.json']=raw
        sources.append({'url':url,'sha256':sha,'bytes':len(raw)})
        updates.add(j.get('updated',''))
    need(len(updates)==1 and '' not in updates,'mixed or missing source update')
    counts={str(l):sum(r['level']==l for r in regions.values()) for l in (1,2,3)}
    need(counts['3']>=1000,'incomplete NUTS3 coverage')
    n=sum(len(r['values']) for r in regions.values())
    print('Eurostat',counts,n,'VALIDATED',flush=True)
    return {'schema':'wealthatlas-eurostat-regional-gdp-candidate-v1','productionFeed':False,'source':{'organization':'Eurostat','dataset':dataset,'datasetPage':'https://ec.europa.eu/eurostat/databrowser/view/'+dataset+'/default/table','updated':next(iter(updates)),'accessDate':TODAY.isoformat(),'policy':'https://ec.europa.eu/eurostat/help/copyright-notice','rawResponses':sources,'discoveryResponseSHA256':digest(initial)},'unit':'million EUR, current market prices','scope':'EU27 only; preserve NUTS source codes, source flags, separate levels. Do not infer administrative equivalence or sum overlapping levels. Geography vintage crosswalk pending.','disclaimer':'Source: Eurostat; EU-only selection and JSON conversion by WealthAtlas. Eurostat is not responsible for this adaptation.','levelCounts':counts,'observationCount':n,'regions':regions},rawfiles

def write(name,obj,rawfiles):
    root=ROOT/name;root.mkdir(parents=True,exist_ok=True);arc=root/'raw';arc.mkdir(exist_ok=True)
    for filename,raw in rawfiles.items():
        p=arc/filename;need(filename.split('.')[0]==digest(raw),'hash mismatch')
        if p.exists():need(p.read_bytes()==raw,'archive collision')
        else:
            tmp=p.with_suffix('.tmp');tmp.write_bytes(raw);tmp.replace(p)
    target=root/'latest-candidate.json';tmp=target.with_suffix('.tmp')
    if target.exists():
        prior=json.loads(target.read_text())
        if 'regions' in obj:need(set(prior['regions'])<=set(obj['regions']),'geography regression; manual crosswalk needed')
        else:
            preserve_bea_history(prior,obj)
            if prior['source']['rawSHA256']==obj['source']['rawSHA256'] and prior['series']==obj['series'] and prior['periods']==obj['periods']:
                print(name,'UNCHANGED: prior validated candidate retained',flush=True)
                return
    body=json_bytes(obj);tmp.write_bytes(body);need(tmp.read_bytes()==body,'readback');tmp.replace(target)
    print(name,'STAGED',digest(body),flush=True)

if __name__=='__main__':
    import sys
    self_test()
    name=sys.argv[1]
    if name=='--self-test':sys.exit(0)
    obj,raw=bea(name) if name in ('CAGDP1','CAINC1') else eurostat()
    write(name,obj,raw)
