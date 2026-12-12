"""Fill core gaps only; stage a cumulative catalogue, never activate unsigned."""
import catalog_stage as c
from us_derived import industry,SECTORS
from collections import defaultdict,Counter
from decimal import Decimal as D
import base64,math,statistics,shutil
from pathlib import Path
env=c.read('production/catalog/v1/index.json');desc=c.json.loads(base64.b64decode(env['payload']))
assert desc['sequence']==2
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256']
c.M=c.json.loads(old)
prior=c.M['numeric'];audit={}
# Forecast only missing comparable geographic cells. Calibrate 2024, validate on 2025.
d,m=industry();assert m['sourceSHA256']=='d7972231997e5a5eaaab794bd5e674d44775901e97f377970108f7f2dd834724'
keys={a[0]:i for i,a in enumerate(d['metrics'])};years={int(y):i for i,y in enumerate(d['periods'])}
pop=c.read('pilot/us-county-pop/latest-candidate.json')
# frozen population county directory is keyed by FIPS; validate actual mapping, no new geography.
county=set(pop['counties']);geo=sorted(k for k in county if len(k)==5 and k[:2] not in ('02','09','15','51') and k in d['rows'] and d['geography'][k][1]=='US-'+k)
assert len(geo)>2500
def val(g,l,y):
 if g not in d['rows'] or y not in years:return None
 x,f=d['rows'][g][keys[l]];i=years[y]
 return float(x[i])*1000 if x[i] is not None and f[i]=='0' else None
def pred(g,l,y):
 p,pp,s,sp=val(g,l,y-1),val(g,l,y-2),val(g[:2]+'000',l,y),val(g[:2]+'000',l,y-1)
 if not all(a is not None and a>0 for a in (p,pp,s,sp)):return
 if not .8<=p/pp<=1.25 or not .8<=s/sp<=1.25:return
 return [p,p*s/sp,p*math.sqrt(s/sp),p*math.sqrt(s/sp*p/pp)]
def bucket(p):return 'small' if p<1e7 else 'medium' if p<1e8 else 'large'
def stats(a):
 if not a:return None
 e=sorted(abs(p-y)/y for p,y in a)
 return [len(a),round(sum(abs(p-y) for p,y in a)/sum(y for p,y in a),4),round(e[math.ceil(.9*len(e))-1],4)]
cal=defaultdict(lambda:[[],[],[],[]]);test=defaultdict(lambda:[[],[],[],[]]);cand=defaultdict(list)
for g in geo:
 for l in SECTORS:
  for y,out in [(2024,cal),(2025,test)]:
   ps=pred(g,l,y);v=val(g,l,y)
   if not ps:continue
   k=(l,bucket(ps[0]))
   if v is not None and v>0:
    for i,p in enumerate(ps):out[k][i].append((p,v))
   elif y==2025 and v is None:cand[k].append((g,ps))
accepted=defaultdict(list);groups={}
for k,cs in sorted(cand.items()):
 a=[stats(x) for x in cal[k]];b=[stats(x) for x in test[k]]
 i=min(range(4),key=lambda i:a[i][1] if a[i] else math.inf)
 if not a[i] or not b[i] or min(a[i][0],b[i][0])<100 or max(a[i][1],b[i][1])>.15 or max(a[i][2],b[i][2])>.3:continue
 groups[':'.join(k)]={'model':i,'calibration2024':a[i],'holdout2025':b[i]}
 for g,ps in cs:
  total=val(g,'1',2025)
  if total is not None and 0<ps[i]<=total and max(ps)/min(ps)<=1.25:
   accepted[g].append((k[0],round(ps[i]),k,i,b[i]))
s='catalog:BEACountyCoreEst2025';rows=[];used=set();ls=set()
for g,items in sorted(accepted.items()):
 total=val(g,'1',2025);known=sum(val(g,l,2025) or 0 for l in SECTORS)
 if known+sum(x[1] for x in items)>total+10500:continue
 for l,p,k,i,b in items:
  assert val(g,l,2025) is None
  rows.append([s+':'+g,'2025',l,p,'估算：历史留出验证，非官方公布值',c.json.dumps({'model':i,'group':k[1],'holdoutN':b[0],'WAPE':b[1],'p90APE':b[2],'prior2024USD':val(g,l,2024),'sourceGeo':g},separators=(',',':'))])
  used.add(g);ls.add(l)
assert len(rows)>0
g=c.us_geo(s,{x[:2] for x in used})+[[s+':'+x,s,x,'county',s+':'+x[:2],d['geography'][x][0],'US-'+x,'unpartitioned'] for x in sorted(used)]
c.add(s,'美国2025年县级产业增加值缺口估算',['production','industry','geo'],['USA'],m['sourceURL'],'2025-model-v1',m['sourceSHA256'],'仅补官方缺失值；2024校准、2025已披露值时间留出验证，分行业和规模选择模型；排除地理边界例外；不强制填满县GDP。仅为模型估计，披露样本误差不等于被抑制单元误差，禁止替代官方值。',g,[(l,SECTORS[l]+'（估算）','USD','annual_flow_estimate') for l in sorted(ls,key=int)],rows)
audit['industry']={'newCells':len(rows),'counties':len(used),'sectors':len(ls),'groups':groups,'eligible':sum(map(len,cand.values())),'acceptedBeforeCountyConstraint':sum(map(len,accepted.values()))}
# Same-date unadjusted closing price and actual outstanding common shares, not public float.
sec='https://www.sec.gov/Archives/edgar/data/'
market=[
 ('aal','AAL','American Airlines','15.33',660301080,'6201/000119312526187096/d83928ddef14a.htm','6201/000000620126000014/aal-20251231.htm'),
 ('ual','UAL','United Airlines','111.82',323470682,'100517/000110465926040467/tmb-20260519xdef14a.htm','100517/000010051726000023/ual-20251231.htm'),
 ('hlt','HLT','Hilton','287.25',230433192,'1585689/000158568926000023/hlt-20260401.htm','1585689/000158568926000007/R3.htm'),
 ('mar','MAR','Marriott','310.24',265864771,'1048286/000104828626000023/mar-20260616.htm','1048286/000104828626000007/mar-20251231.htm'),
 ('dal','DAL','Delta Air Lines','69.40',653171237,'27904/000130817926000345/dal2026_courtesy-pdf.pdf','27904/000002790426000013/dal-20251231.htm')]
