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
def stats(z):
 if not z:return None
 a=sorted(abs(p-v)/v for p,v in z if v>0)
 return {'n':len(a),'WAPE':sum(abs(p-v) for p,v in z)/sum(v for p,v in z),'p90APE':a[math.ceil(.9*len(a))-1]}
# Each task prepares its own data, then commits to the manifest sequentially.
def industry_inputs():
 d,m=industry();keys={a[0]:i for i,a in enumerate(d['metrics'])};years={int(y):i for i,y in enumerate(d['periods'])}
 gs=sorted(k for k in target if k[:2] in STATES-{'02','09','15','51'} and k in d['rows'] and d['geography'][k][1]=='US-'+k)
 def val(g,l,y):
  if g not in d['rows'] or y not in years:return None
  x,f=d['rows'][g][keys[l]];i=years[y]
  return float(x[i])*1000 if x[i] is not None and f[i]=='0' else None
 prev={}
 for e in c.M['entries']:
  if e['source'] not in ('catalog:BEACountyCoreEst2025','catalog:BEACountyLagEst2025'):continue
  l=e['metric'].rsplit(':',1)[1]
  for p in e['parts']:
   for row in c.json.loads(gzip.decompress((c.OUT/p['path']).read_bytes()))['rows']:
    g=row[1].rsplit(':',1)[1];assert (g,l) not in prev;prev[g,l]=float(row[6])
 assert len(prev)==3646
 return d,m,gs,val,prev
