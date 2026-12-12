"""Resume staged independent components; extract actual California county government accounts."""
import catalog_stage as c
import openpyxl,base64,shutil,re
from decimal import Decimal as D
from collections import Counter,defaultdict
from pathlib import Path
desc=c.json.loads(base64.b64decode(c.read('production/catalog/v1/index.json')['payload']))
assert desc['sequence']==5
old=(c.OUT/desc['path']).read_bytes();assert c.sha(old)==desc['manifestSHA256'];orig=c.json.loads(old)
rec=c.read('pilot/us-wealth-components-receipt.json');assert rec['previousSequence']==5
raw=(c.OUT/'manifests'/f"{rec['manifestSHA256']}.json").read_bytes();assert c.sha(raw)==rec['manifestSHA256'];c.M=c.json.loads(raw)
path=c.R/'ca-acquired'/'wealth-source-probe'/'ca_counties_2025.xlsx';b=path.read_bytes();assert c.sha(b)==rec['audit']['california']['sha256']
w=openpyxl.load_workbook(path,read_only=True,data_only=True)
def table(name):
 it=w[name].values;header=list(next(it));assert len(set(header))==len(header)
 return [dict(zip(header,r)) for r in it if r[0] is not None]
def number(v):
 if v is None or v=='NULL' or v=='':return None
 x=D(str(v));assert x.is_finite() and x==x.to_integral_value();return int(x)
pop=c.read('pilot/us-county-pop/latest-candidate.json');target={x['name'].removesuffix(' County'):k for k,x in pop['counties'].items() if k[:2]=='06'}
assert len(target)==58
entities={}
for x in table('1 ENTITIES'):
 assert x['Entity Type']=='CON' and x['State']=='CA' and x['County Name'] in target
 assert x['Entity Name']==x['County Name'] and x['Entity ID'] not in entities
 entities[x['Entity ID']]=(target[x['County Name']],x['County Name'],x['Fiscal Year End'])
assert len(entities)==57 and set(target.values())-set(x[0] for x in entities.values())=={'06075'}
audit_flags=defaultdict(set);bcu=defaultdict(set)
for x in table('1 ENTITIES_BCU'):
 if x['Entity ID'] not in entities:continue
 audit_flags[x['Entity ID']].add(x['1. Does the report contain data from audited financial statements?'])
 bcu[x['Entity ID']].add(x['4. Is financial data of the BCU(s) included in this county’s FTR? If “Yes”, answer question 5.'])
forms={
'35 CIX_BAL_GOVT_FUND':{
 'Total Assets_Total Governmental Funds':('fundAssets','政府基金资产'),
 'Total Liabilities_Total Governmental Funds':('fundLiabilities','政府基金负债'),
 'Total Fund Balances (Deficits)_Total Governmental Funds':('fundBalance','政府基金余额（赤字）')},
'38 CIX_CAP_ASSET_LT_OBLIG_GOVT':{
 'Total Noncurrent Assets':('noncurrentAssets','政府基金相关非流动资产'),
 'Total Noncurrent Liabilities':('noncurrentLiabilities','政府基金相关非流动负债'),
 'Net Pension Asset_Noncurrent Assets':('netPensionAsset','政府基金相关养老金净资产'),
 'Net Pension Liability_Noncurrent Liabilities':('netPensionLiability','政府基金相关养老金净负债'),
 'Net OPEB Asset_Noncurrent Assets':('netOPEBAsset','政府基金相关退休后福利净资产'),
 'Net OPEB Liability_Noncurrent Liabilities':('netOPEBLiability','政府基金相关退休后福利净负债')},
'39 CIX_SUMM_STATS':{
 'Fund Balance/Net Position (Deficit), End of Fiscal Year_Proprietary Funds_Summary':('proprietaryNetPosition','经营性基金期末净头寸（赤字）')}}
