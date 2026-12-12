"""Validate 2024 household aggregate survey precision, and collect independent county debt bands.
No microdata or individual identifiers are published."""
import hashlib, json, zipfile, tempfile, urllib.request, shutil, csv, io, re, math, sys
from pathlib import Path
import pandas as pd
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
BASE="https://www2.census.gov/programs-surveys/sipp/data/datasets/2025/"
FED="https://www.federalreserve.gov/releases/z1/dataviz/download/zips/household-debt.zip"
def get(url,p):
 with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"WealthAtlas public statistics/1.0"}),timeout=120) as r,p.open("wb") as f:
  assert r.status==200
  shutil.copyfileobj(r,f)
 return {"url":url,"sha256":hashlib.file_digest(p.open("rb"),"sha256").hexdigest(),"bytes":p.stat().st_size}
def write(path,obj):
 p=ROOT/path;p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
def precision():
 old=json.loads((ROOT/"pilot/us-sipp-household/2024.json").read_text())
 keys=["SSUID","PNUM","MONTHCODE"]; types={x:str for x in keys}
 cols=["THVAL_AST","THDEBT_AST","THNETWORTH","THVAL_HOME","THDEBT_HOME","THEQ_HOME"]
 rw=["REPWGT"+str(i) for i in range(241)]
 with tempfile.TemporaryDirectory() as t:
  pu=Path(t)/"p.zip"; rp=Path(t)/"r.zip"
  pe=get(BASE+"pu2025_csv.zip",pu); revidence=get(BASE+"rw2025_csv.zip",rp)
  assert pe["sha256"]==old["sourceSHA256"],"primary edition changed"
  def reader(p,use):
   with zipfile.ZipFile(p) as z:
    members=[n for n in z.namelist() if n.lower().endswith((".csv",".txt",".dat")) and not n.startswith("__MACOSX")]
    assert len(members)==1,members
    with z.open(members[0]) as f:
     first=f.readline().decode("utf-8-sig").strip(); sep=max(["|",",","\t"],key=first.count)
     header=[s.strip().upper() for s in first.split(sep)]; actual={s.strip().upper():s.strip() for s in first.split(sep)}
     if set(use)<=set(header):
      args={"header":0,"names":header}
     elif len(header)==246 and "REPWGT0" in use:
      args={"header":None,"names":["SSUID","PNUM","SPANEL","SWAVE","MONTHCODE"]+rw}
     else: raise ValueError("unrecognized header shape "+str(len(header))+"; expected "+str(len(use)))
    with z.open(members[0]) as f:
     for a in pd.read_csv(f,sep=sep,usecols=use,dtype={**types,**({"TEHC_ST":str} if "TEHC_ST" in use else {})},chunksize=25000,low_memory=False,**args): yield a
  a=pd.concat([x.loc[(pd.to_numeric(x.MONTHCODE)==12)&pd.to_numeric(x.ERELRPE).isin([1,2])&(x.WPFINWGT>0)] for x in reader(pu,keys+cols+["ERELRPE","TEHC_ST","WPFINWGT"])],ignore_index=True)
  assert len(a)==old["sampleHouseholds"] and not a.duplicated(keys).any()
  wanted=set(zip(*[a[k] for k in keys]))
  b=pd.concat([x.loc[[k in wanted for k in zip(*[x[k] for k in keys])]] for x in reader(rp,keys+rw)],ignore_index=True)
  df=a.merge(b,on=keys,validate="one_to_one")
  assert len(df)==len(a)==len(b) and np.allclose(df.WPFINWGT,df.REPWGT0,rtol=1e-10,atol=1e-6)
  df["TEHC_ST"]=df.TEHC_ST.str.zfill(2)
  def calc(g,base):
   weights=g[rw].to_numpy(dtype=float); vals=g[cols].to_numpy(dtype=float)
   assert np.isfinite(weights).all() and np.isfinite(vals).all()
   totals=weights.T@vals; point=totals[0]; se=np.sqrt(np.sum((totals[1:]-point)**2,axis=0)/60)
   assert np.allclose(point,[base["totalsUSD"][k] for k in cols],rtol=1e-8,atol=1)
   return {k:{"estimateUSD":float(v),"standardErrorUSD":float(s),"relativeSE":float(s/abs(v)) if v else None,"ci90USD":[float(v-1.645*s),float(v+1.645*s)]} for k,v,s in zip(cols,point,se)}
  national=calc(df,old["national"]); states={k:calc(g,old["states"][k]) for k,g in df.groupby("TEHC_ST")}
  out={"schema":"wealthatlas-sipp-brr-v1","period":"2024-12-31","method":"Fay BRR 240 weights, rho=.5, variance=sum squared deviations/60; 90% normal intervals; sampling uncertainty only, not top-coding or model error","sources":[pe,revidence],"sampleHouseholds":len(df),"matchedReplicateRows":len(b),"national":national,"states":states,"quality":{"netWorthRSEUnder20pct":sum(x["THNETWORTH"]["relativeSE"]<=.2 for x in states.values()),"netWorthRSEUnder30pct":sum(x["THNETWORTH"]["relativeSE"]<=.3 for x in states.values())},"scope":"household survey estimates, not consolidated social wealth; no county allocation","productionReady":False}
  write("pilot/us-sipp-household/2024-brr.json",out); print(json.dumps({"national":national,"quality":out["quality"]}))
def debt():
 if (ROOT/"pilot/us-county-debt/household-debt-by-county.json").exists():
  print("Reuse verified debt source; no recollection");return
 with tempfile.TemporaryDirectory() as t:
  p=Path(t)/"fed.zip"; evidence=get(FED,p)
  with zipfile.ZipFile(p) as z:
   names=[n for n in z.namelist() if n.lower().endswith(".csv")]
   print("members",names)
   # Retain source records and headers; source geography codes/ratios only, no inferred balances.
   candidates=[n for n in names if "count" in n.lower()]
   if not candidates: candidates=names
   assert candidates
   for n in candidates:
    raw=z.read(n); rows=list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))));print(n,rows[:3])
    out={"schema":"wealthatlas-fed-debt-source-v1","source":evidence,"member":n,"memberSHA256":hashlib.sha256(raw).hexdigest(),"scope":"published debt-to-income ranges, not precise debt or household net wealth; historical source geography must be checked","header":rows[0],"rows":rows[1:],"productionReady":False}
    safe=re.sub(r"[^a-zA-Z0-9_.-]","_",Path(n).stem)
    write("pilot/us-county-debt/"+safe+".json",out)
if __name__=="__main__": {"precision":precision,"debt":debt}[sys.argv[1]]()
