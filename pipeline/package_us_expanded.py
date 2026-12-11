"""Prepare immutable on-demand compact shards; unsigned until reviewed offline."""
import json,hashlib,gzip
from pathlib import Path
from collections import defaultdict
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'production/us-expanded/v1'
def raw(x):return (json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p):return json.loads(p.read_bytes())
def put(p,b):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
def obj(x):
    b=raw(x);z=gzip.compress(b,mtime=0);h=sha(z)
    assert 0<len(z)<=350000 and len(b)<=1500000
    put(OUT/'objects'/f'{h}.json.gz',z)
    return {'sha256':h,'path':f'objects/{h}.json.gz','bytes':len(z),'rawSHA256':sha(b),'rawBytes':len(b)}
def dec(v):return None if v is None else format(Decimal(str(v)),'f')
m={'schema':'wealthatlas-compact-fact-shards-v1','productionReady':False,'directories':{},'entries':[],'metrics':[],'releases':[],'rows':0,'numeric':0,'policies':{}}
def source(s,edition,files,url,sourcehash,policy,scope):
    e=s+':'+edition
    m['releases'].append([e,s,sourcehash,sha(raw([[p.name,sha(p.read_bytes())] for p in files])),url,edition,scope])
    m['policies'][s]=policy
    return e
def directory(s,rows):
    assert len({r[0] for r in rows})==len(rows)
    m['directories'][s]=[obj({'schema':'wealthatlas-compact-directory-v1','source':s,'rows':rows[i:i+1500]}) for i in range(0,len(rows),1500)]
def metric(s,e,key,unit,scale,kind,label,rows):
    mid=s+':'+key
    m['metrics'].append([mid,s,unit,scale,kind,0,label])
    rr=[[e,s+':'+g,mid,p,kind,dec(v),dec(Decimal(str(v))*scale) if v is not None else None,status,loc,p] for g,p,v,status,loc in rows]
    rr.sort(key=lambda r:(r[3],r[1]))
    assert len({tuple(r[:5]) for r in rr})==len(rr)
    parts=[]
    for i in range(0,len(rr),1200):
        a=rr[i:i+1200];ref=obj({'schema':'wealthatlas-compact-observations-v1','release':e,'metric':mid,'rows':a})
        ref.update(rows=len(a),numeric=sum(r[6] is not None for r in a),firstPeriod=a[0][3],lastPeriod=a[-1][3]);parts.append(ref)
    n=sum(p['numeric'] for p in parts)
    m['entries'].append({'release':e,'metric':mid,'source':s,'parts':parts,'rows':len(rr),'numeric':n});m['rows']+=len(rr);m['numeric']+=n
# Federal Reserve official S1.b, including original annual/quarter labels
p=ROOT/'pilot/fed-net-wealth/latest-candidate.json';d=load(p);s='FedS1b'
e=source(s,'2026Q3',[p],d['sourceURL'],d['sourceSHA256'],'https://www.federalreserve.gov/datadownload/','Official national S1.b; totals and components overlap; annual and Q4 not additive.')
directory(s,[[s+':USA',s,'USA','country',None,'United States','USA','unpartitioned']])
for k,v in sorted(d['rows'].items()):
    metric(s,e,k,'USD',1000000000,'national_wealth_account',v['label'],[('USA',t,x,'official',k+' '+t) for t,x in zip(d['periods'],v['values'])])
# FDIC deposit positions and local banking relationships, no residence claims
p=ROOT/'pilot/fdic-sod/2026';files=sorted(x for x in p.glob('??.json'));assert len(files)==51
docs=[load(x) for x in files];s='FDICSOD'
e=source(s,'2026-06-30',files,'https://api.fdic.gov/banks/sod',sha(raw([x['evidence'] for x in docs])),'https://www.fdic.gov/bank-data-guide/','Digest is ordered source-page evidence; reported branch deposits by FDIC source area, not resident wealth. No automatic county crosswalk.')
D=[[s+':USA',s,'USA','country',None,'United States',None,'unpartitioned']];M=defaultdict(list);rels=[];ids=set()
def add(g,groups):
    M['branches'].append((g,'2026-06-30',sum(x['branchCount'] for x in groups),'official','FDIC SOD UNINUMBR count'))
    M['deposits'].append((g,'2026-06-30',sum(x['reportedDepositsThousands'] for x in groups) if not any(x['missingDeposits'] for x in groups) else None,'official' if not any(x['missingDeposits'] for x in groups) else 'missing','FDIC SOD DEPSUMBR sum'))
allg=[]
for d in docs:
    st=d['state'];D.append([s+':'+st,s,st,'state',s+':USA',st,None,'unpartitioned']);groups=list(d['groups'].values());allg+=groups;add(st,groups)
    for g,x in sorted(d['groups'].items()):
        assert g not in ids;ids.add(g);D.append([s+':'+g,s,g,'county',s+':'+st,'FDIC area '+g,None,'unpartitioned']);add(g,[x])
        for b in x['representativeInstitutions']:
            ident=g+':'+b['id'];D.append([s+':'+ident,s,ident,'institution',s+':'+g,b['name'],None,'unpartitioned'])
            M['representative_bank_branches'].append((ident,'2026-06-30',b['branches'],'official','FDIC CERT; branch presence; top 5 by branch count'))
add('USA',allg);directory(s,D)
metric(s,e,'branches','count',1,'branch_presence','Reported operating branches',M['branches'])
metric(s,e,'deposits','USD',1000,'branch_deposit','Reported deposits at branch locations',M['deposits'])
metric(s,e,'representative_bank_branches','count',1,'branch_presence','Selected local banking institutions by branch count',M['representative_bank_branches'])
# BEA industry rankings: selected top 5 by size or specialization, derived ratios only
p=ROOT/'pilot/us-derived/advantages';files=sorted(p.glob('*.json'));docs=[load(x) for x in files];s='BEAAdvantage';src=docs[0]['source']
e=source(s,src['period'],files,src['sourceURL'],src['sourceSHA256'],'https://www.bea.gov/about/policies-and-guidelines','Source geography, selected industry facts only; LQ is descriptive, not a competitive ranking. Derived ratios from official data.')
D=[];M=defaultdict(list);labels={}
for d in docs:
    for g,x in sorted(d['regions'].items()):
        D.append([s+':'+g,s,g,'country' if g=='00000' else 'state' if g.endswith('000') else 'county',None,x['sourceName'],None,'unpartitioned'])
        for y in {z['metricId']:z for z in x['sizeTop5']+x['specializationTop5']}.values():
            k=y['metricId'];labels[k]=y['name']
            for field in ('localShare','nationalShareOfIndustry','locationQuotient'):
                M[k+':'+field].append((g,src['period'],y[field],'official_derived','BEA '+k+' ratio from official published GDP'))
directory(s,D)
for k,rows in sorted(M.items()):
    base,field=k.rsplit(':',1)
    metric(s,e,k,'ratio',1,'industry_advantage',labels[base]+' '+field,rows)
b=raw(m);assert len(b)<4000000
h=sha(b);put(OUT/'manifests'/f'{h}.json',b)
d={'schema':'wealthatlas-signed-compact-index-v1','dataset':'us-expanded','sequence':1,'minAppVersion':83,'manifestSHA256':h,'manifestBytes':len(b),'path':f'manifests/{h}.json','rows':m['rows'],'numeric':m['numeric']}
put(OUT/'candidate-descriptor.json',raw(d))
print(json.dumps(d),flush=True)
