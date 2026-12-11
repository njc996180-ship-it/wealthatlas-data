"""FDIC SOD: branch-level deposits and evidenced institution presence, no resident wealth claim."""
import concurrent.futures as cf
import datetime as dt
import hashlib,json,os,re,time
from collections import defaultdict
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlencode,urlsplit
ROOT=Path(__file__).resolve().parents[1]/'pilot'/'fdic-sod'
STATES=dict(zip('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split(),'01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split()))
FIELDS='YEAR,CERT,NAMEFULL,UNINUMBR,STCNTYBR,DEPSUMBR,STALPBR,BKMO'
URL='https://api.fdic.gov/banks/sod'
def digest(x):return hashlib.sha256(x).hexdigest()
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
def get(url):
    req=Request(url,headers={'Accept':'application/json','User-Agent':'WealthAtlas-public-statistics/1.0'})
    with urlopen(req,timeout=45) as r:
        if r.status!=200 or urlsplit(r.geturl()).hostname!=urlsplit(url).hostname:raise ValueError('origin/status')
        b=r.read(12_000_001)
    if not 0<len(b)<=12_000_000:raise ValueError('size')
    return b
def integer(v):
    if isinstance(v,bool) or not re.fullmatch(r'\d+(?:\.0+)?',str(v)):raise ValueError('integer '+str(v))
    return int(float(v))
def fetch_state(state,year):
    rows=[]; evidence=[];offset=0;seen=set();total=None
    while True:
        query={'filters':f'YEAR:{year} AND STALPBR:"{state}"','fields':FIELDS,'limit':1000,'offset':offset,'sort_by':'UNINUMBR','sort_order':'ASC','format':'json'}
        url=URL+'?'+urlencode(query)
        raw=get(url);j=json.loads(raw)
        n=int(j['meta']['total'])
        if total is None:total=n
        if total!=n:raise ValueError('changing source total')
        page=j['data']
        if not isinstance(page,list) or len(page)>1000 or (not page and offset<total):raise ValueError('incomplete page')
        for x in page:
            r=x['data'];uid=integer(r['UNINUMBR']);cert=integer(r['CERT'])
            if uid in seen or integer(r['YEAR'])!=year or r['STALPBR']!=state or not cert or not uid:raise ValueError('duplicate/scope')
            seen.add(uid);code=str(integer(r['STCNTYBR'])).zfill(5) if r.get('STCNTYBR') not in (None,'') else None
            if code and not code.startswith(STATES[state]):raise ValueError('state/county mismatch')
            val=integer(r['DEPSUMBR']) if r.get('DEPSUMBR') not in (None,'') else None
            name=str(r.get('NAMEFULL') or '').strip()
            if not name:raise ValueError('missing institution')
            rows.append([uid,cert,name,code,val,str(r.get('BKMO',''))])
        evidence.append({'url':url,'sha256':digest(raw),'bytes':len(raw),'rows':len(page)})
        offset+=len(page)
        if offset>=total:break
        time.sleep(.2)
    if len(rows)!=total or total<=0:raise ValueError('state coverage')
    return state,rows,evidence
def aggregate(state,rows,year):
    groups=defaultdict(list)
    for row in rows:
        groups[row[3] or 'unknown'].append(row)
    out={}
    for code,group in sorted(groups.items()):
        banks={}
        for uid,cert,name,geo,value,main in group:
            b=banks.setdefault(cert,{'id':'FDIC-'+str(cert),'name':name,'branches':0,'depositsThousands':0,'missingDeposits':0,'mainOfficeBranches':0})
            b['branches']+=1;b['mainOfficeBranches']+=int(main in ('1','1.0','Y','true','True'))
            if value is None:b['missingDeposits']+=1
            else:b['depositsThousands']+=value
        top=sorted(banks.values(),key=lambda b:(-b['branches'],b['id']))[:5]
        out[code]={'sourceArea':code,'branchCount':len(group),'institutions':len(banks),'reportedDepositsThousands':sum(r[4] for r in group if r[4] is not None),'missingDeposits':sum(r[4] is None for r in group),'representativeInstitutions':top}
    return {'schema':'wealthatlas-fdic-sod-candidate-v1','productionReady':False,'status':'official','period':f'{year}-06-30','state':state,'unit':'USD thousands','source':URL,'scope':'Deposits booked at reporting branches, not resident assets. FDIC certificate is institution ID, not listed parent; branch presence is operating location, not GDP contribution. County codes remain source namespace pending boundary review. Ranking by reported number of branches; no unsupported local GDP.','fields':['UNINUMBR','CERT','NAMEFULL','STCNTYBR','DEPSUMBR','BKMO'],'rows':rows,'groups':out}
def run(year,only=None):
    results={};errors={}
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(fetch_state,s,year):s for s in STATES if not only or s in only}
        for f in cf.as_completed(jobs):
            s=jobs[f]
            try:
                state,rows,evidence=f.result();obj=aggregate(state,rows,year)
                p=ROOT/str(year)/(state+'.json')
                if p.exists():
                    old=json.loads(p.read_text())
                    if old['rows']==obj['rows']:obj=old
                obj['evidence']=evidence
                write(p,obj);results[s]={'branches':len(rows),'countyCodes':sum(k!='unknown' for k in obj['groups']),'missingDeposits':sum(r[4] is None for r in rows),'institutions':len(set(r[1] for r in rows))}
                print(s,results[s],flush=True)
            except Exception as e:errors[s]=str(e);print(s,'FAILED',str(e),flush=True)
    prior={}
    for p in (ROOT/str(year)).glob('??.json'):
        if p.stem in STATES:
            j=json.loads(p.read_text());prior[p.stem]={'branches':len(j['rows']),'countyCodes':sum(k!='unknown' for k in j['groups']),'missingDeposits':sum(r[4] is None for r in j['rows'])}
    write(ROOT/str(year)/'receipt.json',{'year':year,'stateDenominator':51,'successfulThisRun':len(results),'retainedStates':len(prior),'states':prior,'errors':errors,'productionReady':False,'branches':sum(v['branches'] for v in prior.values()),'countyCodes':sum(v['countyCodes'] for v in prior.values())})
    if not results:raise RuntimeError('all sources failed')
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--year',type=int,default=None);p.add_argument('--only',nargs='+',choices=sorted(STATES));a=p.parse_args()
    now=dt.date.today();year=a.year or (now.year if now.month>=10 else now.year-1);run(year,a.only)
