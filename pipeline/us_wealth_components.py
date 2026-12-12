"""Separate official wealth components; no inferred regional consolidated net wealth."""
import catalog_stage as c
from decimal import Decimal as D
from collections import Counter,defaultdict
from pathlib import Path
import base64,csv,io,zipfile,shutil,re
raw=c.R/'wealth-source-probe'
receipt=c.json.loads((raw/'receipt.json').read_bytes())
desc=c.json.loads(base64.b64decode(c.read('production/catalog/v1/index.json')['payload']))
assert desc['sequence']==5
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256']
c.M=c.json.loads(old);orig=c.json.loads(old);prior=c.M['numeric'];audit={};failures={}
names='Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming'.split('|')
codes='01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split()
state=dict(zip(names,codes))
def source(k,ext):
 b=(raw/(k+ext)).read_bytes();assert c.sha(b)==receipt[k]['sha256'];return b
def pensions():
 b=source('efa_pensions','.zip');s='catalog:FedEFAStatePension'
 with zipfile.ZipFile(io.BytesIO(b)) as z:
  f=next(n for n in z.namelist() if n.endswith('.csv'))
  allrows=list(csv.DictReader(io.TextIOWrapper(z.open(f),encoding='utf-8-sig')))
 rows=[];regions=set();n=0
 # Latest actual observation, plus 2012 and 2002 comparison benchmarks.
 for x in allrows:
  if x['Date'] not in ('2022','2012','2002'):continue
  g='USA' if x['Region']=='United States' else state[x['Region']]
  a,l,v=(D(x[k])*1000000 for k in ['Pension assets (millions)','Pension liabilities (millions)','Funding status (millions)'])
  assert abs(a-l-v)<D(1)
  if g=='USA' and x['Date']=='2022':assert a==5331065000000 and l==8648028000000
  regions.add(g);n+=1
  for k,w in [('planAssets',a),('pensionObligations',l),('fundingGap',v)]:
   rows.append([s+':'+g,x['Date'],k,str(w),'美联储官方估计（历史统计）',f+"; "+x['Region']+"; PBO basis"])
 assert len(regions)==52 and n==156
 c.add(s,'州及地方政府确定给付养老金资产负债（美联储EFA）',['wealth','assets','fiscal','geo'],['USA'],receipt['efa_pensions']['url'],'2002-2012-2022',c.sha(b),'美联储 EFA 养老金按州归属的资产、市值及预计给付义务；2022为最新源数据。CSV明确百万美元；2022全国53,310.65亿美元和86,480.28亿美元与官方无障碍表一致。非居民个人退休账户或政府全资产负债，不能与居民退休资产相加。',c.us_geo(s,state.values()),[('planAssets','养老金计划资产','USD','pension_plan_balance'),('pensionObligations','养老金预计给付义务','USD','pension_plan_balance'),('fundingGap','养老金资金缺口（资产减义务）','USD','pension_plan_balance')],rows)
 audit['pensions']={'stateAndDC':51,'country':1,'latest':'2022','periods':['2002','2012','2022'],'numeric':len(rows),'sourceSHA256':c.sha(b),'nationalAssets':5331065000000,'nationalLiabilities':8648028000000,'nationalGap':-3316963000000}
def housing():
 b=source('efa_housing','.csv');s='catalog:FedEFAHousingHistorical'
 rr=list(csv.DictReader(io.StringIO(b.decode('utf-8-sig'))));latest=max(x['Date'] for x in rr);assert latest=='2019:Q2'
 chosen=next(x for x in rr if x['Date']==latest);fields={k:v for k,v in state.items() if k in chosen};assert len(fields)==20
 items={'National':'USA',**fields};rows=[]
 for x in rr:
  if x['Date'] not in ('2001:Q1','2008:Q4','2019:Q2'):continue
  for key,g in items.items():
   v=D(x[key])*1000000000;assert v>=0
   rows.append([s+':'+g,x['Date'],'ownerHousingValue',str(v),'美联储官方估计（历史统计）','EFA Zillow/ACS; '+key+'; 原始十亿美元'])
 c.add(s,'自住房产市场总值历史基准（美联储EFA）',['wealth','assets','geo'],['USA'],receipt['efa_housing']['url'],'2001-2008-2019',c.sha(b),'自住房产市场总值，非净房屋权益，不扣按揭。仅20个最大州与全国；最后更新2019Q2。用于历史对照，不能与当前房产、建筑暴露重复相加。',c.us_geo(s,fields.values()),[('ownerHousingValue','自住房产市场总值（历史）','USD','owner_occupied_real_estate')],rows)
 audit['housing']={'stateCount':20,'latest':latest,'numeric':len(rows),'sourceSHA256':c.sha(b)}