# Private-sector NAICS concordance; BEA sector 83 government excluded.
NAICS=dict(zip('3 6 10 11 12 34 35 36 45 51 56 60 64 65 69 70 76 79 82'.split(),'11 21 22 23 31-33 42 44-45 48-49 51 52 53 54 55 56 61 62 71 72 81'.split()))
def sector_model():
 d,m,gs,val,prev=industry_inputs();gset=set(gs);codes={v:k for k,v in NAICS.items()}
 # Fetch only relevant annual slices, not entire all-industry archive.
 def one(pair):
  y,code=pair;url=f'https://data.bls.gov/cew/data/api/{y}/a/industry/{code.replace("-","_")}.csv'
  try:
   raw=fetch(url,18);out={};rr=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
   assert {'area_fips','own_code','industry_code','disclosure_code','total_annual_wages','annual_avg_emplvl'}<=set(rr.fieldnames or [])
   for z in rr:
    g=z['area_fips'];l=codes[code]
    if g not in gset or z['own_code']!='5' or z['industry_code']!=code or z['disclosure_code'].strip():continue
    w=int(z['total_annual_wages']);n=int(z['annual_avg_emplvl'])
    if w>0 and n>0:out[g,l]=(w,n)
   return y,code,out,{'url':url,'sha256':c.sha(raw),'rows':len(out)}
  except Exception as e:return y,code,{}, {'url':url,'error':repr(e)}
 wages={2024:{},2025:{}};evidence=[]
 with ThreadPoolExecutor(max_workers=6) as ex:
  for y,code,rows,rec in ex.map(one,[(y,k) for y in (2024,2025) for k in codes]):
   wages[y].update(rows);evidence.append(rec)
 # Always reuse earlier archived CBP (2023) as independently dated proxy/fallback.
 receipt=c.read('pilot/us-bulk-gaps/receipt.json')['results']['cbp'];raw=(c.R/receipt['rawPath']).read_bytes();assert c.sha(raw)==receipt['evidence']['sha256']
 cbp={}
 with zipfile.ZipFile(io.BytesIO(raw)) as z:
  name=next(k for k in z.namelist() if k.lower().endswith(('.txt','.csv')))
  rr=csv.DictReader(io.TextIOWrapper(z.open(name),encoding='latin1'))
  for item in rr:
   a={k.lower():v.strip() for k,v in item.items() if k};g=a.get('fipstate','')+a.get('fipscty','');code=a.get('naics','').rstrip('-/')
   # CBP high-level aggregate convention e.g. 31---- (manufacturing).
   code={'31':'31-33','44':'44-45','48':'48-49'}.get(code,code)
   l=codes.get(code)
   if not l or g not in gset:continue
   # CBP data may be perturbed; exclude explicit suppression; retain noise-flagged values only for model inputs.
   if a.get('empflag','') or a.get('emp_nf','') in ('D','S') or a.get('ap_nf','') in ('D','S'):continue
   try:w=int(a['ap'])*1000;n=int(a['emp'])
   except (KeyError,ValueError):continue
   if w>0 and n>0:cbp[g,l]=(w,n)
 # State benchmark ratio estimated from other disclosed counties in the same state and year,
 # leave-one-county-out for observed validation, with a minimum number of peers.
 def prediction(g,l,y,which):
  xs=wages[y] if which=='qcew' else cbp
  x=xs.get((g,l))
  if not x:return
  totals=aggregates[which,y,l,g[:2]]
  actual=val(g,l,y)
  a,w,n,k=totals
  if actual is not None and actual>0:a-=actual;w-=x[0];n-=x[1];k-=1
  if k<8 or min(a,w,n)<=0:return
  return [x[0]*a/w,x[1]*a/n]
 aggregates=defaultdict(lambda:[0,0,0,0])
 for which in ('qcew','cbp'):
  for y in (2024,2025):
   xs=wages[y] if which=='qcew' else cbp
   for (g,l),(w,n) in xs.items():
    a=val(g,l,y)
    if a is None or a<=0:continue
    b=aggregates[which,y,l,g[:2]];b[0]+=a;b[1]+=w;b[2]+=n;b[3]+=1
 def size(v):return 'small' if v<1e7 else 'medium' if v<1e8 else 'large'
 cal=defaultdict(lambda:[[],[]]);test=defaultdict(lambda:[[],[]]);cand=defaultdict(list)
 for which in ('qcew','cbp'):
  for y,out in [(2024,cal),(2025,test)]:
   xs=wages[y] if which=='qcew' else cbp
   for g,l in xs:
    ps=prediction(g,l,y,which)
    if not ps:continue
    k=(which,l,size(ps[0]));actual=val(g,l,y)
    if actual is not None and actual>0:
     for i,p in enumerate(ps):out[k][i].append((p,actual))
    elif y==2025 and actual is None and (g,l) not in prev:cand[k].append((g,ps))
 accepted={};groups={}
 for k,cs in sorted(cand.items()):
  a=[stats(x) for x in cal[k]];b=[stats(x) for x in test[k]]
  i=min(range(2),key=lambda i:a[i]['WAPE'] if a[i] else math.inf)
  if not a[i] or not b[i] or min(a[i]['n'],b[i]['n'])<100 or max(a[i]['WAPE'],b[i]['WAPE'])>.15 or max(a[i]['p90APE'],b[i]['p90APE'])>.30:continue
  groups[':'.join(k)]={'model':i,'cal2024':a[i],'holdout2025':b[i]}
  for g,ps in cs:
   if min(ps)<=0 or max(ps)/min(ps)>1.25:continue
   f={'g':g,'line':k[1],'value':round(ps[i]),'source':k[0],'group':k[2],'model':i,'holdout':b[i]}
   z=accepted.get((g,k[1]))
   if not z or (f['source']=='qcew' and z['source']!='qcew'):accepted[g,k[1]]=f
 by=defaultdict(list)
 for (g,l),f in accepted.items():by[g].append(f)
 rs=[];used=set();ls=set();s='catalog:BEACountyPayrollEst2025'
 for g,items in sorted(by.items()):
  total=val(g,'1',2025);known=sum(val(g,l,2025) or 0 for l in SECTORS)+sum(prev.get((g,l),0) for l in SECTORS)
  if total is None or known+sum(f['value'] for f in items)>total+10500:continue
  for f in items:
   l=f['line'];assert (g,l) not in prev and val(g,l,2025) is None
   rs.append([s+':'+g,'2025',l,f['value'],'估算：工资/就业代理留出验证，非官方公布值',c.json.dumps(f,separators=(',',':'))]);used.add(g);ls.add(l)
 audit['industry']={'sourceCoverage':{'qcew2024':len(wages[2024]),'qcew2025':len(wages[2025]),'cbp2023':len(cbp)},'sourceReceipts':evidence,'cbpSHA256':receipt['evidence']['sha256'],'groups':groups,'candidateCells':len({(g,k[1]) for k,cs in cand.items() for g,_ in cs}),'newCells':len(rs),'counties':len(used),'priorExcluded':len(prev),'byProxy':dict(Counter(c.json.loads(x[5])['source'] for x in rs))}
 if rs:
  geo=c.us_geo(s,{x[:2] for x in used})+[[s+':'+x,s,x,'county',s+':'+x[:2],d['geography'][x][0],'US-'+x,'unpartitioned'] for x in sorted(used)]
  c.add(s,'美国县产业增加值（就业与工资代理估算）',['production','industry','geo'],['USA'],m['sourceURL'],'2025-payroll-v1',m['sourceSHA256'],'用独立QCEW私营行业工资/就业或已归档CBP2023作为代理，同行业同州已披露县的生产率校准；2024选择，2025留一县验证；排除既有估计和官方值，县GDP约束。被抑制值误差未知，CBP时间差和覆盖范围影响估计。原始代理证据见批次回执。',geo,[(l,SECTORS[l]+'（估算）','USD','annual_flow_estimate') for l in sorted(ls,key=int)],rs)
  c.M['catalog'][s]['primaryBindings']={s+':'+l:{'role':'industry','slot':'bea:'+l,'basis':'BEA:CAGDP2','status':'estimate'} for l in ls}
