"""Targeted wealth-component and local-tax gap candidate; never publish or infer social net wealth."""
import csv,hashlib,io,json,re,tempfile,zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from acs5 import get,STATES
R=Path(__file__).resolve().parents[1]
OUT=R/'pilot/us-effective-gaps'
PEP=json.loads((R/'pilot/us-county-pop/latest-candidate.json').read_text())
TARGET={''}|STATES|{k for k in PEP['counties'] if k[:2] in STATES}
assert len(TARGET)==3196
def put(name,obj):
    OUT.mkdir(parents=True,exist_ok=True)
    p=OUT/name
    b=(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
    if not p.exists() or p.read_bytes()!=b:p.write_bytes(b)
    return hashlib.sha256(b).hexdigest()
def housing(g):
    # Reuse the existing official ACS bulk transport, parse only new tables and retain valid partial coverage.
    meta=f'https://api.census.gov/data/2024/acs/acs5/groups/{g}.json'
    url=f'https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-{g.lower()}.dat'
    with get(meta) as f: mb=f.read(20_000_001)
    assert len(mb)<=20_000_000
    m=json.loads(mb)['variables'];h=hashlib.sha256();size=0
    with tempfile.TemporaryFile() as tmp:
        with get(url) as f:
            while b:=f.read(1024*1024):
                size+=len(b)
                if size>600_000_000:raise ValueError('source size')
                h.update(b);tmp.write(b)
        tmp.seek(0);r=csv.DictReader(io.TextIOWrapper(tmp,encoding='utf-8-sig'),delimiter='|')
        fields=[k for k in r.fieldnames if re.fullmatch(g+'_E[0-9]{3}',k)]
        assert fields and all(g+'_'+k[-3:]+'E' in m and k.replace('_E','_M') in r.fieldnames for k in fields)
        labels=[m[g+'_'+k[-3:]+'E']['label'] for k in fields]
        rows=[];seen=set();numeric=Counter();totals=Counter();moes=0
        totalcol=fields.index(g+'_E001')
        for x in r:
            k=x['GEO_ID']
            if not re.fullmatch(r'(0100000US|0400000US\d{2}|0500000US\d{5})',k):continue
            code=k.split('US')[1]
            if code and code[:2] not in STATES:continue
            assert k not in seen and None not in x;seen.add(k)
            vals=[]
            for col in fields:
                a,b=x[col],x[col.replace('_E','_M')]
                v=int(a) if re.fullmatch(r'\d+',a) else None
                e=int(b) if re.fullmatch(r'\d+',b) else None
                vals.append([v,e,a,b]);moes+=e is not None
                numeric[col]+=v is not None
            if code in TARGET and vals[totalcol][0] is not None:totals[k[:3]]+=1
            rows.append([k,vals])
        assert '0100000US' in seen and len(rows)>50
    scope={'B25075':'Owner-occupied housing unit count by reported property value; not money',
           'B25077':'Median owner-occupied housing value; not aggregate',
           'B25082':'Aggregate value of owner-occupied housing by mortgage status; gross housing asset, not equity or mortgage debt',
           'B25081':'Owner-occupied units by mortgage status; counts, not loan balances'}[g]
    evidence=[{'url':url,'sha256':h.hexdigest(),'bytes':size},{'url':meta,'sha256':hashlib.sha256(mb).hexdigest(),'bytes':len(mb)}]
    doc={'schema':'wealthatlas-acs-summary-file-v1','source':g,'period':'2020-2024','scope':scope+'; 90% MOE; source geography only','productionReady':False,'fields':[{'id':f,'label':l} for f,l in zip(fields,labels)],'rows':rows,'evidence':evidence}
    digest=put(g+'.json',doc)
    return {'table':g,'numeric':sum(numeric.values()),'marginOfError':moes,'geographyRows':len(rows),'targetTotalFieldCoverage':{a:{'available':totals[a],'denominator':n} for a,n in [('010',1),('040',51),('050',3144)]},'sha256':digest,'scope':scope}
def finance():
    # Reuse archived official 2023 ZIP. Additional tax items are source codes, not fabricated geographic totals.
    p=R/'pilot/us-bulk-gaps/raw/finance2023-42e0cc63e42d577d5777e509cc5f7bfa7fbae164770984009ca9a0df53373918.zip'
    b=p.read_bytes();h=hashlib.sha256(b).hexdigest();assert h=='42e0cc63e42d577d5777e509cc5f7bfa7fbae164770984009ca9a0df53373918'
    existing={'T01','T09','T40','T41','T53'};flags={'R','I','S','A','M','N'}
    rows=[];seen=set();by=Counter();units=set()
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        assert z.testzip() is None
        names={x.rsplit('/',1)[-1]:x for x in z.namelist() if not x.endswith('/')}
        ids={}
        for line in z.read(names['Fin_PID_2023.txt']).decode('ascii').splitlines():
            ident=line[:12];name=line[12:76].strip()
            if ident[2] in '01':
                assert re.fullmatch(r'\d{12}',ident) and ident not in ids
                ids[ident]=name
        files=[k for k in names if re.fullmatch(r'2023FinEstDAT.*\.txt',k,re.I)]
        assert len(files)==1
        file=files[0]
        for i,line in enumerate(z.read(names[file]).decode('ascii').splitlines(),1):
            ident,field=line[:12],line[12:15]
            if ident[2] not in '01' or not re.fullmatch(r'T\d{2}',field) or field in existing:continue
            assert ident in ids and (ident,field) not in seen and line[27:31]=='2023'
            flag=line[31:].strip();assert flag in flags and re.fullmatch(r'-?\d+',line[15:27].strip())
            seen.add((ident,field));v=None if flag in ('M','N') else int(line[15:27])
            rows.append([ident,ids[ident],field,v,flag,i]);by[field]+=v is not None
            if v is not None:units.add(ident)
    assert rows
    doc={'schema':'wealthatlas-government-tax-gap-v1','productionReady':False,'sourceSHA256':h,'sourcePath':str(p.relative_to(R)),'sourceFile':file,'period':2023,'unit':'USD thousands','scope':'Individual government survey sample; extra source tax item codes; absence is not zero; state and county government units, not geographical totals','columns':['governmentId','governmentName','itemCode','amount','sourceFlag','sourceLine'],'rows':rows}
    digest=put('finance-tax-items-2023.json',doc)
    return {'numeric':sum(by.values()),'taxItems':dict(by),'countyGovernmentUnits':sum(k[2]=='1' for k in units),'stateGovernmentUnits':sum(k[2]=='0' for k in units),'sha256':digest}
def safe(job):
    label,fn=job
    try:
        result=fn();print(label,json.dumps(result),flush=True);return label,result
    except Exception as e:
        print(label,'FAILED',repr(e),flush=True);return label,{'error':repr(e)}
if __name__=='__main__':
    jobs=[(g,lambda g=g:housing(g)) for g in ('B25075','B25077','B25082','B25081')]+[('finance',finance)]
    with ThreadPoolExecutor(max_workers=3) as ex: results=dict(ex.map(safe,jobs))
    put('receipt.json',{'baseSequence':4,'productionReady':False,'results':results,'scope':'New source-level candidate coverage only. Fixed index unchanged until compatible signed publication and client evidence.'})
    if all('error' in v for v in results.values()):raise SystemExit(1)