def gov():
 b=source('gov2024','.zip');s='catalog:CensusGovDebtFY2024'
 with zipfile.ZipFile(io.BytesIO(b)) as z:
  pid=next(n for n in z.namelist() if n.endswith('Fin_PID_2024.txt'))
  data=next(n for n in z.namelist() if re.search(r'2024FinEstDAT.*\.txt$',n))
  units={};stateunits={};selected=[]
  for x in z.read(pid).decode('ascii').splitlines():
   g=x[:12];n=x[12:76].strip()
   if g[2] not in '01' or g[:2] not in codes:continue
   assert len(g)==12 and g.isdigit() and n and g not in units
   units[g]=n
   if g[2]=='0':stateunits[g[:2]]=g
  # Use 64V only (short-term debt outstanding; 49U was already embedded).
  seen=set()
  for x in z.read(data).decode('ascii').splitlines():
   g,k=x[:12],x[12:15]
   if g not in units or k!='64V':continue
   assert x[27:31]=='2024' and g not in seen;seen.add(g)
   flag=x[31:].strip();v=int(x[15:27]);assert flag in ('R','I','S','A','M','N')
   if flag in ('M','N'):continue
   selected.append((g,v*1000,flag))
  # Preserve government IDs (not county residents or all governments in the territory).
  used={g for g,v,f in selected};parentstates={g[:2] for g in used}
  geo=[[s+':USA',s,'USA','country',None,'美国','USA','unpartitioned']]
  geo+=[[s+':state:'+st,s,st,'state',s+':USA',names[codes.index(st)],'US-'+st,'unpartitioned'] for st in sorted(parentstates)]
  for g in sorted(used):geo.append([s+':'+g,s,g,'institution',s+':state:'+g[:2],units[g],None,'unpartitioned'])
  fdesc={'R':'官方报告','I':'官方插补','S':'替代来源','A':'官方调整'}
  rows=[[s+':'+g,'2024','shortTermDebt',v,fdesc[f],data+'; '+g+'; 64V; flag='+f] for g,v,f in selected]
  assert len(rows)>150
  c.add(s,'州及县政府短期债务余额（Census FY2024）',['wealth','fiscal','geo'],['USA'],receipt['gov2024']['url'],'2024',c.sha(b),'美国人口普查局2024年政府财政调查，64V期末短期债务，千美元换算。只取原表有值政府单位；缺失不视为零；政府单位与地理区域不同，非全部公共债务或政府净资产。49U已有，不重复导入。',geo,[('shortTermDebt','政府短期债务期末余额','USD','government_unit_finance')],rows)
  audit['government']={'stateGovernmentUnits':sum(g[2]=='0' for g in used),'countyGovernmentUnits':sum(g[2]=='1' for g in used),'numeric':len(rows),'flags':dict(Counter(f for _,_,f in selected)),'sourceSHA256':c.sha(b),'scope':'government units, no consolidation'}
def county_raw():
 # Capture government book net asset source for targeted next extraction.
 url='https://bythenumbers.sco.ca.gov/download/vikz-d9uc/application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
 b=c.get(url);assert b[:2]==b'PK'
 import openpyxl
 w=openpyxl.load_workbook(io.BytesIO(b),read_only=True,data_only=True)
 audit['california']={'url':url,'sha256':c.sha(b),'bytes':len(b),'sheets':[{ 'sheet':a.title,'header':[list(r) for r in a.iter_rows(min_row=1,max_row=3,values_only=True)]} for a in w if re.search('balance|position|noncurrent|assets|liabilit',a.title,re.I)]}
 (raw/'ca_counties_2025.xlsx').write_bytes(b)
