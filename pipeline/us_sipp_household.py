"""2025 SIPP household balances (December 2024). Public-use aggregates only."""
import hashlib, json, zipfile, tempfile, urllib.request, shutil
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
URL="https://www2.census.gov/programs-surveys/sipp/data/datasets/2025/pu2025_csv.zip"
FIELDS=["THVAL_AST","THDEBT_AST","THNETWORTH","THVAL_HOME","THDEBT_HOME","THEQ_HOME","THVAL_BANK","THVAL_STMF","THVAL_RET","THVAL_BUS","THDEBT_BUS","THDEBT_SEC","THDEBT_USEC","THVAL_RE","THVAL_RENT","THDEBT_RE","THDEBT_RENT","THVAL_VEH","THDEBT_VEH","THDEBT_CC","THDEBT_ED","THDEBT_MD"]
STATES=set("01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56".split())
def main():
 with tempfile.TemporaryDirectory() as temp:
  p=Path(temp)/"pu.zip"
  with urllib.request.urlopen(urllib.request.Request(URL,headers={"User-Agent":"WealthAtlas public statistics/1.0"}),timeout=120) as r,p.open("wb") as f:
   assert r.status==200
   shutil.copyfileobj(r,f)
  digest=hashlib.file_digest(p.open("rb"),"sha256").hexdigest()
  with zipfile.ZipFile(p) as z:
   members=[n for n in z.namelist() if n.lower().endswith((".csv",".txt",".dat")) and not n.startswith("__MACOSX")]
   assert len(members)==1,members
   with z.open(members[0]) as f:
    header=list(pd.read_csv(f,sep="|",nrows=0).columns)
   required=["MONTHCODE","ERELRPE","TEHC_ST","WPFINWGT","SSUID","PNUM","THVAL_AST","THDEBT_AST","THNETWORTH"]
   assert set(required)<=set(header),[x for x in required if x not in header]
   fields=[x for x in FIELDS if x in header]
   cols=list(dict.fromkeys(required+fields))
   pieces=[]
   with z.open(members[0]) as f:
    for chunk in pd.read_csv(f,sep="|",usecols=cols,dtype={"SSUID":str,"PNUM":str,"TEHC_ST":str},chunksize=50000,low_memory=False):
     m=pd.to_numeric(chunk.MONTHCODE,errors="coerce").eq(12)&pd.to_numeric(chunk.ERELRPE,errors="coerce").isin([1,2])
     pieces.append(chunk.loc[m].copy())
   df=pd.concat(pieces,ignore_index=True)
   assert not df.duplicated(["SSUID","PNUM"]).any()
   df["TEHC_ST"]=df.TEHC_ST.str.strip().str.zfill(2)
   df["WPFINWGT"]=pd.to_numeric(df.WPFINWGT,errors="coerce")
   df=df[df.WPFINWGT>0].copy()
   assert set(df.TEHC_ST)<=STATES,(set(df.TEHC_ST)-STATES)
   for col in fields: df[col]=pd.to_numeric(df[col],errors="coerce")
   assert 10000<len(df)<100000,len(df)
   assert df[["THVAL_AST","THDEBT_AST","THNETWORTH"]].notna().all().all()
   assert (df.THVAL_AST>=0).all() and (df.THDEBT_AST>=0).all()
   # Do not assume identities after disclosure rounding; report residuals.
   diff=df.THVAL_AST-df.THDEBT_AST-df.THNETWORTH
   def summarize(g):
    w=g.WPFINWGT
    out={"sampleHouseholds":len(g),"weightedHouseholds":float(w.sum()),"effectiveN":float(w.sum()**2/(w*w).sum()),"totalsUSD":{},"missingCounts":{}}
    for col in fields:
     n=int(g[col].isna().sum());out["missingCounts"][col]=n
     # Do not impute missing values to zero.
     out["totalsUSD"][col]=None if n else round(float((g[col]*w).sum()),2)
    q=g.sort_values("THNETWORTH");out["medianNetWorthUSD"]=float(q.loc[q.WPFINWGT.cumsum()>=w.sum()/2,"THNETWORTH"].iloc[0])
    return out
   national=summarize(df)
   assert 100e6<national["weightedHouseholds"]<160e6,national["weightedHouseholds"]
   states={k:summarize(g) for k,g in df.groupby("TEHC_ST")}
   result={"schema":"wealthatlas-sipp-public-household-aggregate-v1","period":"2024-12-31","source":URL,"sourceSHA256":digest,"sourceBytes":p.stat().st_size,"member":members[0],"sampleHouseholds":len(df),"fields":fields,"missingFields":sorted(set(FIELDS)-set(fields)),"identity":{"exact":int(diff.eq(0).sum()),"maxAbsoluteUSD":float(diff.abs().max()),"weightedDifferenceUSD":float((diff*df.WPFINWGT).sum())},"national":national,"states":states,"productionReady":False,"scope":"December ERELRPE 1/2 WPFINWGT cross-sectional public-use survey totals; disclosure treatment, sampling errors, small-state precision and published benchmark reconciliation still required. Household wealth, not all-sector social net wealth. No county identifiers or individual records released."}
   out=ROOT/"pilot/us-sipp-household";out.mkdir(parents=True,exist_ok=True)
   (out/"2024.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
   print(json.dumps({"sample":len(df),"states":len(states),"national":national,"identity":result["identity"]}))
if __name__=="__main__": main()
