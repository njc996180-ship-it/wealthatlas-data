"""US Z.1 four-sector adapter: same-quarter, same-release, exact series IDs.
No browser keys; use public HTML in scheduled collection. Seed fixture is a
manual transcription of the cited release, not a captured HTTP response.
"""
from pathlib import Path
from html.parser import HTMLParser
from datetime import datetime,date
import json,re,urllib.request,calendar,math
P=Path(__file__).resolve().parent
ROOT='https://www.federalreserve.gov/releases/z1/'
BASIS='美联储 Z.1 国内四部门金融账户（未合并）；非金融企业含非公司企业。负债含发行股权及基金份额，不等于有息债务。不含房屋、土地、设备等非金融资产。'
NOTE='四部门金融资产或金融负债及股权的未合并合计，含部门间债权债务；不是全国净财富。净额是净金融资产。'
class Rows(HTMLParser):
 def __init__(self):super().__init__();self.rows=[];self.row=None;self.cell=None;self.text=[]
 def handle_starttag(self,tag,attrs):
  if tag=='tr':self.row=[]
  if tag in ('td','th') and self.row is not None:self.cell=[]
 def handle_endtag(self,tag):
  if tag in ('td','th') and self.cell is not None and self.row is not None:self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
  if tag=='tr' and self.row is not None:self.rows.append(self.row);self.row=None;self.cell=None
 def handle_data(self,data):
  self.text.append(data)
  if self.cell is not None:self.cell.append(data)
def config():return json.loads((P/'fed-series.json').read_text())
def parse_table(html,table):
 p=Rows();p.feed(html);text=' '.join(' '.join(p.text).split());assert table.replace('_','.') in text, 'table identity mismatch'
 # use latest quarter header, not annual column or system date
 quarters=[re.findall(r'\b(\d{4}):\s*Q([1-4])\b',' '.join(row)) for row in p.rows]
 quarters=[q for q in quarters if len(q)>=2];assert quarters and all(q[-1]==quarters[0][-1] for q in quarters),'missing or inconsistent quarter headers'
 y,q=map(int,quarters[0][-1]);m=q*3;period=date(y,m,calendar.monthrange(y,m)[1]).isoformat()
 releases=re.findall(r'Last Update:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})',text,re.I);assert len(set(releases))==1,'release date missing';release=datetime.strptime(releases[0],'%B %d, %Y').strftime('%Y%m%d')
 assert period<=datetime.strptime(release,'%Y%m%d').date().isoformat(),'period after release'
 data={}
 for row in p.rows:
  codes=[c for c in row if re.fullmatch(r'[A-Z]{2}\d{9}',c)]
  if len(codes)!=1:continue
  code=codes[0];v=row[-1].replace(',','').replace('−','-');assert code not in data,'duplicate series';
  if re.fullmatch(r'-?\d+(?:\.\d+)?',v):data[code]=float(v)
 return period,release,data

def snapshot(bundle):
 cfg=config();d=bundle['date'];release=bundle['release'];assert re.fullmatch(r'\d{8}',release);date.fromisoformat(d);assert d<=datetime.strptime(release,'%Y%m%d').date().isoformat()
 sectors={}
 for sector,c in cfg.items():
  vals=bundle['tables'][c['table']];r={k:vals[code] for k,code in c['totals'].items()};assert all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in r.values())
  r['net']=round(r['assets']-r['liabilities'],1);r['parts']={}
  for mode,groups in c['groups'].items():
   codes=[code for _,ids in groups.values() for code in ids];assert len(codes)==len(set(codes)) and c['totals'][mode] not in codes
   r['parts'][mode]=[[id,label,round(sum(vals[code] for code in ids),1)] for id,(label,ids) in groups.items()]
   assert all(math.isfinite(x[2]) for x in r['parts'][mode]) and abs(sum(x[2] for x in r['parts'][mode])-r[mode])<=.31,(sector,mode,'components mismatch')
  sectors[sector]=r
 return {'date':d,'currency':'USD','scale':1e9,'source':f'美联储 Z.1 四部门金融账户（{release}版，S1M.s / S11.s / S13.s / S12.s）','url':ROOT+release+'/html/S1M_s.htm','extraSources':[ROOT+release+'/html/'+c['table']+'.htm' for c in cfg.values() if c['table']!='S1M_s'],'basis':BASIS,'series':'fed-z1-domestic-financial-accounts-v1','summaryNote':NOTE,'householdLabel':'居民及非营利机构','roundingTolerance':.31,'publishedTotals':{k:round(sum(s[k] for s in sectors.values()),1) for k in ('assets','liabilities','net')},'sectors':sectors}
def collect(fetch=None):
 def live(url):
  req=urllib.request.Request(url,headers={'User-Agent':'WealthAtlas financial research/1.0','Accept':'text/html'});return urllib.request.urlopen(req,timeout=15).read().decode('utf-8',errors='strict')
 tables={};dates=set();releases=set()
 for c in config().values():
  table=c['table'];d,r,vals=parse_table((fetch or live)(ROOT+'current/html/'+table+'.htm'),table);dates.add(d);releases.add(r);tables[table]=vals
 assert len(dates)==len(releases)==1,'mixed releases or quarters'
 return snapshot({'date':dates.pop(),'release':releases.pop(),'tables':tables})
if __name__=='__main__':print(json.dumps(collect(),ensure_ascii=False,indent=2))
