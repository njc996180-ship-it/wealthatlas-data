"""Direct, conservative boundary equivalence review of already downloaded BEA and FDIC records."""
import catalog_stage as c
from us_derived import industry,SECTORS
from collections import Counter
import base64,shutil
desc=c.json.loads(base64.b64decode(c.read('production/catalog/v1/index.json')['payload']))
assert desc['sequence']==6
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256'];c.M=c.json.loads(old);original=c.json.loads(old)
pop=c.read('pilot/us-county-pop/latest-candidate.json')['counties']
d,m=industry();assert d['periods'][-1]=='2025'
keys={a[0]:i for i,a in enumerate(d['metrics'])}
matches={}
for code,(name,alias) in d['geography'].items():
 if code not in pop or not alias.startswith('US-BEA-'):continue
 t=pop[code]['name'];n=name.split(',')[0];st=code[:2]
 # BEA distinct single-unit names; exclude all flagged boundary changes and aggregates
 # except explicitly adopted 2024 CT planning regions, same codes and names as PEP 2025.
 if st=='51' and '*' not in name and '+' not in name:ok=t.removesuffix(' County').removesuffix(' city')==n.removesuffix(' (Independent City)')
 elif st=='02' and '*' not in name:ok=t==n
 elif st=='15' and '*' not in name:ok=t.removesuffix(' County')==n
 elif st=='09' and code.startswith('091'):ok=t.removesuffix(' Planning Region')==n
 else:ok=False
 if ok:matches[code]=name
assert len(matches)==113 and Counter(x[:2] for x in matches)=={'02':20,'09':9,'15':3,'51':81}
s='catalog:BEAExactGeo2025';rs=[];counts=Counter();by=Counter()
for code,n in sorted(matches.items()):
 for line in ['1',*SECTORS]:
  values,flags=d['rows'][code][keys[line]]
  if flags[-1]!='0' or values[-1] is None:continue
  v=int(values[-1])*1000
  if v<0:continue
  k='gdp' if line=='1' else line
  detail={'sourceGeo':code,'sourceName':n,'censusName':pop[code]['name'],'sourceLine':line,'boundaryEvidence':'BEA CAGDP2 source name and footnote exclusion; CT planning regions adopted 2024 release','sourceSHA256':m['sourceSHA256']}
  rs.append([s+':'+code,'2025',k,v,'官方统计（同一行政统计范围核对）',c.json.dumps(detail,ensure_ascii=False,separators=(',',':'))]);counts[k]+=1;by[code[:2]]+=1
assert counts['gdp']==113
geo=c.us_geo(s,{x[:2] for x in matches})+[[s+':'+g,s,g,'county',s+':'+g[:2],pop[g]['name'],'US-'+g,'unpartitioned'] for g in sorted(matches)]
c.add(s,'BEA 2025年GDP与产业增加值（行政边界核对）',['geo','production','industry'],['USA'],m['sourceURL'],'2025',m['sourceSHA256'],'原已签名BEA CAGDP2官方数值，修正保守的整州排除；仅同代码同名无脚注的VA/AK/HI单一区域，CT采用2024起正式规划区定义（https://www.bea.gov/news/2026/gross-domestic-product-county-and-personal-income-county-2024）。合并县市和有边界变动脚注的地区不强行拆分。缺失及负值不作填补。',geo,[('gdp','GDP（现价美元）','USD','gdp')]+[(l,SECTORS[l],'USD','annual_flow') for l in SECTORS if counts[l]],rs)
c.M['catalog'][s]['primaryBindings']={s+':gdp':{'role':'geo','slot':'gdp','basis':'BEA:CAGDP1:2025','status':'official'},**{s+':'+l:{'role':'industry','slot':'bea:'+l,'basis':'BEA:CAGDP2','status':'official'} for l in SECTORS if counts[l]}}
audit={'industry':{'regions':len(matches),'GDP':counts['gdp'],'sectorFacts':len(rs)-counts['gdp'],'byState':dict(by),'byMetric':dict(counts),'matches':matches,'sourceSHA256':m['sourceSHA256']}}
# Existing full 2026 Alaska branch census; only unflagged exact boundaries established above.
j=c.read('pilot/fdic-sod/2026/AK.json');receipt=c.read('pilot/fdic-sod/2026/receipt.json')
assert j['period']=='2026-06-30' and receipt['states']['AK']['branches']==len(j['rows'])==112
assert all(r[3] in pop and r[3].startswith('02') and r[4] is not None for r in j['rows'])
s='catalog:FDICSODExact2026';rr=[];used={k for k in matches if k.startswith('02')}
for g in sorted(used):
 z=[r for r in j['rows'] if r[3]==g];v=sum(r[4] for r in z)*1000
 rr.append([s+':'+g,'2026-06-30','branchDeposit',v,'官方完整分行申报记录汇总'+('（无申报分行）' if not z else ''),c.json.dumps({'county':g,'branches':len(z),'sourceGeoName':matches[g]},ensure_ascii=False,separators=(',',':'))])
c.add(s,'FDIC 2026年阿拉斯加同边界分行账面存款',['money','geo'],['USA'],j['source'],'2026-06-30',c.sha(c.js(j)),'原始已保存完整州级FDIC分行申报记录，112网点全部有现行县代码和金额；仅BEA/PEP单一区域无脚注、同代码同名县等价单位。零表示无申报网点；非居民存款。CT原始记录含旧县及新规划区混用，暂不强行合并。',c.us_geo(s,{'02'})+[[s+':'+g,s,g,'county',s+':02',pop[g]['name'],'US-'+g,'unpartitioned'] for g in sorted(used)],[('branchDeposit','FDIC申报分行账面存款','USD','branch_deposit')],rr)
c.M['catalog'][s]['primaryBindings']={s+':branchDeposit':{'role':'money','slot':'branchDeposit','basis':'FDIC:SOD:booked-branch-deposits','status':'official'}}
audit['money']={'countySlots':len(rr),'zero':sum(x[3]==0 for x in rr),'codes':sorted(used),'sourceHash':c.sha(c.js(j))}
for k in ('metrics','releases','entries'):assert c.M[k][:len(original[k])]==original[k]
for k in ('directories','catalog'):assert all(c.M[k][s]==x for s,x in original[k].items())
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/f'{h}.json').write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
rec={'previousSequence':6,'manifestSHA256':h,'manifestBytes':len(b),'numeric':c.M['numeric'],'rows':c.M['rows'],'newNumeric':c.M['numeric']-original['numeric'],'objects':len(refs),'metrics':len(c.M['metrics']),'sources':len(c.M['catalog']),'audit':audit}
(c.R/'pilot/us-exact-geography-receipt.json').write_bytes(c.js(rec)+b'\n')
art=c.R/'us-core-focus-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps(rec),flush=True)
