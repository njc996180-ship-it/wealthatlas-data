"""National operating-location evidence. Reuses frozen PEP geography, never ranks local GDP."""
import argparse,csv,hashlib,io,json,re,sqlite3,tempfile,zipfile,datetime
from pathlib import Path
from collections import defaultdict,Counter
from urllib.request import Request,urlopen
from fdic_sod import STATES,write
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'pilot/us-operating-locations'
PEP=json.loads((ROOT/'pilot/us-county-pop/latest-candidate.json').read_text())
S=set(STATES.values())
TARGET={k for k in PEP['counties'] if k[:2] in S}
assert len(TARGET)==3144
URLS={'eia':'https://www.eia.gov/electricity/data/eia860/xls/eia8602025.zip','epa':'https://echo.epa.gov/files/echodownloads/frs_downloads.zip'}
def norm(s):
    return re.sub(r'[^a-z0-9]','',str(s or '').lower())
def namekey(s):
    return norm(re.sub(r'\s+(County|Parish|Borough|Census Area|Municipality|Planning Region|city)$','',str(s or ''),flags=re.I))
N=defaultdict(set)
for k in TARGET:
    n=PEP['counties'][k]['name']
    N[(k[:2],norm(n))].add(k)
    N[(k[:2],namekey(n))].add(k)
def geo(st,county):
    s=STATES.get(str(st or '').upper())
    if not s:return None,None
    # Do not silently infer changed CT planning-region or AK boundary vintages.
    if s in {'02','09'}:return s,None
    keys=N.get((s,norm(county)),set()) | N.get((s,namekey(county)),set())
    return s,next(iter(keys)) if len(keys)==1 else None
def download(src,p,prior=None):
    u=URLS[src];h=hashlib.sha256();n=0
    with urlopen(Request(u,headers={'User-Agent':'WealthAtlas public statistics contact: https://github.com/njc996180-ship-it/wealthatlas-data'}),timeout=120) as r,p.open('wb') as f:
        if r.status!=200:raise ValueError(r.status)
        headers={k:r.headers.get(k) for k in ('Last-Modified','ETag','Content-Length')}
        previous=(prior or {}).get('evidence',{}).get('headers',{})
        if headers.get('ETag') and headers['ETag']==previous.get('ETag'):
            return None
        while b:=r.read(1024*1024):
            n+=len(b)
            if n>1500000000:raise ValueError('download limit')
            h.update(b);f.write(b)
    return {'url':u,'sha256':h.hexdigest(),'bytes':n,'headers':headers}
def sector(n):
    n=str(n or '').strip()
    if not re.fullmatch(r'\d{2,6}',n):return None
    x=n[:2]
    return {'31':'31-33','32':'31-33','33':'31-33','44':'44-45','45':'44-45','48':'48-49','49':'48-49'}.get(x,x) if x in '11 21 22 23 31 32 33 42 44 45 48 49 51 52 53 54 55 56 61 62 71 72 81 92'.split() else None
def workbook(z,needle,required):
    import openpyxl
    files=[x for x in z.namelist() if needle.lower() in Path(x).name.lower() and x.lower().endswith('.xlsx')]
    if len(files)!=1:raise ValueError((needle,files))
    w=openpyxl.load_workbook(io.BytesIO(z.read(files[0])),read_only=True,data_only=True)
    for s in w:
        it=s.values
        for i,row in enumerate(it):
            if i>8:break
            cols=[norm(x) for x in row]
            if set(required)<=set(cols):
                for r in it:yield dict(zip(cols,r))
                return
    raise ValueError(('headers',needle,required,w.sheetnames))
def idstr(x):
    try:return str(int(x)) if float(x)==int(x) else ''
    except (TypeError,ValueError,OverflowError):return ''
def eia(z):
    utilities={}
    for r in workbook(z,'1___Utility',['utilityid','utilityname']):
        k=idstr(r.get('utilityid'))
        if k:utilities[k]=(str(r.get('utilityname') or '').strip(),str(r.get('entitytype') or '').strip())
    seen=set();out=[];counts=Counter()
    for r in workbook(z,'2___Plant',['plantcode','plantname','utilityid','state','county']):
        k=idstr(r.get('plantcode'));uid=idstr(r.get('utilityid'))
        if not k:continue
        if k in seen:raise ValueError('duplicate plant '+k)
        seen.add(k);s,g=geo(r.get('state'),r.get('county'))
        if not s:continue
        counts['plants']+=1;counts['countyMatched']+=bool(g)
        name,typ=utilities.get(uid,('', ''))
        # EIA entity type retained; only explicit investor-owned or commercial/industrial entities counted as enterprise.
        nt=norm(typ)
        kind={'I':'investor_owned_utility','Q':'independent_power_producer_or_qualifying_facility','M':'public_operator','P':'public_operator','F':'public_operator','S':'public_operator','C':'cooperative','COM':'commercial_or_industrial_host','IND':'commercial_or_industrial_host'}.get(typ.upper(),'unknown')
        out.append([k,str(r.get('plantname') or '').strip(),s,g,uid,name,typ,kind,str(r.get('county') or '')])
    if not out:raise ValueError('no national plants')
    return {'columns':['plantId','plantName','stateFIPS','countyFIPS','operatorId','operatorName','entityType','operatorKind','sourceCountyName'],'sector':'22','rows':out,'counts':dict(counts),'scope':'EIA-860 surveyed plant and reported utility/operator; not parent company, local GDP, or company ranking. Name joins are navigation evidence, not boundary equivalence.'}
