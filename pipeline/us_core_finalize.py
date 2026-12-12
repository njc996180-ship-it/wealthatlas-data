"""US-only core work: independently grounded sector estimates and wealth components.
Never promote household or replacement values to consolidated social wealth."""
import catalog_stage as c
from us_derived import industry,SECTORS
from collections import defaultdict,Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
import base64,csv,gzip,io,math,re,shutil,statistics,zipfile,urllib.request,urllib.parse,xml.etree.ElementTree as ET
env=c.read('production/catalog/v1/index.json');desc=c.json.loads(base64.b64decode(env['payload']))
assert desc['sequence']==4
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256']
c.M=c.json.loads(old);original=c.json.loads(old);prior=c.M['numeric'];audit={};failures={}
pop=c.read('pilot/us-county-pop/latest-candidate.json');target=set(pop['counties'])
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
def save(name,obj):
 (c.R/'pilot'/name).write_bytes(c.js(obj)+b'\n')
def fetch(url,timeout=35):
 req=urllib.request.Request(url,headers={'User-Agent':'WealthAtlas public data research contact wealthatlas-data@users.noreply.github.com','Accept':'*/*'})
 with urllib.request.urlopen(req,timeout=timeout) as f:return f.read()

# Resume the already staged industry result, not the successful source/model jobs.
receipt=c.read('pilot/us-core-focus-receipt.json')
assert receipt['previousSequence']==4 and receipt['manifestSHA256']=='76d60d43405699ded204d615b62558d9e88d9ec88d83a072b1a4287ff1d8671b'
b=(c.OUT/'manifests'/f"{receipt['manifestSHA256']}.json").read_bytes()
assert c.sha(b)==receipt['manifestSHA256']
c.M=c.json.loads(b);audit=receipt['audit'];failures=receipt['failures']
def building():
 # Version-specific FEMA bulk export; fallback to official hosted layer only if it exposes the same version.
 url='https://www.fema.gov/about/reports-and-data/openfema/nri/v120/NRI_Table_Counties.zip'
 records=[];hashes=[]
 try:
  raw=fetch(url,40);hashes.append(c.sha(raw))
  with zipfile.ZipFile(io.BytesIO(raw)) as z:
   name=next(k for k in z.namelist() if k.lower().endswith('counties.csv'))
   rr=csv.DictReader(io.TextIOWrapper(z.open(name),encoding='utf-8-sig'))
   assert {'STCOFIPS','COUNTY','BUILDVALUE','NRI_VER'}<=set(rr.fieldnames or [])
   records=list(rr)
 except Exception as e:
  print('FEMA bulk failed',repr(e));url='https://services.arcgis.com/XG15cJAlne2vxtgt/arcgis/rest/services/National_Risk_Index_County_Expected_Annual_Loss_Rating_Composite/FeatureServer/0/query';hashes=[]
  params={'where':'1=1','outFields':'STCOFIPS,COUNTY,BUILDVALUE,NRI_VER','returnGeometry':'false','f':'json','orderByFields':'STCOFIPS','resultRecordCount':1000}
  for offset in range(0,5000,1000):
   raw=fetch(url+'?'+urllib.parse.urlencode({**params,'resultOffset':offset}),25);hashes.append(c.sha(raw));q=c.json.loads(raw);assert 'features' in q,q.get('error')
   records.extend(x['attributes'] for x in q['features'])
   if not q.get('exceededTransferLimit'):break
 assert len(records)>=3100,len(records)
 s='catalog:FEMA2025BuildingValue';rows=[];geo=[];used=set();excluded=Counter();versions=set()
 for x in records:
  g=str(x['STCOFIPS']).zfill(5);versions.add(str(x['NRI_VER']))
  if g not in target or g[:2] not in STATES-{'02','09'}:excluded['boundary_or_outside']+=1;continue
  v=D(str(x['BUILDVALUE']))
  if not v.is_finite() or v<=0:excluded['invalid']+=1;continue
  assert g not in used;used.add(g)
  geo.append([s+':'+g,s,g,'county',s+':'+g[:2],str(x['COUNTY']),'US-'+g,'unpartitioned'])
  rows.append([s+':'+g,'2025','buildingExposureValue',str(v),'FEMA官方发布的建筑暴露价值模型估计',g+'; NRI_VER='+str(x['NRI_VER'])])
 assert len(used)>2900 and len(versions)==1 and next(iter(versions)) in ('December 2025','1.20.0'),(len(used),versions)
 c.add(s,'FEMA县级建筑物暴露价值（非社会净财富）',['wealth','assets','geo'],['USA'],url,'2025-NRI-v1.20',c.sha(c.js(hashes)),'FEMA NRI 1.20.0（2025年12月版）BUILDVALUE；建筑暴露价值为模型估计，不能当成市场价值、折旧后净资本或社会净财富；与住宅市场估值重叠，不相加。仅提供地区资产基础及后续模型独立对照；AK/CT边界隔离。证据哈希为原始响应哈希集合。',c.us_geo(s,{x[:2] for x in used})+geo,[('buildingExposureValue','建筑物暴露价值（FEMA模型）','USD','building_exposure_value')],rows)
 audit['building']={'source':url,'hashes':hashes,'versions':list(versions),'rawRows':len(records),'countyFacts':len(rows),'excluded':dict(excluded),'scope':'physical asset exposure only; no net wealth slot, no duplicate addition to housing'}

