"""Census ACS 2024 five-year nationwide table files; source rows only, no extrapolation."""
import csv,json,hashlib,urllib.request,tempfile,io,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1]/'pilot'/'acs5-2024'
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
GROUPS=('B01001','B14001','B24080','C24010','B25080')
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'WealthAtlas public statistical research/1.0'}),timeout=120)
def collect(g):
    meta=f'https://api.census.gov/data/2024/acs/acs5/groups/{g}.json'
    url=f'https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-{g.lower()}.dat'
    with get(meta) as f:mb=f.read(20_000_000)
    m=json.loads(mb)['variables'];sha=hashlib.sha256();size=0
    with tempfile.TemporaryFile() as tmp:
        with get(url) as f:
            while b:=f.read(1024*1024):
                size+=len(b)
                if size>600_000_000:raise ValueError('source too large')
                sha.update(b);tmp.write(b)
        tmp.seek(0);r=csv.DictReader(io.TextIOWrapper(tmp,encoding='utf-8-sig'),delimiter='|')
        fields=[k for k in r.fieldnames if re.fullmatch(g+'_E[0-9]{3}',k)]
        assert fields and all(g+'_'+k[-3:]+'E' in m and k.replace('_E','_M') in r.fieldnames for k in fields)
        rows=[];seen=set();counts={};numeric=missing=moe=0
        for x in r:
            k=x['GEO_ID']
            if not re.fullmatch(r'(0100000US|0400000US\d{2}|0500000US\d{5})',k):continue
            level=k[:3];code=k.split('US')[1]
            if code and code[:2] not in STATES:continue
            assert k not in seen and None not in x;seen.add(k)
            vals=[]
            for col in fields:
                raw=[x[col],x[col.replace('_E','_M')]]
                v=[int(t) if re.fullmatch(r'\d+',t) else None for t in raw]
                numeric+=v[0] is not None;missing+=v[0] is None;moe+=v[1] is not None
                vals.append([*v,*raw])
            rows.append([k,vals]);counts[level]=counts.get(level,0)+1
        assert counts.get('010')==1 and counts.get('040')==51 and counts.get('050',0)>3000,counts
    out={'schema':'wealthatlas-acs-summary-file-v1','source':g,'productionReady':False,'period':'2020-2024','scope':'ACS five-year survey estimates; 90% margins of error retained. Source geography; no automatic boundary crosswalk. Overlapping population categories not additive. B25080 is owner-occupied housing value only, not net wealth.','fields':[{'id':k,'label':m[g+'_'+k[-3:]+'E']['label']} for k in fields],'rows':rows,'numericValues':numeric,'missing':missing,'marginOfErrorValues':moe,'geographyCounts':counts,'evidence':[{'url':url,'sha256':sha.hexdigest(),'bytes':size},{'url':meta,'sha256':hashlib.sha256(mb).hexdigest(),'bytes':len(mb)}]}
    ROOT.mkdir(parents=True,exist_ok=True);p=ROOT/(g+'.json');p.write_text(json.dumps(out,ensure_ascii=False,separators=(',',':'))+'\n')
    return {'table':g,'numericValues':numeric,'missing':missing,'marginOfErrorValues':moe,'geographyCounts':counts,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'sourceBytes':size}
def run(g):
    try:return collect(g)
    except Exception as e:return {'table':g,'error':repr(e)}
if __name__=='__main__':
    ROOT.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as ex:results=list(ex.map(run,GROUPS))
    (ROOT/'receipt.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results),flush=True)
    if all('error' in r for r in results):raise SystemExit(1)