def csvrows(z,name):
    files=[x for x in z.namelist() if Path(x).name.upper()==name]
    if len(files)!=1:raise ValueError((name,files))
    with z.open(files[0]) as f:
        r=csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig',errors='replace',newline=''))
        for x in r:yield {k.strip().upper():v for k,v in x.items() if k}
def epa(z,t):
    # ECHO subset of FRS. Never treat facility name as enterprise ownership.
    db=sqlite3.connect(t/'epa.sqlite')
    db.executescript('CREATE TABLE f(id TEXT PRIMARY KEY,name TEXT,s TEXT,g TEXT); CREATE TABLE n(id TEXT,sector TEXT,PRIMARY KEY(id,sector)) WITHOUT ROWID;')
    counts=Counter()
    for r in csvrows(z,'FRS_FACILITIES.CSV'):
        k=r['REGISTRY_ID'].strip();s,g=geo(r['FAC_STATE'],r['FAC_COUNTY'])
        if not k or not s:continue
        counts['facilities']+=1
        db.execute('INSERT OR IGNORE INTO f VALUES(?,?,?,?)',(k,r['FAC_NAME'].strip(),s,g))
    db.commit()
    for r in csvrows(z,'FRS_NAICS_CODES.CSV'):
        k=r['REGISTRY_ID'].strip();sec=sector(r['NAICS_CODE'])
        if k and sec:db.execute('INSERT OR IGNORE INTO n VALUES(?,?)',(k,sec))
    db.commit()
    # Deterministic examples, NOT a ranking; keep exact counts and up to five registry IDs.
    cells={}
    for k,name,s,g,sec in db.execute('SELECT f.id,f.name,f.s,f.g,n.sector FROM f JOIN n ON f.id=n.id ORDER BY f.id,n.sector'):
        for area in ['US',s]+([g] if g else []):
            cell=cells.setdefault((area,sec),{'facilityCount':0,'examples':[]})
            cell['facilityCount']+=1
            if name and len(cell['examples'])<5:cell['examples'].append({'registryId':k,'name':name,'kind':'facility_not_enterprise'})
    db.close()
    if not cells:raise ValueError('no FRS classified cells')
    return {'scope':'ECHO FRS subset, classified regulated sites; no company ownership, no current operating-status claim, no ranking. One facility can have several sectors; do not add across sectors. County name join excludes CT/AK and ambiguous names.','counts':dict(counts),'cells':[[a,b,v] for (a,b),v in sorted(cells.items())]}
def fdic():
    cells=defaultdict(Counter);names={}
    files=sorted((ROOT/'pilot/fdic-sod/2026').glob('??.json'))
    assert len(files)==51
    for f in files:
        d=json.loads(f.read_text());s=STATES[d['state']]
        for uid,cert,name,g,val,main in d['rows']:
            cert=str(cert);names[cert]=name
            for area in ['US',s]+([g] if g in TARGET and g[:2]==s else []):cells[area][cert]+=1
    return {'scope':'Reuse FDIC 2026-06-30 bank branch data; institution certificate, not listed parent. Rank only reported branch counts. County code is source-code association, not boundary equivalence.','sector':'52','cells':{g:{'institutions':len(c),'branches':sum(c.values()),'examples':[{'id':'FDIC-'+k,'name':names[k],'branches':v,'kind':'bank_institution'} for k,v in sorted(c.items(),key=lambda x:(-x[1],x[0]))[:5]]} for g,c in sorted(cells.items())},'inputSHA256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
def main():
    a=argparse.ArgumentParser();a.add_argument('source',choices=['eia','epa','fdic']);src=a.parse_args().source
    with tempfile.TemporaryDirectory() as t:
        t=Path(t)
        if src=='fdic':d=fdic();e={}
        else:
            p=OUT/(src+'.json');prior=json.loads(p.read_text()) if p.exists() else None
            e=download(src,t/'source.zip',prior)
            if e is None:
                print(src,'unchanged source ETag; reusing candidate',flush=True)
                if src=='eia':
                    for row in prior['rows']:
                        row[7]={'I':'investor_owned_utility','Q':'independent_power_producer_or_qualifying_facility','M':'public_operator','P':'public_operator','F':'public_operator','S':'public_operator','C':'cooperative','COM':'commercial_or_industrial_host','IND':'commercial_or_industrial_host'}.get(row[6].upper(),'unknown')
                    write(p,prior)
                return
            with zipfile.ZipFile(t/'source.zip') as z:
                d=eia(z) if src=='eia' else epa(z,t)
        d.update(schema='wealthatlas-operating-evidence-v1',source=src,evidence=e,productionReady=False)
        write(OUT/(src+'.json'),d)
        print(json.dumps({'source':src,'evidence':e,'counts':d.get('counts',{}),'rows':len(d.get('rows',[])),'cells':len(d.get('cells',[]))},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