s='catalog:CaliforniaCountyGovernmentFY2025';rows=[];fields=[];used=set();mcount=Counter();checks=Counter();rejected=[]
for sheet,spec in forms.items():
 rr=table(sheet);seen=set()
 for x in rr:
  ident=x['Entity ID'];assert ident in entities and ident not in seen and x['Fiscal Year']==2025
  seen.add(ident);g,n,fyend=entities[ident];assert x['Entity Name']==n
  if int(fyend)!=630:rejected.append([g,'different fiscal end']);continue
  if sheet.startswith('35'):
   a=number(x['Total Assets and Deferred Outflows of Resources_Total Governmental Funds'])
   l=number(x['Total Liabilities and Deferred Inflows of Resources_Total Governmental Funds'])
   q=number(x['Total Fund Balances (Deficits)_Total Governmental Funds'])
   if None not in (a,l,q):
    if abs(a-l-q)>1:rejected.append([g,'fund identity mismatch']);continue
    checks['governmentalFundIdentity']+=1
  for header,(key,label) in spec.items():
   v=number(x[header])
   if v is None:continue
   loc={'sheet':sheet,'field':header,'entityID':ident,'auditedFinancialStatementsFlag':sorted(str(z) for z in audit_flags[ident]),'blendedComponentUnitFlag':sorted(str(z) for z in bcu[ident]),'sourceScope':'county government, not geographical total'}
   rows.append([s+':gov:'+g,'2025-06-30',key,v,'官方地方政府财务报告',c.json.dumps(loc,ensure_ascii=False,separators=(',',':'))]);used.add(g);mcount[key]+=1
 for _,(key,label) in spec.items():
  if mcount[key]:fields.append((key,label,'USD','government_unit_finance'))
assert len(used)>=50 and checks['governmentalFundIdentity']>=50
geo=c.us_geo(s,{'06'})
for g in sorted(used):
 n=pop['counties'][g]['name'];geo.append([s+':'+g,s,g,'county',s+':06',n,'US-'+g,'unpartitioned'])
 geo.append([s+':gov:'+g,s,'gov:'+g,'institution',s+':'+g,n+' government',None,'unpartitioned'])
url=rec['audit']['california']['url']
c.add(s,'加州县政府资产负债及基金余额（2024-25财年）',['wealth','assets','fiscal','geo'],['USA'],url,'2025-06-30',c.sha(b),'加州州审计长办公室FTR 2024-25原始政府单位财务报告（CC BY），保留审计来源及混合组成单位标志；政府基金为调整后权责发生制口径，经营性基金净头寸与基金余额、长期资产负债不可直接相加为政府净资产或地区财富；San Francisco未包含于本县级工作簿；NULL不补零。',geo,fields,rows)
rec['audit']['california'].update({'countyGovernmentUnits':len(used),'denominator':58,'numeric':len(rows),'byMetric':dict(mcount),'accountingChecks':dict(checks),'rejected':rejected,'missingCounty':'06075','scope':'reported county government funds, not whole government or regional consolidated wealth'})
for k in ('metrics','releases','entries'):assert c.M[k][:len(orig[k])]==orig[k]
for k in ('directories','catalog'):assert all(c.M[k][s]==x for s,x in orig[k].items())
b=c.js(c.M);h=c.sha(b);(c.OUT/'manifests'/f'{h}.json').write_bytes(b)
refs={p['sha256'] for e in c.M['entries'] for p in e['parts']}|{p['sha256'] for ps in c.M['directories'].values() for p in ps}
rec.update(manifestSHA256=h,manifestBytes=len(b),numeric=c.M['numeric'],rows=c.M['rows'],newNumeric=c.M['numeric']-orig['numeric'],objects=len(refs),metrics=len(c.M['metrics']),sources=len(c.M['catalog']))
(c.R/'pilot/us-wealth-components-receipt.json').write_bytes(c.js(rec)+b'\n')
art=c.R/'wealth-final-artifact';(art/'manifests').mkdir(parents=True,exist_ok=True);(art/'objects').mkdir(exist_ok=True)
shutil.copy2(c.OUT/'manifests'/f'{h}.json',art/'manifests'/f'{h}.json')
for x in refs:shutil.copy2(c.OUT/'objects'/f'{x}.json.gz',art/'objects'/f'{x}.json.gz')
print(c.json.dumps(rec,ensure_ascii=False),flush=True)