def verified_market():
 j=c.read('pilot/us-sec-2026q3-verified.json');s='catalog:SECEquity2026Q3';rows=[];geo=[];results=[]
 for ident,ticker,cusip,av,an,bs,n,url,basis in j['rows']:
  bv=sum(x[0] for x in bs);bn=sum(x[1] for x in bs)
  pa=(D(av)/D(an)).quantize(D('.01'));pb=(D(bv)/D(bn)).quantize(D('.01'))
  assert pa==pb and pa>0 and n>0
  assert abs(D(av)-pa*an)<=D(an)*D('.005') and abs(D(bv)-pb*bn)<=D(bn)*D('.005')
  detail={'cusip':cusip,'priceUSD':str(pa),'shares':n,'basis':basis,'10Q':url,'fundA':{'url':j['fundA'],'value':av,'shares':an},'fundB':{'url':j['fundB'],'rows':bs},'transcription':'SEC rendered filing tables, manual checked'}
  v=str(pa*n)
  rows.append([s+':'+ident,j['period'],'commonMarketCap',v,'历史估算：两份SEC持仓申报同日价格×同日普通股数',c.json.dumps(detail,separators=(',',':'))])
  geo.append([s+':'+ident,s,ticker,'institution',s+':USA',ticker,'source:issuer:'+ident,'unpartitioned'])
  results.append({'id':ident,'priceUSD':str(pa),'shares':n,'marketCap':v})
 c.add(s,'SEC 2026三季度末普通股历史市值',['enterprise','market'],['USA'],j['fundA'],j['period'],c.sha(c.js(j)),'两份独立13F公开持仓申报与同日10-Q普通股数；历史估算，非12月实时值。原自动接口403，使用核对过的申报表数值。',[[s+':USA',s,'USA','country',None,'美国','USA','unpartitioned']]+geo,[('commonMarketCap','普通股历史市值','USD','market_cap_historical')],rows)
 c.M['catalog'][s]['primaryBindings']={s+':commonMarketCap':{'role':'company','slot':'cap','basis':'common-equity-market-cap','status':'historical'}}
 audit['market']['historicalRows']=len(rows);audit['market']['issuers']=results;audit['market']['fallback']='SEC rendered reports cross-checked'
try:
 building();failures.pop('building',None)
except Exception as e:failures['building']=repr(e)
verified_market()
for k in ('metrics','releases','entries'):assert c.M[k][:len(original[k])]==original[k]
for k in ('directories','catalog'):assert all(c.M[k][s]==x for s,x in original[k].items())
b=c.js(c.M);h=c.sha(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
receipt={'previousSequence':desc['sequence'],'manifestSHA256':h,'manifestBytes':len(b),'numeric':c.M['numeric'],'rows':c.M['rows'],'newNumeric':c.M['numeric']-prior,'objects':len(refs),'sources':len(c.M['catalog']),'metrics':len(c.M['metrics']),'audit':audit,'failures':failures}
save('us-core-focus-receipt.json',receipt)
art=c.R/'us-core-focus-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
if c.M['numeric']>prior:
 (c.OUT/'manifests'/f'{h}.json').write_bytes(b)
 shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
 for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps({k:v for k,v in receipt.items() if k!='audit'}),flush=True)
