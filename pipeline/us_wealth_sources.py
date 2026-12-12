"""Acquire only mature sources; existing signed catalog remains unchanged."""
import catalog_stage as c
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,io,zipfile,urllib.request,hashlib,csv
sources={
'geowealth':'https://www.openicpsr.org/openicpsr/project/192306/version/V4/download/file?path=/openicpsr/192306/fcr:versions/V4/state_wealth_inequality.csv',
'efa_pensions':'https://www.federalreserve.gov/releases/z1/dataviz/download/zips/efa-state-pension-tables-annual-historical.zip',
'efa_housing':'https://www.federalreserve.gov/releases/efa/state-census-region-housing-wealth.csv',
'gov2024':'https://www2.census.gov/programs-surveys/gov-finances/tables/2024/2024_Individual_Unit_Files.zip'}
out=c.R/'wealth-source-probe';out.mkdir(exist_ok=True)
def get(item):
 k,u=item
 try:
  with urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'WealthAtlas public statistics/1.0'}),timeout=35) as r:
   b=r.read(30000000);final=r.geturl();typ=r.headers.get('Content-Type')
  rec={'url':u,'final':final,'type':typ,'sha256':c.sha(b),'bytes':len(b)}
  if b[:2]==b'PK':
   with zipfile.ZipFile(io.BytesIO(b)) as z:
    rec['members']=[{'name':n,'sample':z.read(n)[:1500].decode('utf-8',errors='replace') if n.lower().endswith(('.csv','.txt')) else None} for n in z.namelist()[:35]]
   (out/(k+'.zip')).write_bytes(b)
  elif b[:100].lstrip().lower().startswith((b'<',b'<!')):
   rec['error']='HTML not data';rec['sample']=b[:500].decode('utf-8',errors='replace')
  else:
   rec['sample']=b[:3000].decode('utf-8',errors='replace');(out/(k+'.csv')).write_bytes(b)
  return k,rec
 except Exception as e:return k,{'url':u,'error':repr(e)}
with ThreadPoolExecutor(max_workers=4) as ex:res=dict(ex.map(get,sources.items()))
(out/'receipt.json').write_bytes(c.js(res));print(json.dumps(res,ensure_ascii=False))