def wealth_research():
 # Existing IRS county return data give asset-specific income proxies; use direct state
 # reported aggregate rows where available, not sum suppressed county reports.
 rec=c.read('pilot/us-bulk-gaps/receipt.json')['results']['irs'];raw=gzip.decompress((c.R/rec['rawPath']).read_bytes());assert c.sha(raw)==rec['evidence']['sha256']
 rr=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')));fields=set(rr.fieldnames or [])
 needed={'STATEFIPS','COUNTYFIPS','A00300','A00600','A01000','A00100','A00200','N1'};assert needed<=fields,sorted(fields)[:30]
 state={};county={}
 for x in rr:
  st=x['STATEFIPS'].zfill(2);co=x['COUNTYFIPS'].zfill(3)
  if st not in STATES:continue
  try:
   v={k:float(x[k])*1000 for k in ['A00300','A00600','A01000','A00100','A00200']};v['returns']=float(x['N1'])
  except ValueError:continue
  if co=='000':state[st]=v
  elif st+co in target:county[st+co]=v
 # If source omits state totals, use covered county subtotal only, note exclusions.
 for st in STATES:
  if st not in state:
   z=[v for g,v in county.items() if g[:2]==st]
   if z:state[st]={k:sum(v[k] for v in z) for k in z[0]}
 j=c.read('pilot/us-sipp-household/2024.json')['states'];common=sorted(set(j)&set(state))
 def proxies(a):
  return {'interest':a['A00300'],'dividends':a['A00600'],'capitalIncome':max(0,a['A00300'])+max(0,a['A00600'])+max(0,a['A01000']),'agi':a['A00100'],'wages':a['A00200'],'returns':a['returns']}
 pairs={'THVAL_BANK':['interest','agi','returns'],'THVAL_STMF':['dividends','capitalIncome','agi'],'THVAL_RET':['wages','agi','returns'],'THVAL_BUS':['capitalIncome','agi'],'THDEBT_AST':['agi','wages','returns'],'THNETWORTH':['capitalIncome','agi','wages','returns']}
 out={}
 for k,choices in pairs.items():
  out[k]={}
  for proxy in choices:
   samples=[(g,proxies(state[g])[proxy],j[g]['totalsUSD'][k]) for g in common if proxies(state[g])[proxy]>0 and j[g]['totalsUSD'][k]>0]
   z=[]
   for g,x,y in samples:
    totalY=sum(yy for gg,xx,yy in samples if gg!=g);totalX=sum(xx for gg,xx,yy in samples if gg!=g)
    if totalX>0:z.append((x*totalY/totalX,y))
   out[k][proxy]=stats(z)
 audit['wealthResearch']={'stateCount':len(common),'countyInputCount':len(county),'sourceSHA256':rec['evidence']['sha256'],'holdout':out,'scope':'state leave-one-out of 2024 SIPP household assets using 2023 IRS filing-address income; not county validation, not social net wealth. No current county household or all-sector estimate promoted.','unidentified':['cross-region financial claims','full business/government nonfinancial assets','ownership allocation of public and private equity'],'newSocialNetWealthSlots':0}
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
 assert len(used)>2900 and len(versions)==1 and '1.20' in next(iter(versions)),(len(used),versions)
 c.add(s,'FEMA县级建筑物暴露价值（非社会净财富）',['wealth','assets','geo'],['USA'],url,'2025-NRI-v1.20',c.sha(c.js(hashes)),'FEMA NRI 1.20.0（2025年12月版）BUILDVALUE；建筑暴露价值为模型估计，不能当成市场价值、折旧后净资本或社会净财富；与住宅市场估值重叠，不相加。仅提供地区资产基础及后续模型独立对照；AK/CT边界隔离。证据哈希为原始响应哈希集合。',c.us_geo(s,{x[:2] for x in used})+geo,[('buildingExposureValue','建筑物暴露价值（FEMA模型）','USD','building_exposure_value')],rows)
 audit['building']={'source':url,'hashes':hashes,'versions':list(versions),'rawRows':len(records),'countyFacts':len(rows),'excluded':dict(excluded),'scope':'physical asset exposure only; no net wealth slot, no duplicate addition to housing'}
