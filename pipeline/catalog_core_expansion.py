"""Core-only additive release; never activate unsigned."""
import catalog_stage as c
from us_derived import industry,SECTORS
from collections import defaultdict,Counter
from decimal import Decimal as D
import base64,math,shutil
env=c.read('production/catalog/v1/index.json');desc=c.json.loads(base64.b64decode(env['payload']))
assert desc['sequence']==3
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256']
c.M=c.json.loads(old);original=c.json.loads(old);prior=c.M['numeric'];audit={};errors={}
def isolated(fn):
 before=c.js(c.M)
 try:fn()
 except Exception as e:
  c.M=c.json.loads(before);errors[fn.__name__]=repr(e);print(fn.__name__,repr(e))
def national():
 items=c.read('pilot/core-national-20261213.json')
 for x in items:
  iso=x['iso'];s='catalog:NationalBalance:'+iso
  vals={'netWorth':x['net']}
  if 'nf' in x:
   assert D(x['nf'])+D(x['ext'])==D(x['net']);vals.update(nonfinancialAssets=x['nf'],netExternalClaims=x['ext'])
  labels={'netWorth':'社会净财富','nonfinancialAssets':'非金融资产','netExternalClaims':'对外净金融头寸'}
  geo=[[s+':'+iso,s,iso,'country',None,x['name'],iso,'unpartitioned']]
  rs=[[geo[0][0],x['period'],k,str(D(v)*x['scale']),x['status'] if not (iso=='GBR' and k=='netExternalClaims') else '官方数据差额计算',x['locator']] for k,v in vals.items()]
  c.add(s,x['name']+'国家资产负债表',['wealth','assets','geo'],[iso],x['source'],x['period'],c.sha(c.js(x)),'全经济净值，非家庭财富；本币、原统计时点，不跨币种相加；'+x['locator']+'；证据哈希为转录记录。',geo,[(k,labels[k],x['currency'],'national_wealth_account') for k in vals],rs)
  c.M['catalog'][s]['primaryBindings']={s+':'+k:{'role':'wealth','slot':k,'basis':'SNA:consolidated-national-net-worth','status':'official'} for k in vals}
 audit['national']=[{k:x[k] for k in ('iso','period','currency','net','scale','status')} for x in items]
def china():
 j=c.read('pilot/china-jiangsu-2024-verified40.json');s='catalog:ChinaJiangsuCounty2024'
 cities={'3201':'南京市','3202':'无锡市','3203':'徐州市','3204':'常州市','3205':'苏州市','3206':'南通市','3207':'连云港市','3208':'淮安市','3209':'盐城市','3210':'扬州市','3211':'镇江市','3212':'泰州市','3213':'宿迁市'}
 g=[[s+':CHN',s,'CHN','country',None,'中国','CHN','unpartitioned'],[s+':32',s,'32','state',s+':CHN','江苏省','CN-32','unpartitioned']]
 for code in sorted(cities):g.append([s+':'+code,s,code,'city',s+':32',cities[code],'CN-'+code,'unpartitioned'])
 rs=[]
 for code,n,y,p,gp,pp in j['rows']:
  assert len(code)==6 and code[:4] in cities and y>0 and p>0
  ident=s+':'+code;g.append([ident,s,code,'county',s+':'+code[:4],n,'CN-'+code,'unpartitioned'])
  evidence={'code':code,'rawCNY':y,'fx':j['fx'],'fxSource':j['fxSource'],'workbookSHA256':j['workbookSHA256'],'ranking':j['pdf']+'#page='+str(gp)}
  rs.append([ident,'2024','gdp',str((D(y)/D(j['fx'])).quantize(D('0.01'))),'官方现价GDP；年度平均汇率换算',c.json.dumps(evidence,ensure_ascii=False,separators=(',',':'))])
  evidence={'code':code,'workbookSHA256':j['workbookSHA256'],'ranking':j['pdf']+'#page='+str(pp)}
  rs.append([ident,'2024','population',p,'官方年末人口调查统计',c.json.dumps(evidence,ensure_ascii=False,separators=(',',':'))])
 assert len(j['rows'])==40 and len({x[0] for x in j['rows']})==40
 c.add(s,'江苏40县市2024年GDP与人口',['geo','production','population'],['CHN'],j['workbookURL'],'2024',j['workbookSHA256'],'两个已保存官方年鉴表一致；县及县级市，不含市辖区或开发区；行政代码经2022官方及2024目录对照；源目录可查询，尚未安装到APP行政树；不作为完整江苏构成。汇率1美元=7.1217元。',g,[('gdp','2024现价GDP（美元）','USD','gdp'),('population','2024年末常住人口','count','population')],rs)
 c.M['catalog'][s]['primaryBindings']={s+':gdp':{'role':'geo','slot':'gdp','basis':'CN:2024-county-yearbook-current-price','status':'official'},s+':population':{'role':'geo','slot':'population','basis':'CN:2024-county-yearbook-resident-population','status':'official'}}
 audit['china']={'countyUnits':95,'matchedBoth':40,'numeric':80,'countyDirectoryInApp':False,'countyCoveragePct':40/95*100,'withheldCountyUnits':55,'unrankedStatisticalAreasNotMerged':12}
