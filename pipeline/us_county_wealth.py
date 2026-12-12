"""Reuse existing state SIPP and housing tables; obtain only new county income inputs.
CountyPlus is a historical modeled comparison, not independent measured ground truth."""
import json, hashlib, io, urllib.request, tempfile, math, csv, sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"pilot/us-local-wealth";OUT.mkdir(parents=True,exist_ok=True)
def read(rel): return json.loads((ROOT/rel).read_text())
def write(name,x): (OUT/name).write_text(json.dumps(x,allow_nan=False,separators=(",",":"))+"\n")
def get(url):
 with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"WealthAtlas public statistics/1.0"}),timeout=120) as r:
  assert r.status==200
  b=r.read(200000001);assert 0<len(b)<=200000000
 return b,{"url":url,"sha256":hashlib.sha256(b).hexdigest(),"bytes":len(b)}
def fetch_acs(table,fields):
 url=f"https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-{table.lower()}.dat"
 b,ev=get(url)
 df=pd.read_csv(io.BytesIO(b),sep="|",dtype=str,low_memory=False)
 df.columns=[x.strip().upper() for x in df.columns]
 assert set(["GEO_ID"]+fields)<=set(df.columns)
 df=df[df.GEO_ID.str.startswith(("010","040","050"))&df.GEO_ID.str.contains("US")]
 # exclude territories and cross-level aggregates; use frozen 3196 geo IDs
 target={g for g,_ in read("pilot/us-effective-gaps/B25081.json")["rows"]}
 df=df[df.GEO_ID.isin(target)]
 assert len(df)==len(target) and not df.GEO_ID.duplicated().any()
 result={}
 for _,r in df.iterrows():
  result[r.GEO_ID]=[None if pd.isna(v) or not str(v).strip().lstrip("-").isdigit() or int(v)<=-100000000 else int(v) for v in [r[k] for k in fields]]
 return result,ev
def model():
 sipp=read("pilot/us-sipp-household/2024.json"); homes=read("pilot/us-effective-gaps/B25082.json"); counts=read("pilot/us-effective-gaps/B25081.json")
 h={g:[v[0] for v in vs] for g,vs in homes["rows"]};c={g:[v[0] for v in vs] for g,vs in counts["rows"]}
 income,ev=fetch_acs("B19025",["B19025_E001","B19025_M001"])
 households,ev2=fetch_acs("B19001",["B19001_E001","B19001_M001","B19001_E017","B19001_M017"])
 write("acs-income-inputs.json",{"period":"2020-2024","sources":[ev,ev2],"columns":["aggregateHouseholdIncomeUSD","incomeMOE90","households","householdsMOE90","householdsIncome200kPlus","highIncomeMOE90"],"rows":[[g,income[g]+households[g]] for g in sorted(income)],"scope":"ACS annual income and household counts, not wealth"})
 # Models pre-specified before evaluation. No model chosen using county test data.
 state=[]
 for k,v in sipp["states"].items():
  g="0400000US"+k;t=v["totalsUSD"]
  z={"geo":g,"home":h[g][0],"mortgagedHome":h[g][1],"owners":c[g][0],"income":income[g][0],"households":households[g][0],"highIncome":households[g][2],"assets":t["THVAL_AST"],"debt":t["THDEBT_AST"],"net":t["THNETWORTH"],"homeAsset":t["THVAL_HOME"],"homeDebt":t["THDEBT_HOME"],"otherAsset":t["THVAL_AST"]-t["THVAL_HOME"],"otherDebt":t["THDEBT_AST"]-t["THDEBT_HOME"]}
  assert all(x is not None and x>=0 for key,x in z.items() if key!="geo")
  state.append(z)
 rules={"housing_only":("home","mortgagedHome","home","mortgagedHome"),"income_components":("home","mortgagedHome","income","income"),"household_components":("home","mortgagedHome","households","households"),"high_income_assets":("home","mortgagedHome","highIncome","income")}
 targets=["homeAsset","homeDebt","otherAsset","otherDebt"]
 def totals(rows,key):return sum(x[key] for x in rows)
 def predict(z,train,rule):
  vals=[z[f]*totals(train,t)/totals(train,f) for t,f in zip(targets,rule)]
  return vals+[vals[0]+vals[2],vals[1]+vals[3],vals[0]+vals[2]-vals[1]-vals[3]]
 labels=targets+["assets","debt","net"]
 validation={}
 for name,rule in rules.items():
  results=[]
  for z in state:
   y=predict(z,[v for v in state if v["geo"]!=z["geo"]],rule);results.append([z["geo"],[z[k] for k in labels],y])
  validation[name]={"predictors":list(rule),"wape":{k:sum(abs(r[1][i]-r[2][i]) for r in results)/sum(abs(r[1][i]) for r in results) for i,k in enumerate(labels)},"predictions":results}
 # Use pre-specified income-components rule for scenario only, not production;
 # normalize complete state partitions; retain entire states with missing data as withheld.
 rule=rules["income_components"]
 bystate={}
 for g in sorted(c):
  if not g.startswith("050"):continue
  code=g.split("US")[1];bystate.setdefault(code[:2],[]).append(g)
 out=[];withheld=[];checks=[]
 for z in state:
  sc=z["geo"][-2:];gs=bystate.get(sc,[])
  if not gs:withheld.append([sc,"no county group"]);continue
  if sc in ("02","09"):withheld.append([sc,"boundary/vintage review"]);continue
  x=[]
  for g in gs:
   if g not in h or h[g][0] is None or h[g][1] is None or income[g][0] is None or h[g][0]<0 or h[g][1]<0 or income[g][0]<0:break
   x.append([g,[h[g][0],h[g][1],income[g][0],income[g][0]]])
  if len(x)!=len(gs):withheld.append([sc,"missing component inputs"]);continue
  sums=[sum(q[1][i] for q in x) for i in range(4)]
  if any(v<=0 for v in sums):withheld.append([sc,"nonpositive denominator"]);continue
  # Parent ACS independent estimate may not equal children; report the discrepancies.
  gaps=[(v-z[k])/z[k] if z[k] else None for v,k in zip(sums,rule)]
  if any(v is None or abs(v)>.05 for v in gaps):withheld.append([sc,"parent proxy discrepancy >5%",gaps]);continue
  group=[]
  for g,w in x:
   a=[z[t]*w[i]/sums[i] for i,t in enumerate(targets)]
   group.append([g,*a,a[0]+a[2],a[1]+a[3],a[0]+a[2]-a[1]-a[3]])
  assert all(math.isclose(sum(r[i+1] for r in group),z[k],rel_tol=1e-10,abs_tol=.1) for i,k in enumerate(labels))
  out.extend(group);checks.append([sc,len(group),gaps])
 write("2024-component-scenario.json",{"schema":"wealthatlas-household-wealth-scenario-v1","scope":"research-only state-anchored modeled household asset/debt components; not social wealth, not direct county observations; state leave-one-out error is not county validation; ACS five-year input vs December 2024 SIPP target; no independent county accuracy established","productionReady":False,"period":"2024-12-31","columns":["sourceGeo"]+labels,"validation":validation,"scenarioRule":"income_components","parentChecks":checks,"withheldStates":withheld,"rows":out})
 print(json.dumps({"countyScenarios":len(out),"states":len(checks),"withheld":withheld,"wape":{k:v["wape"] for k,v in validation.items()}}))
