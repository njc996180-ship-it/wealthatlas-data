"""Build a generic, source-local catalogue with existing compact shard format.
Staging only. The original private data key is used outside CI; activate only after review."""
from pathlib import Path
from decimal import Decimal
import json,hashlib,gzip,urllib.request,datetime,math
R=Path(__file__).resolve().parents[1]
OUT=R/"production/catalog/v1"
(OUT/"objects").mkdir(parents=True,exist_ok=True)
(OUT/"manifests").mkdir(exist_ok=True)
def js(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads((R/p).read_bytes())
def get(u):
 with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"WealthAtlas statistics/1.0"}),timeout=60) as f:return f.read()
def dec(v):
 if v is None:return None
 d=Decimal(str(v));assert d.is_finite()
 return format(d,'f')
def store(o):
 b=js(o);z=gzip.compress(b,compresslevel=9,mtime=0);h=sha(z)
 assert len(b)<=1500000 and len(z)<=350000
 (OUT/"objects"/(h+".json.gz")).write_bytes(z)
 return dict(path="objects/"+h+".json.gz",sha256=h,bytes=len(z),rawBytes=len(b),rawSHA256=sha(b))
M=dict(schema="wealthatlas-compact-fact-shards-v1",productionReady=False,metrics=[],releases=[],entries=[],directories={},rows=0,numeric=0,catalog={})
def add(s,label,lenses,countries,url,edition,evidence,description,geo,fields,records):
 assert s.startswith("catalog:") and s not in M["catalog"]
 rid=s+":"+edition
 M["catalog"][s]={"label":label,"lenses":lenses,"countries":countries,"scope":description}
 M["releases"].append([rid,s,evidence,sha(js(records)),url,edition,description])
 M["directories"][s]=[store(dict(schema="wealthatlas-compact-directory-v1",source=s,rows=geo[i:i+500])) for i in range(0,len(geo),500)]
 gids={g[0] for g in geo}
 for key,name,unit,kind in fields:
  mid=s+":"+key
  M["metrics"].append([mid,s,unit,1,kind,0,name])
  rows=[]
  for g,p,k,v,status,locator in records:
   if k!=key:continue
   assert g in gids
   v=dec(v);rows.append([rid,g,mid,p,kind,v,v,status,locator,p])
  rows.sort(key=lambda r:(r[3],r[1]))
  assert rows and len({tuple(r[:5]) for r in rows})==len(rows)
  parts=[]
  for i in range(0,len(rows),500):
   q=rows[i:i+500]; ref=store(dict(schema="wealthatlas-compact-observations-v1",release=rid,metric=mid,rows=q));ref.update(rows=len(q),numeric=sum(r[6] is not None for r in q),firstPeriod=q[0][3],lastPeriod=q[-1][3]);parts.append(ref)
  n=sum(p["numeric"] for p in parts)
  M["entries"].append(dict(release=rid,metric=mid,source=s,parts=parts,rows=len(rows),numeric=n));M["rows"]+=len(rows);M["numeric"]+=n
def us_geo(s,codes):
 a="AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
 b="01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56".split();names=dict(zip(b,a))
 return [[s+":USA",s,"USA","country",None,"美国","USA","unpartitioned"]]+[[s+":"+c,s,c,"state",s+":USA",names[c],"US-"+c,"unpartitioned"] for c in sorted(codes)]