def us_extra():
 d,m=industry();keys={a[0]:i for i,a in enumerate(d['metrics'])};years={int(y):i for i,y in enumerate(d['periods'])}
 # Different method: one- or two-year anchored trends, no dependence on two consecutive disclosed observations.
 # Actual prior release cells excluded exactly.
 prev=set()
 for e in c.M['entries']:
  if e['source']!='catalog:BEACountyCoreEst2025':continue
  l=e['metric'].rsplit(':',1)[1]
  import gzip
  for p in e['parts']:
   for row in c.json.loads(gzip.decompress((c.OUT/p['path']).read_bytes()))['rows']:prev.add((row[1].rsplit(':',1)[1],l))
 assert len(prev)==2751
 pop=c.read('pilot/us-county-pop/latest-candidate.json')
 gs=sorted(k for k in pop['counties'] if len(k)==5 and k[:2] not in ('02','09','15','51') and k in d['rows'] and d['geography'][k][1]=='US-'+k)
 def val(g,l,y):
  if g not in d['rows'] or y not in years:return None
  x,f=d['rows'][g][keys[l]];i=years[y]
  return float(x[i])*1000 if x[i] is not None and f[i]=='0' else None
 def predictions(g,l,y,lag):
  a=val(g,l,y-lag);state0=val(g[:2]+'000',l,y-lag);state1=val(g[:2]+'000',l,y);county0=val(g,'1',y-lag);county1=val(g,'1',y)
  if not all(x is not None and x>0 for x in (a,state0,state1,county0,county1)):return None
  r=state1/state0;t=county1/county0
  if not .8**lag<=r<=1.25**lag or not .8**lag<=t<=1.25**lag:return None
  return [a,a*r,a*t,a*math.sqrt(r*t)]
 def bucket(v):return 'small' if v<1e7 else 'medium' if v<1e8 else 'large'
 def stats(z):
  if not z:return None
  es=sorted(abs(p-a)/a for p,a in z);return [len(z),sum(abs(p-a) for p,a in z)/sum(a for p,a in z),es[math.ceil(.9*len(es))-1]]
 cal=defaultdict(lambda:[[],[],[],[]]);test=defaultdict(lambda:[[],[],[],[]]);cand=defaultdict(list)
 for g in gs:
  for l in SECTORS:
   for y,out in [(2024,cal),(2025,test)]:
    for lag in (1,2):
     ps=predictions(g,l,y,lag)
     if not ps:continue
     a=val(g,l,y);k=(l,bucket(ps[0]),lag)
     if a is not None and a>0:
      for i,p in enumerate(ps):out[k][i].append((p,a))
     elif y==2025 and a is None and (g,l) not in prev:
      # Two-year forecast only if the latest prior year is missing.
      if lag==2 and val(g,l,y-1) is not None:continue
      cand[k].append((g,ps))
 eligible=sum(map(len,cand.values()));chosen={};by=defaultdict(list)
 for k,cs in sorted(cand.items()):
  a=[stats(v) for v in cal[k]];b=[stats(v) for v in test[k]]
  i=min(range(4),key=lambda i:a[i][1] if a[i] else math.inf)
  if not a[i] or not b[i] or min(a[i][0],b[i][0])<100 or max(a[i][1],b[i][1])>.12 or max(a[i][2],b[i][2])>.25:continue
  chosen[str(k)]={'model':i,'cal2024':a[i],'holdout2025':b[i]}
  for g,ps in cs:
   if max(ps)/min(ps)<=1.20:by[g].append((k,round(ps[i]),i,b[i]))
 # County budget also includes the already published estimates, never overwrite those.
 prevvals=defaultdict(float)
 for e in c.M['entries']:
  if e['source']!='catalog:BEACountyCoreEst2025':continue
  for p in e['parts']:
   for row in c.json.loads(gzip.decompress((c.OUT/p['path']).read_bytes()))['rows']:prevvals[row[1].rsplit(':',1)[1]]+=float(row[6])
 s='catalog:BEACountyLagEst2025';rs=[];used=set();lines=set()
 for g,items in sorted(by.items()):
  total=val(g,'1',2025)
  known=sum(val(g,l,2025) or 0 for l in SECTORS)+prevvals[g]
  if total is None or known+sum(x[1] for x in items)>total+10500:continue
  for k,p,i,b in items:
   l,group,lag=k
   assert (g,l) not in prev and val(g,l,2025) is None
   rs.append([s+':'+g,'2025',l,p,'估算：历史留出验证（非官方公布值）',c.json.dumps({'model':i,'lag':lag,'sizeGroup':group,'holdoutN':b[0],'WAPE':b[1],'p90APE':b[2],'anchorUSD':val(g,l,2025-lag),'sourceGeo':g},separators=(',',':'))]);used.add(g);lines.add(l)
 assert len({(x[0],x[2]) for x in rs})==len(rs)
 audit['usIndustry']={'eligible':eligible,'newCells':len(rs),'counties':len(used),'groups':chosen,'priorExcluded':len(prev),'model':'state and county trend with one/two-year anchor; masked observed holdout, not independent suppressed-cell truth'}
 if rs:
  geo=c.us_geo(s,{x[:2] for x in used})+[[s+':'+x,s,x,'county',s+':'+x[:2],d['geography'][x][0],'US-'+x,'unpartitioned'] for x in sorted(used)]
  c.add(s,'美国县级产业增加值补缺（滞后期模型）',['production','industry','geo'],['USA'],m['sourceURL'],'2025-model-lag-v1',m['sourceSHA256'],'不同于上一版连续历史模型；2024校准，2025真实披露值留出评估，WAPE≤12%、p90≤25%、每组≥100；不覆盖官方或上轮估算，不伪造缺失；被抑制值不能独立验证，模型仅估计。',geo,[(l,SECTORS[l]+'（估算）','USD','annual_flow_estimate') for l in sorted(lines,key=int)],rs)
  c.M['catalog'][s]['primaryBindings']={s+':'+l:{'role':'industry','slot':'bea:'+l,'basis':'BEA:CAGDP2','status':'estimate'} for l in lines}
for fn in (national,china,us_extra):isolated(fn)
assert c.M['numeric']>prior
for k in ('metrics','releases','entries'):assert c.M[k][:len(original[k])]==original[k]
for k in ('directories','catalog'):assert all(c.M[k][s]==x for s,x in original[k].items())
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/f'{h}.json').write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
receipt={'previousSequence':desc['sequence'],'manifestSHA256':h,'manifestBytes':len(b),'numeric':c.M['numeric'],'rows':c.M['rows'],'newNumeric':c.M['numeric']-prior,'objects':len(refs),'sources':len(c.M['catalog']),'metrics':len(c.M['metrics']),'audit':audit,'failures':errors}
(c.R/'pilot/catalog-core-expansion-receipt.json').write_bytes(c.js(receipt)+b'\n')
art=c.R/'catalog-core-expansion-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps({k:v for k,v in receipt.items() if k!='audit'}))
