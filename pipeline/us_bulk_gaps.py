"""Acquire national bulk sources, preserve native values and source geography.
Never treat household median as aggregate wealth, tax liability as local receipts,
or establishment counts as company counts."""
import csv, gzip, hashlib, io, json, re, sys, zipfile, concurrent.futures
from pathlib import Path
from urllib.request import urlopen,Request
from collections import Counter
from fdic_sod import write,STATES
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'pilot/us-bulk-gaps'
SOURCES={
 'wealth':'https://www2.census.gov/programs-surveys/demo/tables/wealth/2023/wealth-asset-ownership/state_wealth_tables_dy2024.xlsx',
 'debt':'https://www2.census.gov/programs-surveys/demo/tables/wealth/2023/wealth-asset-ownership/state_debt_tables_dy2024.xlsx',
 'irs':'https://www.irs.gov/pub/irs-soi/23incyallnoagi.csv',
 'cbp':'https://www2.census.gov/programs-surveys/cbp/datasets/2023/cbp23co.zip',
 'finance2023':'https://www2.census.gov/programs-surveys/gov-finances/tables/2023/2023_Individual_Unit_File.zip',
}
def sha(b):return hashlib.sha256(b).hexdigest()
def fetch(key):
    u=SOURCES[key]
    with urlopen(Request(u,headers={'User-Agent':'WealthAtlas public statistics/1.0'}),timeout=70) as r:
        if r.status!=200:raise ValueError(r.status)
        b=r.read(100000001);headers={x:r.headers.get(x) for x in ('ETag','Last-Modified')}
    if not 0<len(b)<=100000000:raise ValueError('size')
    return b,{'url':u,'sha256':sha(b),'bytes':len(b),'headers':headers}
def store_raw(key,b,ext):
    p=OUT/'raw'/(key+'-'+sha(b)+ext);p.parent.mkdir(parents=True,exist_ok=True)
    if not p.exists():p.write_bytes(b)
    return str(p.relative_to(ROOT))
def workbook(key,b):
    import openpyxl,datetime
    w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True)
    sheets=[];count=0
    for s in w:
        rows=[]
        for row in s.values:
            a=[v.isoformat() if isinstance(v,(datetime.datetime,datetime.date)) else v for v in row]
            while a and a[-1] is None:a.pop()
            rows.append(a);count+=sum(isinstance(v,(int,float)) and not isinstance(v,bool) for v in a)
        while rows and not rows[-1]:rows.pop()
        sheets.append({'name':s.title,'rows':rows})
    if not count:raise ValueError('empty workbook')
    return {'sheets':sheets,'numericSourceCellsIncludingMetadata':count,'sheetCount':len(sheets),'rawPath':store_raw(key,b,'.xlsx'),'scope':'2024 SIPP official household survey: source cells including standard errors and medians, not all-sector net wealth.'}
def rows(b):
    return csv.DictReader(io.StringIO(b.decode('utf-8-sig')))
def irs(b):
    reader=rows(b);columns=reader.fieldnames
    assert {'STATEFIPS','COUNTYFIPS','A00100','N1'}<=set(columns),columns
    data=[];keys=set();n=0
    for r in reader:
        k=(r['STATEFIPS'],r['COUNTYFIPS'])
        if k in keys:raise ValueError('duplicate county')
        keys.add(k);v=[r[c] for c in columns];data.append(v)
        n+=sum(bool(re.fullmatch(r'-?\d+(?:\.\d+)?',x or '')) for x in v[4:])
    if len(data)<3000:raise ValueError('incomplete')
    return {'columns':columns,'rows':data,'recordCount':len(data),'numericSourceCellsAfterFirst4Columns':n,'rawPath':store_raw('irs',b,'.csv.gz') if False else store_raw('irs',gzip.compress(b,mtime=0),'.csv.gz'),'scope':'2023 federal individual income tax returns by filing address; retain original flags/units, not local government revenue.'}
def cbp(b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        f=[x for x in z.namelist() if x.lower().endswith(('.txt','.csv'))]
        if len(f)!=1:raise ValueError(f)
        reader=rows(z.read(f[0]));cols=reader.fieldnames
        low={x.lower():x for x in cols}
        assert {'fipstate','fipscty','naics','emp','est','ap'}<=set(low),cols
        # preserve every original column and row, including noise/suppression flags;
        # state partitions only for transport, no new geography or missing-value substitution.
        groups={};sector=Counter();numeric=0
        for r in reader:
            st=r[low['fipstate']];g=st+r[low['fipscty']];naics=r[low['naics']]
            groups.setdefault(st,[]).append([r[c] for c in cols])
            if naics.endswith('----') or naics=='------':sector[naics]+=1
            numeric+=sum(bool(re.fullmatch(r'-?\d+(?:\.\d+)?',r[low[c]] or '')) for c in ('emp','est','ap'))
        assert len(groups)>=50
        for st,data in groups.items():
            p=OUT/'cbp'/('2023-'+st+'.json.gz');p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(gzip.compress((json.dumps({'columns':cols,'rows':data},separators=(',',':'))+'\n').encode(),mtime=0))
        return {'columns':cols,'recordCount':sum(map(len,groups.values())),'statePartitions':len(groups),'numericRawEMP_EST_APCells':numeric,'broadSectorCounts':dict(sector),'rawPath':store_raw('cbp',b,'.zip'),'scope':'2023 County Business Patterns establishment counts, employment and annual payroll; all detail levels retained; suppressed/noise-flagged fields not certified as numeric economic facts.'}
def finance(b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        files=[{'name':x.filename,'size':x.file_size} for x in z.infolist()]
        return {'members':files,'rawPath':store_raw('finance2023',b,'.zip'),'scope':'2023 annual sample; archive only pending unit layout and item definitions, never census-complete.'}
def run(key):
    b,e=fetch(key)
    if key in ('wealth','debt'):d=workbook(key,b)
    elif key=='irs':d=irs(b)
    elif key=='cbp':d=cbp(b)
    else:d=finance(b)
    d.update(source=key,evidence=e,productionReady=False)
    write(OUT/(key+'.json'),d)
    return {k:v for k,v in d.items() if k not in ('rows','sheets','broadSectorCounts','columns')}
def main():
    keys=sys.argv[1:] or list(SOURCES)
    results={};errors={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for f,key in [(pool.submit(run,k),k) for k in keys]:
            try:results[key]=f.result();print(key,results[key],flush=True)
            except Exception as e:errors[key]=str(e);print(key,'FAILED',repr(e),flush=True)
    write(OUT/'receipt.json',{'results':results,'errors':errors})
    if not results:raise RuntimeError('all sources failed')
if __name__=='__main__':main()