s='catalog:SECCommonEquity2025';period='2025-12-31';rows=[];g=[[s+':USA',s,'USA','country',None,'美国','USA','unpartitioned']]
for ident,ticker,name,p,n,u,w in market:
 g.append([s+':'+ident,s,ticker,'institution',s+':USA',name,'source:issuer:'+ident,'unpartitioned'])
 loc=c.json.dumps({'priceUSD':p,'outstanding':n,'priceSource':sec+u,'sharesSource':sec+w,'shareBasis':'issued minus treasury' if ident=='dal' else 'outstanding','period':period},separators=(',',':'))
 rows.append([s+':'+ident,period,'commonMarketCap',str(D(p)*n),'公开披露推算：同日收盘价×实际流通在外普通股数（历史值）',loc])
c.add(s,'SEC披露的上市公司历史普通股市值',['enterprise','market'],['USA'],'https://www.sec.gov/edgar/search/',period,c.sha(c.js(market)),'2025年末历史估值；非2026年12月实时市值；普通股市值非企业价值EV，不与企业净资产相加；逐行证据为原始SEC申报。证据哈希指本次转录表。',g,[('commonMarketCap','普通股市值（历史）','USD','market_cap_historical')],rows)
audit['market']={'newHistoricalIssuers':[x[0] for x in market],'values':{x[1]:str(D(x[3])*x[4]) for x in market},'period':period,'remainingMissingCurrent':16}
# Unified consolidated nonfinancial assets + net external financial claims.
def reconcile(nonfinancial,netexternal,reported,rounding):
 if nonfinancial is None or netexternal is None:return {'status':'withheld','reason':'incomplete consolidated asset or external-claims basis'}
 residual=nonfinancial+netexternal-reported
 assert abs(residual)<=rounding
 return {'status':'official_reconciled','residual':str(residual),'calculated':str(nonfinancial+netexternal),'published':str(reported)}
wealth=[
 ('DEU','德国','EUR','2025-12-31','https://www.bundesbank.de/resource/blob/621376/5e3861376a37774deb9027263606033f/472B63F073F071307366337C94F8C870/sectoral-and-macroeconomic-balance-sheets-data.pdf','23679.2','3797.2','27476.4','0.2','Deutsche Bundesbank / Federal Statistical Office; balance sheet total economy, page 6, lines 2,12,14,15; 14584.7-10787.5'),
 ('CAN','加拿大','CAD','2026:Q3','https://www150.statcan.gc.ca/n1/daily-quotidien/261211/t001a-eng.htm','18835','2069','20903','1','Statistics Canada; Table 1, market value, billions of Canadian dollars, 2026 Q3')]
audit['wealth']={}
for iso,name,unit,period,url,nf,ext,net,tol,source in wealth:
 rec=reconcile(D(nf),D(ext),D(net),D(tol));audit['wealth'][iso]=rec
 s='catalog:NationalBalance:'+iso
 vals={'netWorth':net,'nonfinancialAssets':nf,'netExternalClaims':ext}
 rows=[[s+':'+iso,period,k,str(D(v)*10**9),'官方公布（净外部头寸按来源列差额）',source] for k,v in vals.items()]
 c.add(s,name+'社会净财富及合并构成',['wealth','assets','geo'],[iso],url,period,c.sha(c.js([iso,period,vals,source])),'全经济非金融资产加对外净金融头寸，内部金融债权债务抵消；保留本币和原时点，不跨币种直接排名；来源：'+source+'；证据哈希为转录表。',[[s+':'+iso,s,iso,'country',None,name,iso,'unpartitioned']],[('netWorth','社会净财富',unit,'national_wealth_account'),('nonfinancialAssets','非金融资产',unit,'national_wealth_account'),('netExternalClaims','对外净金融头寸',unit,'national_wealth_account')],rows)
local=c.read('pilot/us-local-wealth/2024-component-scenario.json')
assert local['productionReady'] is False
audit['localWealthGate']={'householdResearchRows':len(local['rows']),'reportedScope':local['scope'],'socialNetWorth':reconcile(None,None,None,None),'missing':['完整非金融企业及政府资产','跨地区净债权/负债','统一时点及资产所有权归属'],'excluded':['内部贷款及股权','重复计入退休账户和养老金基金资产','住宅总值与土地重复相加'],'newLocalTotals':0}
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/f'{h}.json').write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
receipt={'previousSequence':desc['sequence'],'manifestSHA256':h,'manifestBytes':len(b),'numeric':c.M['numeric'],'rows':c.M['rows'],'newNumeric':c.M['numeric']-prior,'objects':len(refs),'sources':len(c.M['catalog']),'metrics':len(c.M['metrics']),'audit':audit}
(c.R/'pilot/catalog-core-gaps-receipt.json').write_bytes(c.js(receipt)+b'\n')
art=c.R/'catalog-core-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps({k:v for k,v in receipt.items() if k!='audit'}))
