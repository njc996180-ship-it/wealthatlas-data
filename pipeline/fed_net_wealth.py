"""Official US consolidated national net wealth; not household wealth or regional estimate."""
import re,json,hashlib,datetime as dt
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request,urlopen
URL='https://www.federalreserve.gov/releases/z1/current/html/S1_b.htm'
ROOT=Path(__file__).resolve().parents[1]/'pilot'/'fed-net-wealth'
class Table(HTMLParser):
    def __init__(self):super().__init__();self.rows=[];self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        elif tag in ('td','th') and self.row is not None:self.cell=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None and self.row is not None:self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        elif tag=='tr' and self.row is not None:self.rows.append(self.row);self.row=None;self.cell=None
def collect():
    with urlopen(Request(URL,headers={'User-Agent':'WealthAtlas-public-statistics/1.0'}),timeout=45) as response:
        if response.status!=200 or not response.geturl().startswith('https://www.federalreserve.gov/'):raise ValueError('source')
        raw=response.read(2_000_001)
    assert 0<len(raw)<=2_000_000
    p=Table();p.feed(raw.decode('utf-8'))
    header=next(r for r in p.rows if 'Series' in r and any(re.fullmatch(r'20\d\d(?::Q[1-4])?',c) for c in r))
    periods=[c for c in header if re.fullmatch(r'20\d\d(?::Q[1-4])?',c)];assert len(periods)>=7
    rows={}
    for r in p.rows:
        codes=[(k,x) for k,x in enumerate(r) if re.fullmatch(r'[A-Z]{2}\d{9}',x)]
        if len(codes)!=1:continue
        k,code=codes[0];vals=r[k+1:k+1+len(periods)]
        if len(vals)!=len(periods) or not all(re.fullmatch(r'-?[\d,]+(?:\.\d+)?',v) for v in vals):continue
        series=[str(Decimal(v.replace(',',''))) for v in vals]
        if code in rows:
            assert rows[code]['values']==series
            continue
        rows[code]={'label':r[k-1],'values':series}
    total='FL892090005';components=['LM152010005','LM112010005','LM662090003','LM882010405','LM315015005','LM212010095','FL882090265']
    assert total in rows and all(k in rows for k in components)
    diffs=[]
    for ix,y in enumerate(periods):
        published=Decimal(rows[total]['values'][ix]);calc=sum(Decimal(rows[k]['values'][ix]) for k in components);diff=abs(published-calc)
        assert diff<=Decimal('0.4'),(y,str(diff))
        diffs.append(str(diff))
    sha=hashlib.sha256(raw).hexdigest();ROOT.mkdir(parents=True,exist_ok=True);(ROOT/'raw').mkdir(exist_ok=True);(ROOT/'raw'/f'{sha}.html').write_bytes(raw)
    obj={'schema':'wealthatlas-net-wealth-source-v1','productionReady':False,'geoId':'USA','status':'official','unit':'USD','scale':1000000000,'sourceURL':URL,'sourceSHA256':sha,'periods':periods,'rows':rows,'totalSeries':total,'nonoverlappingIdentityComponents':components,'identityChecks':len(diffs),'identityMaxErrorBillionUSD':str(max(map(Decimal,diffs))),'scope':'Federal Reserve S1.b. Outstanding end-period current dollars. Net wealth includes corporate economic value under published derivation and net cross-border claims. Household net worth is a different series. No local wealth estimate implied. Annual observations duplicate Q4; never sum time points.'}
    (ROOT/'latest-candidate.json').write_text(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    print('FED PASS',len(rows),len(periods),obj['identityChecks'],obj['identityMaxErrorBillionUSD'],periods[-1],rows[total]['values'][-1],flush=True)
if __name__=='__main__':collect()
