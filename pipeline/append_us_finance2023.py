"""Append corrected-source 2023 public finance without re-downloading existing sources."""
import json,re,zipfile,io,hashlib
from urllib.request import Request,urlopen
from collections import Counter
from normalize_us_bulk import ROOT,P,OUT,ns,m,raw,sha,put,source,directory,metric,load
URL='https://www2.census.gov/programs-surveys/gov-finances/tables/2023/2023_Individual_Unit_Files.zip'
FIELDS={'T01':'Property tax','T09':'General sales tax','T40':'Individual income tax','T41':'Corporate net income tax','T53':'Severance tax','E12':'Elementary and secondary education current expenditure','E32':'Health current expenditure','E44':'Highways current expenditure','E62':'Police current expenditure','E89':'Other general government current expenditure','U20':'Interest earnings','U01':'Special assessments','49U':'Unspecified-purpose long-term debt outstanding','B21':'Federal education intergovernmental revenue','B89':'Other federal intergovernmental revenue','D21':'Local education intergovernmental revenue'}
FLAGS={'R':'reported','I':'census_imputation','S':'substitute_source','A':'census_adjustment','M':'missing','N':'not_applicable'}
def main():
    manifest=load(OUT/'manifest.json');m.update(manifest)
    rec=load(P/'compact-receipt.json');s='CensusGovFin2023'
    if s in m['directories']:return
    with urlopen(Request(URL,headers={'User-Agent':'WealthAtlas public statistics/1.0'}),timeout=75) as r:
        b=r.read(50000001)
    assert 0<len(b)<=50000000
    p=P/'raw'/('finance2023-'+sha(b)+'.zip');put(p,b)
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        assert z.testzip() is None
        names={x.rsplit('/',1)[-1]:x for x in z.namelist() if not x.endswith('/')}
        pid=names['Fin_PID_2023.txt']
        f=[k for k in names if re.fullmatch(r'2023FinEstDAT.*\.txt',k,re.I)]
        assert len(f)==1,(list(names),f)
        file=f[0];units={};states={};observed={};flags=Counter()
        for line in z.read(pid).decode('ascii').splitlines():
            assert len(line)==146
            ident=line[:12];name=line[12:76].strip()
            if ident[2] not in '01':continue
            assert re.fullmatch(r'\d{12}',ident) and name and ident not in units
            units[ident]=name
            if ident[2]=='0':
                assert ident[:2] not in states;states[ident[:2]]=ident
        for i,line in enumerate(z.read(names[file]).decode('ascii').splitlines(),1):
            ident,field=line[:12],line[12:15]
            if ident[2] not in '01' or field not in FIELDS:continue
            assert len(line) in (32,33) and line[27:31]=='2023' and ident in units and (ident,field) not in observed
            flag=line[31:].strip();assert flag in FLAGS and re.fullmatch(r'-?\d+',line[15:27].strip())
            value=None if flag in ('M','N') else int(line[15:27]);flags[flag]+=1
            observed[ident,field]=(value,flag,i)
    e=source(s,'2023',[p],URL,sha(b),'https://www.census.gov/programs-surveys/gov-finances/technical-documentation.html','Individual state and county government survey sample, not total geographical public-sector finances. Thousands USD. Census imputation and corrections preserved.')
    root=s+':USA'
    directory(s,[[root,s,'USA','country',None,'US state and county government survey sample',None,'unpartitioned']]+[[s+':'+k,s,k,'state' if k[2]=='0' else 'county',root if k[2]=='0' else s+':'+states[k[:2]],v,None,'unpartitioned'] for k,v in sorted(units.items())])
    n=tax=0
    for field,label in FIELDS.items():
        rr=[]
        for k in sorted(units):
            v,flag,i=observed.get((k,field),(None,'absent',None))
            n+=v is not None;tax+=v is not None and field.startswith('T')
            rr.append((k,'2023',v,FLAGS.get(flag,'missing'),file+' line '+str(i)+' '+flag+' '+field))
        metric(s,e,field,'USD',1000,'government_unit_finance',label,rr)
    # Repair source-header labels using explicit column hierarchy; don't alter values or existing observation shards.
    for meta in m['metrics']:
        mid,src=meta[:2]
        if src not in ('SIPP2024Wealth','SIPP2024Debt'):continue
        k='wealth' if src.endswith('Wealth') else 'debt'
        table,coln=mid.split(':')[1:];col=int(coln[1:])-1
        sheet=next(x for x in load(P/(k+'.json'))['sheets'] if x['name'].replace(' ','')==table)
        a=sheet['rows'];start=next(i for i,x in enumerate(a) if x and x[0]=='State');end=next(i for i,x in enumerate(a) if x and x[0]=='Total')
        head=a[start:end];labels=[]
        for i,row in enumerate(head):
            exact=row[col] if col<len(row) else None
            if exact is None and any(col<len(h) and h[col] is not None for h in head[i+1:]):
                exact=next((row[j] for j in range(min(col,len(row)-1),0,-1) if row[j] is not None),None)
            if exact is not None:labels.append(str(exact).strip())
        meta[6]=a[1][0]+' / '+' / '.join(labels)
    # Retain all old rows; validate added object payloads only.
    total=0;objects=0
    for entry in m['entries']:
        if entry['source']!=s:continue
        for q in entry['parts']:
            import gzip
            z=(OUT/q['path']).read_bytes();assert sha(z)==q['sha256']
            raw2=gzip.decompress(z);assert sha(raw2)==q['rawSHA256']
            rows=json.loads(raw2)['rows'];assert len(rows)==q['rows']
            x=sum(r[6] is not None for r in rows);assert x==q['numeric'];total+=x;objects+=1
    assert total==n
    stats={'numeric':n,'taxNumeric':tax,'units':len(units),'stateUnits':len(states),'countyUnits':len(units)-len(states),'flags':dict(flags),'sourceSHA256':sha(b),'sourceURL':URL,'sourceFile':file,'rawPath':str(p.relative_to(ROOT))}
    rec['sourceCoverage'][s]=stats;rec['numeric']=m['numeric'];rec['rows']=m['rows'];rec['observationObjects']+=objects
    data=raw(m);rec['manifestSHA256']=sha(data);put(OUT/'manifest.json',data);put(P/'compact-receipt.json',raw(rec));print(json.dumps(stats),flush=True)
if __name__=='__main__':main()