def historical():
 url="https://raw.githubusercontent.com/zachessesjohnson/county_data/main/CountyPlusReduced.RData"
 b,ev=get(url)
 import pyreadr
 with tempfile.TemporaryDirectory() as t:
  p=Path(t)/"data.RData";p.write_bytes(b);objs=pyreadr.read_r(str(p))
  assert len(objs)==1
  df=next(iter(objs.values()))
 fields=["fips","year","net_worth","net_worth_bonds","net_worth_debt","net_worth_housing","net_worth_equity","debt_income_ratio","adj_gross_income","housing_units_est","median_house_value_2019"]
 assert set(fields)<=set(df.columns),list(df.columns)
 df=df[fields].copy();df["fips"]=df.fips.astype(int).astype(str).str.zfill(5);df["year"]=df.year.astype(int)
 assert not df.duplicated(["fips","year"]).any()
 # Data are modeled from IRS/Fed/ACS; never treat as independent measured net worth.
 latest=df[df.year==2019].copy()
 vals=latest.replace([np.inf,-np.inf],np.nan)
 write("countyplus-2019-reference.json",{"source":ev,"license":"MIT upstream / Apache-2.0 reduced derivative; cite Ding & Zhao (2024), Johnson (2024); research reference only","codebook":"https://github.com/zachessesjohnson/county_data/blob/main/county_py/docs/codebook.md","upstream":"https://github.com/Clpr/CountyPlus","scope":"historical modeled household balance sheets, not contemporary or all-sector wealth; thousands USD for net_worth fields as documented; preserve original names and signs; no production eligibility","allYears":[int(df.year.min()),int(df.year.max())],"allRows":len(df),"allCounties":df.fips.nunique(),"columns":fields,"rows":json.loads(vals.to_json(orient="values")),"productionReady":False})
 print(json.dumps({"allRows":len(df),"allCounties":df.fips.nunique(),"latestRows":len(latest),"latestNumeric":int(latest[fields[2:]].notna().sum().sum())}))
if __name__=="__main__": {"model":model,"historical":historical}[sys.argv[1]]()