def sipp():
 p="pilot/us-sipp-household/2024.json";j=read(p);s="catalog:SIPP2024AssetDetail"
 keys={"THVAL_BANK":"家庭银行资产","THVAL_STMF":"家庭股票及基金资产","THVAL_RET":"家庭退休账户资产","THVAL_BUS":"家庭商业资产","THDEBT_BUS":"家庭商业债务","THDEBT_SEC":"家庭有担保债务","THDEBT_USEC":"家庭无担保债务","THVAL_RE":"家庭其他房地产资产","THVAL_RENT":"家庭出租房产资产","THDEBT_RE":"家庭其他房地产债务","THDEBT_RENT":"家庭出租房产债务","THVAL_VEH":"家庭车辆资产","THDEBT_VEH":"家庭车辆债务","THDEBT_CC":"家庭信用卡债务","THDEBT_ED":"家庭教育贷款债务","THDEBT_MD":"家庭医疗债务"}
 rows=[]
 for c,r in {"USA":j["national"],**j["states"]}.items():
  for k in keys:
   v=r["totalsUSD"][k];rows.append([s+":"+c,j["period"],k,v,"家庭调查加权估计（分项抽样误差未计算）",json.dumps({"sourceField":k,"sampleHouseholds":r["sampleHouseholds"],"effectiveN":r["effectiveN"]},separators=(",",":"))])
 assert len(rows)==832 and all(r[3] is not None for r in rows)
 add(s,"家庭金融与其他资产负债（SIPP）",["wealth","money","geo"],["USA"],j["source"],j["period"],j["sourceSHA256"],"2024年末公开微观家庭样本加权分项估计，非官方公布总额；无分项重复权重误差，不可相加为社会净财富；部分资产及负债分类互有包含，州样本量差异大。",us_geo(s,j["states"]),[(k,n,"USD","household_survey_estimate") for k,n in keys.items()],rows)
def wdi():
 # National flows are independent indicators, never wealth stock.
 countries=json.loads(get("https://api.worldbank.org/v2/country?format=json&per_page=400"))[1]
 names={x["id"]:x["name"] for x in countries if x["region"]["id"]!="NA"}
 specs={"NE.GDI.FTOT.CD":("固定资本形成总额（现价美元）","production"),"NV.AGR.TOTL.CD":("农业增加值（现价美元）","production"),"NV.IND.TOTL.CD":("工业增加值（现价美元）","production"),"NV.SRV.TOTL.CD":("服务业增加值（现价美元）","production")}
 for k,(label,lens) in specs.items():
  s="catalog:WDI:"+k;u="https://api.worldbank.org/v2/country/all/indicator/"+k+"?format=json&date=2020:2025&per_page=20000";raw=get(u);meta,rows=json.loads(raw);assert meta["pages"]==1
  out=[];ids=set()
  for r in rows:
   c=r["countryiso3code"];v=r["value"];p=r["date"]
   if c not in names or v is None:continue
   assert r["indicator"]["id"]==k and len(p)==4
   ids.add(c);out.append([s+":"+c,p,k,v,"世界银行发布统计","WDI "+k+" "+c+" "+p])
  assert len(ids)>100 and len(out)>400
  g=[[s+":"+c,s,c,"country",None,names[c],c,"unpartitioned"] for c in sorted(ids)]
  add(s,label,[lens,"geo"],sorted(ids),u,"2020-2025",sha(raw),"国家/经济体年度流量，非财富存量，排除世界银行区域汇总，不补缺为零；不与其他行业或GDP重复相加。WDI CC BY 4.0，保留原数据归属。",g,[(k,label,"USD","annual_flow")],out)
if __name__=="__main__":
 sipp()
 try:wdi()
 except Exception as e:print("WDI isolated failure:",str(e))
 b=js(M);h=sha(b);(OUT/"manifests"/(h+".json")).write_bytes(b)
 receipt={"manifestSHA256":h,"manifestBytes":len(b),"rows":M["rows"],"numeric":M["numeric"],"sources":list(M["catalog"]),"bySource":{s:{"numeric":sum(e["numeric"] for e in M["entries"] if e["source"]==s),"metrics":sum(e["source"]==s for e in M["entries"]),"countries":len(M["catalog"][s]["countries"])} for s in M["catalog"]},"objects":len({p["sha256"] for e in M["entries"] for p in e["parts"]}|{p["sha256"] for parts in M["directories"].values() for p in parts})}
 (R/"pilot/catalog-stage-receipt.json").write_bytes(js(receipt)+b"\n");print(json.dumps(receipt))
