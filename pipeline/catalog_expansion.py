"""Data-only catalogue expansion. Preserve all prior immutable entries."""
import catalog_stage as c
import json, collections, math, re
from decimal import Decimal
from pathlib import Path
base=json.loads((c.OUT/'index.json').read_bytes())
import base64
desc=json.loads(base64.b64decode(base['payload']))
assert desc['sequence']==1
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256']
c.M=json.loads(old);old_count=c.M['numeric']
fail={};added={}
def run(fn):
 before=c.js(c.M)
 try:
  fn()
  added[fn.__name__]=c.M['numeric']-json.loads(before)['numeric']
 except Exception as e:
  c.M=json.loads(before);fail[fn.__name__]=repr(e);print(fn.__name__,repr(e))
def local_geo(s,codes,guard):
 states={k[:2] for k in codes if k!='USA'}
 geo=c.us_geo(s,states)
 for k in sorted(codes):
  if len(k)==5:
   geo.append([s+':'+k,s,k,'county',s+':'+k[:2],'FIPS '+k,('US-'+k) if guard(k) else 'source:'+k,'unpartitioned'])
 return geo
def acs():
 j=c.read('pilot/us-local-wealth/acs-income-inputs.json');s='catalog:ACSIncome2024'
 specs=[('aggregateHouseholdIncomeUSD','家庭年度收入总额','USD','survey_estimate'),('incomeMOE90','收入总额90%误差幅度','USD','survey_margin_of_error'),('households','家庭户数','count','survey_estimate'),('householdsMOE90','家庭户数90%误差幅度','count','survey_margin_of_error'),('householdsIncome200kPlus','年收入20万美元以上家庭户数','count','survey_estimate'),('highIncomeMOE90','高收入家庭户数90%误差幅度','count','survey_margin_of_error')]
 assert [x[0] for x in specs]==j['columns'];rows=[];codes=set()
 for raw,vs in j['rows']:
  k=raw.split('US')[-1] or 'USA';assert k=='USA' or re.fullmatch(r'\d{2}|\d{5}',k)
  codes.add(k)
  for (f,_,_,kind),v in zip(specs,vs):
   assert v is None or v>=0
   if v is not None:rows.append([s+':'+k,j['period'],f,v,'官方ACS五年调查'+('误差幅度' if kind.endswith('error') else '估计'),raw+' '+f])
 assert len(codes)==3196 and len(rows)==19176
 c.add(s,'家庭收入及调查误差（ACS）',['wealth','population','geo'],['USA'],j['sources'][0]['url'],j['period'],j['sources'][0]['sha256'],'2020–2024 ACS五年调查，收入不是资产存量。B19025及B19001原表；第二原表SHA256 '+j['sources'][1]['sha256']+'；县使用源代码，阿拉斯加及康涅狄格边界不自动对齐。',local_geo(s,codes,lambda k:k[:2] not in ('02','09')),specs,rows)
def debt():
 j=c.read('pilot/us-county-debt/latest-and-2024.json');s='catalog:FedCountyDebtRanges'
 specs=[('lower','债务收入比区间下界','ratio','published_interval_bound'),('upper','债务收入比区间上界','ratio','published_interval_bound')]
 rows=[];codes=set()
 for y,q,k,lo,hi in j['rows']:
  assert re.fullmatch(r'\d{5}',k) and (lo is None or lo>=0) and (hi is None or hi>=0) and (lo is None or hi is None or lo<=hi)
  # Source county names are not asserted to match a new boundary.
  codes.add(k)
  for f,v in [('lower',lo),('upper',hi)]:
   rows.append([s+':'+k,y+'Q'+q,f,v,'官方公布区间边界' if v is not None else '开放区间，无有限边界',k+' '+y+'Q'+q])
 assert len(j['rows'])==6260
 c.add(s,'家庭债务收入比区间（美联储）',['wealth','money','geo'],['USA'],j['source']['url'],'2024Q4-2025Q4',j['source']['sha256'],'家庭债务收入比原始公布区间，不是债务金额，不是点估计；缺失边界不是零。仅在源县代码可比时链接APP地区，阿拉斯加、康涅狄格隔离。',local_geo(s,codes,lambda k:k[:2] not in ('02','09')),specs,rows)
def brr():
 j=c.read('pilot/us-sipp-household/2024-brr.json');s='catalog:SIPP2024WealthPrecision'
 labels={'THVAL_AST':'家庭总资产','THDEBT_AST':'家庭总债务','THNETWORTH':'家庭净财富','THVAL_HOME':'家庭主要住宅资产','THDEBT_HOME':'家庭主要住宅债务','THEQ_HOME':'家庭主要住宅净值'}
 cols=[('estimateUSD','估计值'),('standardErrorUSD','标准误'),('lo','90%区间下界'),('hi','90%区间上界')]
 specs=[(k+':'+f,n+'·'+label,'USD','household_survey_estimate' if f=='estimateUSD' else 'survey_uncertainty') for k,n in labels.items() for f,label in cols]
 rows=[]
 for g,a in {'USA':j['national'],**j['states']}.items():
  for k in labels:
   x=a[k];lo,hi=x['ci90USD'];assert lo<=x['estimateUSD']<=hi and x['standardErrorUSD']>=0
   for f,v in [('estimateUSD',x['estimateUSD']),('standardErrorUSD',x['standardErrorUSD']),('lo',lo),('hi',hi)]:
    rows.append([s+':'+g,j['period'],k+':'+f,v,'家庭调查加权估计；相对标准误 '+str(round(x['relativeSE']*100,2))+'%',k+'; Fay BRR 240'])
 assert len(rows)==1248
 c.add(s,'家庭资产负债与抽样不确定性（SIPP）',['wealth','money','geo'],['USA'],j['sources'][0]['url'],j['period'],j['sources'][0]['sha256'],'2024年末家庭样本加权估计，非社会净财富；'+j['method']+'；重复权重原文件SHA256 '+j['sources'][1]['sha256']+'；高相对标准误不可解释为精确州总额。',c.us_geo(s,j['states']),specs,rows)