def fdic_zero():
 # Complete census of FDIC-reported branches, not resident deposit accounts.
 # Exclude states with known code-boundary exceptions and any unknown geo.
 from fdic_sod import STATES
 pop=c.read('pilot/us-county-pop/latest-candidate.json');target=set(pop['counties']);r=c.read('pilot/fdic-sod/2026/receipt.json')
 assert r['branches']==75545 and r['retainedStates']==51 and not r['errors']
 result=[];excluded=[]
 for ab,st in STATES.items():
  if st in ('02','09','15','51'):continue
  j=c.read('pilot/fdic-sod/2026/'+ab+'.json')
  if any(x[3] is None or x[4] is None for x in j['rows']):excluded.append(ab);continue
  actual={x[3] for x in j['rows']}
  valid={x for x in target if x[:2]==st}
  if not actual<=valid:excluded.append(ab);continue
  for g in sorted(valid-actual):result.append((g,ab))
 audit['fdicZero']={'confirmedNoReportingBranch':len(result),'excludedStateCodes':excluded,'countyCodes':[g for g,ab in result],'scope':'no reporting branch in archived complete state snapshot; not resident money and existing primary coverage adapter does not count money binding. Do not count or publish as all monetary wealth.'}
 # No fabricated zero in app money totals; legitimate source-specific observation only.
 if result:
  s='catalog:FDICSODNoBranch2026';states={g[:2] for g,_ in result}
  geo=c.us_geo(s,states)+[[s+':'+g,s,g,'county',s+':'+g[:2],g,'US-'+g,'unpartitioned'] for g,_ in result]
  rows=[[s+':'+g,'2026-06-30','branchDeposit',0,'官方完整分行样本差集（零个申报分行）',ab+'; county '+g+'; 2026 SOD'] for g,ab in result]
  c.add(s,'FDIC无申报分行地区的分行账面存款',['money','geo'],['USA'],'https://api.fdic.gov/banks/sod','2026-06-30',c.sha(c.js(r)),'完整FDIC SOD州级记录差集；排除未知地理与异常边界。只表示该县没有申报的FDIC分行，分行账面存款合计为零；不表示居民没有存款或货币资产。',geo,[('branchDeposit','FDIC申报分行账面存款','USD','branch_deposit')],rows)
  c.M['catalog'][s]['primaryBindings']={s+':branchDeposit':{'role':'money','slot':'branchDeposit','basis':'FDIC:SOD:booked-branch-deposits','status':'official'}}
def run(fn):
 m=c.js(c.M)
 try:fn()
 except Exception as e:c.M=c.json.loads(m);failures[fn.__name__]=repr(e);print(fn.__name__,repr(e),flush=True)
for fn in (pensions,housing,gov,fdic_zero,county_raw):run(fn)
for k in ('metrics','releases','entries'):assert c.M[k][:len(orig[k])]==orig[k]
for k in ('directories','catalog'):assert all(c.M[k][s]==x for s,x in orig[k].items())
assert c.M['numeric']>prior
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/f'{h}.json').write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
rec={'previousSequence':5,'manifestSHA256':h,'manifestBytes':len(b),'numeric':c.M['numeric'],'rows':c.M['rows'],'newNumeric':c.M['numeric']-prior,'objects':len(refs),'sources':len(c.M['catalog']),'metrics':len(c.M['metrics']),'audit':audit,'failures':failures,'GEOWEALTH':receipt['geowealth'],'boundary':'No public complete regional cross-region claims or full consolidated balance sheets identified; stop aggregate proxy models. All components independent; no social net wealth coverage increment.'}
(c.R/'pilot/us-wealth-components-receipt.json').write_bytes(c.js(rec)+b'\n')
art=c.R/'wealth-components-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps({k:v for k,v in rec.items() if k!='audit'}),flush=True)