def market():
 # The two independent large-manager holdings reports identify Q3 unadjusted
 # closing-price evidence, without commercial quote redistribution.
 funds=[('Vanguard','https://www.sec.gov/Archives/edgar/data/2100119/000210011926001711/13F_0002100119_20260930.xml'),('Truist','https://www.sec.gov/Archives/edgar/data/92230/000009223026000130/STI13FSep2026_Without_OS.xml'),('Fund2022297','https://www.sec.gov/Archives/edgar/data/2022297/000202229726000010/S13F26Q3_FCDQ_20261116_VF.xml')]
 companies=[('aal','AAL','American Airlines',6201,'02376R102'),('adm','ADM','Archer Daniels Midland',7084,'039483102'),('ba','BA','Boeing',12927,'097023105'),('blkk','BLK','BlackRock',2012383,'09290D101'),('cvs','CVS','CVS Health',64803,'126650100'),('dal','DAL','Delta Air Lines',27904,'247361702'),('hlt','HLT','Hilton',1585689,'43300A203'),('mar','MAR','Marriott',1048286,'571903202'),('mckesson','MCK','McKesson',927653,'58155Q103'),('pfe','PFE','Pfizer',78003,'717081103'),('pld','PLD','Prologis',1045609,'74340W103'),('ual','UAL','United Airlines',100517,'910047109'),('unp','UNP','Union Pacific',100885,'907818108')]
 # FDX/ACN different fiscal quarters; UPS unlisted class A must be counted separately. Excluded.
 prices=defaultdict(dict);errors={};cusips={x[4] for x in companies};period='2026-09-30'
 for label,url in funds:
  try:
   raw=fetch(url,22);root=ET.fromstring(raw);hs=c.sha(raw)
   for t in root.findall('.//{*}infoTable'):
    def v(k):return t.findtext('.//{*}'+k,default='').strip()
    cusip=v('cusip')
    if cusip not in cusips or v('putCall') or v('sshPrnamtType')!='SH':continue
    n=int(v('sshPrnamt'));value=int(v('value'))
    if n<1000 or value<=0:continue
    prices[cusip].setdefault(label,[]).append({'value':value,'shares':n,'url':url,'sha256':hs,'issuer':v('nameOfIssuer'),'class':v('titleOfClass')})
  except Exception as e:errors[label]=repr(e)
 rows=[];g=[];receipts=[];s='catalog:SECEquity2026Q3'
 for ident,ticker,name,cik,cusip in companies:
  observations=[]
  for fund,rs in prices[cusip].items():
   v=sum(x['value'] for x in rs);n=sum(x['shares'] for x in rs);observations.append((fund,D(v)/D(n),rs))
  if len(observations)<2:continue
  ps=[p.quantize(D('.01')) for _,p,_ in observations]
  if max(ps)!=min(ps) or min(ps)<1:continue
  p=ps[0];url=f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010}.json'
  try:
   raw=fetch(url,20);q=c.json.loads(raw);assert q['cik']==cik;facts=q['facts']['us-gaap']
   def exact(tag):
    a=facts.get(tag,{}).get('units',{}).get('shares',[])
    a=[x for x in a if x.get('end')==period and x.get('form')=='10-Q' and x.get('val',0)>0 and x.get('filed','')<='2026-12-13']
    vals={x['val'] for x in a}
    return (next(iter(vals)),a) if len(vals)==1 else None
   a=exact('CommonStockSharesOutstanding')
   if a:n,evidence=a;basis='CommonStockSharesOutstanding'
   else:
    i=exact('CommonStockSharesIssued');t=exact('TreasuryStockShares')
    if not i or not t or i[0]<=t[0]:continue
    n=i[0]-t[0];evidence=i[1]+t[1];basis='CommonStockSharesIssued minus TreasuryStockShares'
   if not 1e6<n<2e10:continue
   v=p*n;detail={'quarterEnd':period,'priceUSD':str(p),'shares':n,'shareBasis':basis,'shareFactsURL':url,'shareFactsSHA256':c.sha(raw),'shareEvidence':evidence,'fundReports':[{'name':f,'ratio':str(pp),'rows':rr} for f,pp,rr in observations],'cusip':cusip}
   g.append([s+':'+ident,s,ticker,'institution',s+':USA',name,'source:issuer:'+ident,'unpartitioned'])
   rows.append([s+':'+ident,period,'commonMarketCap',str(v),'历史披露推算：同日普通股价格×期末股数',c.json.dumps(detail,separators=(',',':'))]);receipts.append({'id':ident,'marketCap':str(v),'priceUSD':str(p),'shares':n})
  except Exception as e:errors[ident]=repr(e)
 audit['market']={'historicalRows':len(rows),'issuers':receipts,'fundSources':{k:len(v) for k,v in prices.items()},'errors':errors,'period':period,'currentGapClosed':0,'scope':'quarter-end historical snapshot, never current December price; distinct CUSIPs and independent funds; three incompatible issuers excluded'}
 if rows:
  c.add(s,'SEC 2026三季度末普通股历史市值',['enterprise','market'],['USA'],'https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets',period,c.sha(c.js(receipts)),'2026-09-30 同日两家以上基金13F普通股持仓金额/股数推导价格，SEC公司财报同日普通股数；历史值独立显示，不冒充12月当前值；逐行保留原始申报与证据。',[[s+':USA',s,'USA','country',None,'美国','USA','unpartitioned']]+g,[('commonMarketCap','普通股历史市值','USD','market_cap_historical')],rows)
  c.M['catalog'][s]['primaryBindings']={s+':commonMarketCap':{'role':'company','slot':'cap','basis':'common-equity-market-cap','status':'historical'}}
def run(fn):
 before=c.js(c.M)
 try:fn()
 except Exception as e:c.M=c.json.loads(before);failures[fn.__name__]=repr(e);print(fn.__name__,repr(e),flush=True)
# Prioritize direct wealth research, then independent industry and market.
for fn in (wealth_research,building,sector_model,market):run(fn)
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