def pensions():
 j=c.read('pilot/us-pensions/2025.json');s='catalog:PublicPensionUnits2025'
 labels={'RJ01':'计划成员数','RP01':'受托净头寸','RP15':'养老金总负债','RP16':'养老金净负债','RX01':'投资收益','RX40':'福利支出','RZ01':'现金与投资','RZ10':'现金与短期投资','RZ90':'长期投资'}
 st=dict(zip("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(),"01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56".split()))
 specs=[(k,v,'count' if k=='RJ01' else 'USD','pension_unit_statistic') for k,v in labels.items()]
 plans={};rows=[]
 for pid,name,state,gov,item,value,edit,flag,weight,line in j['rows']:
  assert state in st and item in labels
  g=[s+':plan:'+pid,s,pid,'institution',s+':'+st[state],name,'source-plan:'+pid,'unpartitioned']
  assert pid not in plans or plans[pid]==g;plans[pid]=g
  rows.append([g[0],str(j['year']),item,value,'原表编辑标志 '+edit+' / 来源标志 '+flag,'原行 '+str(line)+'；政府类型 '+gov+'；原表权重 '+weight])
 assert len(rows)==14254 and len(plans)==1949
 c.add(s,'公共养老金计划原表（Census）',['wealth','fiscal','money','geo'],['USA'],j['source']['url'],str(j['year']),j['source']['sha256'],j['scope']+' 原始单位金额及成员数，保留编辑标志、来源标志和抽样权重；不当作县居民财富或完整加权负债。',c.us_geo(s,st.values())+list(plans.values()),specs,rows)
def wdi_more():
 names={x['id']:x['name'] for x in json.loads(c.get('https://api.worldbank.org/v2/country?format=json&per_page=400'))[1] if x['region']['id']!='NA'}
 specs={'NV.IND.MANF.CD':('制造业增加值（现价美元）','USD','annual_flow',['production','geo']),'NY.GNS.ICTR.CD':('国民总储蓄（现价美元）','USD','annual_flow',['money','geo']),'NE.GDI.TOTL.CD':('资本形成总额（现价美元）','USD','annual_flow',['production','geo'])}
 for k,(label,unit,kind,lenses) in specs.items():
  def one():
   s='catalog:WDI:'+k;u='https://api.worldbank.org/v2/country/all/indicator/'+k+'?format=json&date=2020:2025&per_page=20000';raw=c.get(u);meta,rs=json.loads(raw);assert meta['pages']==1
   out=[];ids=set()
   for r in rs:
    g=r['countryiso3code'];v=r['value'];p=r['date']
    if g not in names or v is None:continue
    assert r['indicator']['id']==k and len(p)==4
    ids.add(g);out.append([s+':'+g,p,k,v,'世界银行发布统计','WDI '+k+' '+g+' '+p])
   assert len(ids)>100 and len(out)>400
   geo=[[s+':'+g,s,g,'country',None,names[g],g,'unpartitioned'] for g in sorted(ids)]
   c.add(s,label,lenses,sorted(ids),u,'2020-2025',c.sha(raw),'国家经济流量，不是财富存量；与总GDP、行业和其他储蓄指标不得重复加总。世界银行WDI，保留来源。',geo,[(k,label,unit,kind)],out)
  one.__name__=k;run(one)
for fn in [acs,debt,brr,pensions,wdi_more]:run(fn)
assert c.M['numeric']>old_count
# Exact prior source metadata/entries preserved.
prior=json.loads(old)
for k in ['metrics','releases','entries']:assert c.M[k][:len(prior[k])]==prior[k]
for k in ['directories','catalog']:assert all(c.M[k][s]==x for s,x in prior[k].items())
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/(h+'.json')).write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
receipt={'previousSequence':desc['sequence'],'previousManifest':desc['manifestSHA256'],'manifestSHA256':h,'manifestBytes':len(b),'rows':c.M['rows'],'numeric':c.M['numeric'],'newNumeric':c.M['numeric']-old_count,'sources':len(c.M['catalog']),'metrics':len(c.M['metrics']),'objects':len(refs),'added':added,'failures':fail,'bySource':{s:{'numeric':sum(e['numeric'] for e in c.M['entries'] if e['source']==s),'metrics':sum(e['source']==s for e in c.M['entries']),'countries':len(c.M['catalog'][s]['countries'])} for s in c.M['catalog']}}
(c.R/'pilot/catalog-expansion-receipt.json').write_bytes(c.js(receipt)+b'\n');print(json.dumps(receipt))
# Artifact only references active candidate and objects; no other previous manifest.
import shutil
art=c.R/'catalog-expansion-artifact'
(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/(h+'.json'),art/'manifests'/(h+'.json'))
for digest in refs:shutil.copy2(c.OUT/'objects'/(digest+'.json.gz'),art/'objects'/(digest+'.json.gz'))
