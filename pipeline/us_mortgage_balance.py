"""First-lien mortgage liabilities: actual published state/national survey aggregates.
County estimates are withheld unless independently validated at county level.
FHFA 2026-09-30 release; series, units and VALUE1 checked against June 2026 dictionary."""
import csv,hashlib,io,json,zipfile,urllib.request
from pathlib import Path
from decimal import Decimal
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'pilot/us-mortgage-balance'
URL='https://www.fhfa.gov/document/d/nmdb/nmdb-outstanding-mortgage-statistics-states-quarterly.zip'
NATIONAL='https://www.fhfa.gov/document/d/nmdb/nmdb-outstanding-mortgage-statistics-national-census-areas-quarterly.zip'
S={'TOT_UPB':1000000000,'TOT_LOANS':1000,'AVE_MTMLTV':1}
ST='AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'WealthAtlas public statistics/1.0'}),timeout=60) as f:
        b=f.read(120000001)
        assert f.status==200 and len(b)<=120000000
    z=zipfile.ZipFile(io.BytesIO(b))
    p=[n for n in z.namelist() if n.lower().endswith('.csv')];assert len(p)==1,p
    raw=z.read(p[0])
    rows=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    out=[];keys=set()
    assert set(['SERIESID','GEOLEVEL','GEOID','GEONAME','MARKET','PERIOD','SUPPRESSED','VALUE1'])<=set(rows.fieldnames),rows.fieldnames
    for line,r in enumerate(rows,2):
        if r['MARKET'].strip()!='All Mortgages' or r['SERIESID'] not in S:continue
        if r['GEOID'] not in ST+['USA'] or r['PERIOD']<'2020Q1':continue
        if r['GEOLEVEL'] not in ('State','National'):continue
        k=(r['GEOID'],r['PERIOD'],r['SERIESID']);assert k not in keys,k;keys.add(k)
        value=None if r['SUPPRESSED']!='0' or r['VALUE1'].strip() in ('','.','NA') else Decimal(r['VALUE1'])
        assert value is None or (value.is_finite() and value>=0)
        out.append([*k,r['GEONAME'],r['SUPPRESSED'],r['VALUE1'],None if value is None else str(value*S[r['SERIESID']]),line])
    assert out
    return out,{'url':url,'sha256':hashlib.sha256(b).hexdigest(),'bytes':len(b),'csv':p[0],'csvSHA256':hashlib.sha256(raw).hexdigest()}
def main():
    rows=[];evidence=[]
    for url in (URL,NATIONAL):
        a,b=get(url);rows+=a;evidence.append(b)
    d={tuple(r[:3]):Decimal(r[6]) for r in rows if r[6] is not None}
    assert len(d)==sum(r[6] is not None for r in rows)
    latest=max(k[1] for k in d);assert latest=='2026Q2',latest
    assert all((g,latest,'TOT_UPB') in d for g in ST+['USA'])
    checks=[]
    for p in sorted({k[1] for k in d}):
        if not all((g,p,'TOT_UPB') in d for g in ST+['USA']):continue
        total=d['USA',p,'TOT_UPB'];delta=sum(d[g,p,'TOT_UPB'] for g in ST)-total
        checks.append({'period':p,'stateSumMinusNationalUSD':str(delta),'relativeDifference':str(abs(delta)/total)})
    assert len(checks)>=20
    # Match state 2020–24 ACS survey proxies to Q4 2024 observed mortgage balances.
    # This is a cross-state proxy diagnostic, NOT county holdout or a household equity estimate.
    p=ROOT/'pilot/us-effective-gaps/B25082.json';doc=json.loads(p.read_bytes())
    codes='01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split()
    assert len(codes)==len(ST)==51
    cross=dict(zip(codes,ST))
    x={cross[g[-2:]]:Decimal(v[1][0]) for g,v in doc['rows'] if g.startswith('040') and g[-2:] in cross and v[1][0] is not None}
    assert len(x)==51
    y={g:d[g,'2024Q4','TOT_UPB'] for g in x}
    predictions=[]
    for g in sorted(x):
        ratio=sum(y[k] for k in x if k!=g)/sum(x[k] for k in x if k!=g)
        pred=x[g]*ratio
        predictions.append({'state':g,'observed':str(y[g]),'predicted':str(pred),'ratio':str(ratio),'relativeError':str(abs(pred-y[g])/y[g])})
    wape=sum(abs(Decimal(v['predicted'])-Decimal(v['observed'])) for v in predictions)/sum(y.values())
    receipt={'source':'FHFA NMDB aggregate survey statistics; 5% nationally representative first-lien closed-end residential mortgage sample; excludes important debt categories; geography is source geography','release':'2026-09-30','dictionary':'https://www.fhfa.gov/document/d/nmdb/nmdb-aggregate-statistics-data-dictionary-technical-notes-2026q1.pdf','evidence':evidence,'latest':latest,'statesIncludingDC':51,'national':1,'numeric':len(d),'stateSumChecks':checks,'crossStateHoldout':{'period':'2024Q4 versus ACS 2020-2024 housing with mortgages','inputSHA256':hashlib.sha256(p.read_bytes()).hexdigest(),'predictions':predictions,'wape':str(wape),'countyValidation':False,'countyEstimatesPublished':0},'status':'source-level candidate only; not total household debt or social net wealth; do not subtract from ACS total housing value without ownership/time reconciliation'}
    OUT.mkdir(parents=True,exist_ok=True)
    for n,v in [('source-values.json',rows),('receipt.json',receipt)]: (OUT/n).write_text(json.dumps(v,ensure_ascii=False,separators=(',',':'))+'\n')
    print(json.dumps({'numeric':len(d),'latest':latest,'states':51,'checks':len(checks),'crossStateWAPE':str(wape)}),flush=True)
if __name__=='__main__':main()
