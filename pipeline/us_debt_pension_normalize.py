"""Prepare official pension and county debt source-level records, preserving sampling and interval semantics."""
import json,hashlib,urllib.request,io,csv,math,re,sys
from collections import defaultdict,Counter
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/"pilot/us-local-wealth"
def read(p):return json.loads((ROOT/p).read_text())
def write(p,x):
 f=ROOT/p;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n")
def debt():
 if (ROOT/"pilot/us-county-debt/latest-and-2024.json").exists():
  print("Reuse completed debt normalization");return
 d=read("pilot/us-county-debt/household-debt-by-county.json")
 assert d["header"]==["year","qtr","area_fips","low","high"]
 target={g.split("US")[1] for g,v in read("pilot/us-effective-gaps/B25081.json")["rows"] if g.startswith("050")}
 rows=d["rows"];latest=max((int(r[0]),int(r[1])) for r in rows)
 def v(x):
  try:
   a=float(x)
   return a if math.isfinite(a) else None
  except (TypeError,ValueError):return None
 out=[];seen=set();bad=0
 for r in rows:
  if (int(r[0]),int(r[1])) not in (latest,(2024,4)):continue
  year,qtr,fips,lo,hi=r;lo,hi=v(lo),v(hi)
  if not re.fullmatch(r"\d{5}",fips) or (lo is None and hi is None) or (lo is not None and hi is not None and hi<lo):bad+=1;continue
  assert (year,qtr,fips) not in seen;seen.add((year,qtr,fips))
  out.append([year,qtr,fips,lo,hi])
 n=[r for r in out if (int(r[0]),int(r[1]))==latest];matched={r[2] for r in n}&target
 current=[r for r in n if r[2] in target and r[2][:2] not in ("02","09")]
 # Matching code is only a source-ID match, not verified same county boundary.
 receipt={"allSourceRows":len(rows),"latest":list(latest),"latestSourceCounties":len(n),"latestMatchedCodes":len(matched),"latestBoundaryGuardedCodes":len(current),"frozenDenominator":len(target),"excludedInvalidLatestOr2024":bad}
 write("pilot/us-county-debt/latest-and-2024.json",{"schema":"wealthatlas-fed-debt-interval-v1","source":d["source"],"sourceMemberSHA256":d["memberSHA256"],"scope":"source-defined household debt-to-income published ranges only, no precise balances, no implied county total; open bounds retained as null; code overlap not boundary proof","columns":["year","quarter","sourceCountyFIPS","lower","upper"],"rows":out,"receipt":receipt,"productionReady":False})
 print(json.dumps(receipt))
def pension():
 url="https://www2.census.gov/programs-surveys/aspp/datasets/2025/aspp-historical-datasets/ASPP_Unit_File_2025.csv"
 with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"WealthAtlas public statistics/1.0"}),timeout=120) as r:
  assert r.status==200;b=r.read(50000001);assert len(b)<50000001
 text=b.decode("utf-8-sig",errors="strict");sep=max([",","|","\t"],key=text.splitlines()[0].count)
 reader=csv.reader(io.StringIO(text),delimiter=sep)
 first=next(reader); norm=lambda x:re.sub(r"[^A-Z0-9]","",x.upper())
 fields=["YEAR","NAME","ID","STATE","GOVERNMENTTYPE","ITEMCODE","VALUE","EIC","ISC","WEIGHT"]
 aliases={"SAMPLEYEAR":"YEAR","UNITNAME":"NAME","PID6":"ID","UNITTYPE":"GOVERNMENTTYPE","ITEMVALUE":"VALUE","FINALWEIGHT":"WEIGHT"}
 hdr=[aliases.get(norm(x),norm(x)) for x in first]
 if set(fields)<=set(hdr):idx=[hdr.index(k) for k in fields]
 elif len(first)==10 and first[0].strip().isdigit():
  import itertools;reader=itertools.chain([first],reader);idx=list(range(10))
 else:raise ValueError("unknown schema "+str(first))
 selected={"RZ01":"cashAndInvestmentsUSD","RZ10":"cashAndShortTermInvestmentsUSD","RZ90":"longTermInvestmentsUSD","RP01":"fiduciaryNetPositionUSD","RP15":"totalPensionLiabilityUSD","RP16":"netPensionLiabilityUSD","RX40":"benefitsPaidUSD","RX01":"investmentEarningsUSD","RJ01":"members"}
 rows=[];seen=set();allplans=set();miss=0;amounts=defaultdict(dict);flags=Counter()
 for line,row in enumerate(reader,2):
  y,name,id,state,gt,item,value,eic,isc,w=[row[i].strip() for i in idx]
  if y!="2025":continue
  allplans.add(id)
  if item not in selected:continue
  key=(id,item)
  if key in seen:raise ValueError("duplicate unit item "+str(key))
  seen.add(key)
  try: val=Decimal(value.replace(",","")); weight=Decimal(w)
  except:miss+=1;continue
  if not val.is_finite() or not weight.is_finite() or weight<=0:miss+=1;continue
  rows.append([id,name,state,gt,item,str(val),eic,isc,str(weight),line]);amounts[id][item]=val;flags[eic]+=1
 assert len(rows)>1000 and len(allplans)>100
 checks=[a["RP15"]-a["RP01"]-a["RP16"] for a in amounts.values() if set(("RP15","RP01","RP16"))<=set(a)]
 groups=defaultdict(lambda:defaultdict(lambda:[Decimal(0),0]))
 for id,name,state,gt,item,val,eic,isc,w,line in rows:
  for scope in [state,"US"]:
   q=groups[scope][item];q[0]+=Decimal(val)*Decimal(w);q[1]+=1
 totals={g:{k:{"weightedValue":str(v[0]),"sourceUnitCount":v[1]} for k,v in x.items()} for g,x in groups.items()}
 nat=Decimal(totals["US"]["RZ01"]["weightedValue"])
 assert Decimal("6.40e12")<nat<Decimal("6.60e12"),str(nat)
 receipt={"sourceRows":len(rows),"sourcePlans":len({r[0] for r in rows}),"allPlans2025":len(allplans),"countyAdministeredPlans":len({r[0] for r in rows if r[3]=="1"}),"stateSourceLabels":len({r[2] for r in rows}),"missingSelectedRows":miss,"identityTested":len(checks),"identityExact":sum(v==0 for v in checks),"flagCounts":dict(flags),"weightedUSCashInvestmentsUSD":str(nat)}
 obj={"schema":"wealthatlas-public-pension-unit-v1","year":2025,"source":{"url":url,"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest()},"dictionary":"https://www2.census.gov/programs-surveys/aspp/technical-documentation/file-layouts/2022-2025/2022-2025_File_Layout.pdf","scope":"State and local defined-benefit pension system unit observations, not county resident pension wealth; sample weights are not local population weights. Weighted totals are sums of available records, not complete liabilities unless coverage established; pension entitlements and plan assets must not be double-counted.","metrics":selected,"columns":["sourcePlanID","name","stateSourceLabel","governmentType","item","sourceValue","editFlag","sourceFlag","weight","sourceLine"],"rows":rows,"weightedSourceSums":totals,"receipt":receipt,"productionReady":False}
 write("pilot/us-pensions/2025.json",obj);print(json.dumps(receipt))
if __name__=="__main__":{"debt":debt,"pension":pension}[sys.argv[1]]()
