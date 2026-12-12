"""Normalize acquired data into the existing compact fact schema, without activating it."""
import base64,csv,gzip,hashlib,io,json,re,zipfile,math
from pathlib import Path
from collections import defaultdict,Counter
from decimal import Decimal
from urllib.request import urlopen,Request
from fdic_sod import STATES
from coverage_progress import main as audit
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/'pilot/us-bulk-gaps'; OUT=P/'compact-candidate'; O=ROOT/'pilot/us-operating-locations'
# Reuse the existing pure compact-format helper definitions, before source-specific entrypoint.
helper=(ROOT/'pipeline/package_us_expanded.py').read_text().split('# Federal Reserve official S1.b',1)[0]
ns={'__file__':str(ROOT/'pipeline/package_us_expanded.py')}
exec(compile(helper,'package_us_expanded helpers','exec'),ns)
ns['OUT']=OUT
source,directory,metric,raw,sha,load,put=[ns[x] for x in ('source','directory','metric','raw','sha','load','put')]
m=ns['m'];stats={}
pep=load(ROOT/'pilot/us-county-pop/latest-candidate.json')
state_names={v['name']:k for k,v in pep['states'].items() if k in STATES.values()}
target=set(pep['counties']) & {k for k in pep['counties'] if k[:2] in STATES.values()}
assert len(target)==3144
def numeric(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
def parse(v):
    if v is None or not re.fullmatch(r'-?\d+(?:\.\d+)?',str(v).strip()):return None
    return Decimal(str(v))
def geo(s,keys):
    # Source-specific codes; no assertion of boundary equivalence.
    result=[]
    for k in sorted(set(keys)|{'US'}):
        level='country' if k=='US' else 'state' if len(k)==2 else 'county'
        parent=None if k=='US' else s+':US' if level=='state' else s+':'+k[:2]
        label='United States' if k=='US' else pep['states'].get(k,{}).get('name',pep['counties'].get(k,{}).get('name',k))
        result.append([s+':'+k,s,k,level,parent,label,None,'unpartitioned'])
    directory(s,result)
def begin(s,p,period,scope,policy):
    d=load(p);ev=d['evidence'];return d,source(s,period,[p],ev['url'],ev['sha256'],policy,scope)
def sipp(k):
    s='SIPP2024'+k.capitalize();p=P/(k+'.json')
    d,e=begin(s,p,'2024','Official household survey; medians/means conditional on ownership; wealth mean excludes top 1%; standard errors distinct; no social net wealth or sum of medians. See per-sheet notes.','https://www.census.gov/programs-surveys/sipp/methodology/sampling.html')
    groups={};geos=set();n=0;missing=0
    for sheet in d['sheets']:
        a=sheet['rows'];start=next(i for i,x in enumerate(a) if x and x[0]=='State')
        end=next(i for i,x in enumerate(a) if x and x[0]=='Total')
        title=a[1][0];head=a[start:end];names=[None]*len(head);rows={}
        for ri,row in enumerate(a[end:],end+1):
            if not row:continue
            g='US' if row[0]=='Total' else state_names.get(row[0])
            if not g:continue
            if g in rows:raise ValueError('duplicate state')
            rows[g]=(ri,row);geos.add(g)
        assert len(rows)==52,(k,sheet['name'],len(rows))
        width=max(len(row) for _,row in rows.values())
        for col in range(1,width):
            parts=[]
            for j,h in enumerate(head):
                if col<len(h) and h[col] is not None:names[j]=str(h[col]).strip()
                if names[j]:parts.append(names[j])
            label=' / '.join(parts)
            count='Number of Households' in label
            percent='Percent' in title or 'Ownership Rates' in title
            is_se=sheet['name'].endswith('A')
            # Household counts repeated in SE sheets are counts, not standard errors.
            unit,scale=('count',1000) if count else ('percent',1) if percent else ('USD',1)
            kind='survey_household_count' if count else 'survey_standard_error' if is_se else 'survey_household_statistic'
            rr=[]
            for g,(ri,row) in rows.items():
                v=row[col] if col<len(row) else None
                ok=numeric(v);n+=ok;missing+=not ok
                rr.append((g,'2024',v if ok else None,'official_survey_estimate' if ok else 'missing',sheet['name']+'!R'+str(ri)+'C'+str(col+1)+' '+('' if ok else str(v))))
            groups[sheet['name'].replace(' ','')+':C'+str(col+1)]=(unit,scale,kind,title+' / '+label,rr)
    geo(s,geos)
    for key,(u,sc,k,label,rr) in groups.items():metric(s,e,key,u,sc,k,label,rr)
    stats[s]={'numeric':n,'missing':missing,'geographies':len(geos),'metrics':len(groups)}
def irs():
    s='IRSSOI2023';p=P/'irs.json';d,e=begin(s,p,'2023','Federal individual income tax returns by filing address, source geography; not local government revenue. Dollar amounts in thousands.','https://www.irs.gov/statistics/soi-tax-stats-county-data-2023')
    fields={'N1':('count',1,'Number of returns'),'A00100':('USD',1000,'Adjusted gross income'),'A00200':('USD',1000,'Salaries and wages'),'A00300':('USD',1000,'Taxable interest'),'A00600':('USD',1000,'Ordinary dividends'),'A01000':('USD',1000,'Net capital gain less loss'),'A06500':('USD',1000,'Income tax amount'),'A10300':('USD',1000,'Total tax liability')}
    rows=defaultdict(list);keys=set();counts=Counter()
    for row in d['rows']:
        x=dict(zip(d['columns'],row));st=x['STATEFIPS'].zfill(2);co=x['COUNTYFIPS'].zfill(3)
        if st not in STATES.values():continue
        g=st if co=='000' else st+co
        # County source codes not mapped to current boundaries; retain historical codes.
        if co=='999':continue
        if g in keys:raise ValueError('duplicate IRS geography')
        keys.add(g)
        for k in fields:
            v=parse(x[k]);counts[k]+=v is not None
            rows[k].append((g,'2023',v,'official' if v is not None else 'missing',k+' '+x['COUNTYNAME']))
    geo(s,keys|{k[:2] for k in keys})
    for k,(u,scale,label) in fields.items():metric(s,e,k,u,scale,'federal_return_statistics',label,rows[k])
    stats[s]={'numeric':sum(counts.values()),'geographies':len(keys),'countyCodeOverlap':len(keys&target),'metrics':dict(counts)}
def cbp():
    s='CBP2023';p=P/'cbp.json';d,e=begin(s,p,'2023','County Business Patterns; private-sector establishment count, employment and payroll; noise flags retained. Missing/suppressed values not zero-filled. Not GDP or company count.','https://www.census.gov/programs-surveys/cbp/technical-documentation.html')
    groups=defaultdict(list);keys=set();seen=set();counts=Counter()
    # All industry detail is retained in raw/state partitions; compact broad sector facts only.
    for f in sorted((P/'cbp').glob('*.json.gz')):
        doc=json.loads(gzip.decompress(f.read_bytes()))
        for r in doc['rows']:
            x=dict(zip(doc['columns'],r));k=x['naics']
            if k!='------' and not re.fullmatch(r'\d\d----',k):continue
            g=x['fipstate']+x['fipscty']
            if g[:2] not in STATES.values() or g[-3:] in ('000','999'):continue
            assert (g,k) not in seen;seen.add((g,k));keys.add(g)
            for fld,u,scale in [('est','count',1),('emp','count',1),('ap','USD',1000)]:
                flag=x.get(fld+'_nf','')
                v=parse(x[fld])
                # D/S suppression explicit, noise flags G/H retained in locator.
                if flag in ('D','S') or (fld!='est' and flag not in ('G','H','L','')):v=None
                counts[fld]+=v is not None
                groups[k+':'+fld].append((g,'2023',v,'official' if v is not None else 'missing',k+' '+fld+' noise flag='+flag))
    geo(s,keys|{k[:2] for k in keys})
    for key,rr in groups.items():
        k,fld=key.split(':');metric(s,e,key,'USD' if fld=='ap' else 'count',1000 if fld=='ap' else 1,'business_pattern','NAICS '+k+' '+{'est':'Establishments','emp':'Employment','ap':'Annual payroll'}[fld],rr)
    stats[s]={'numeric':sum(counts.values()),'sourceCountyCodes':len(keys),'countyCodeOverlap':len(keys&target),'regionSectorRows':len(seen),'metrics':dict(counts)}
def stc():
    s='CensusSTC2025';p=ROOT/'pilot/census-stc/2025-candidate.json';d=load(p)
    e=source(s,'2025',[p],d['source'],sha(p.read_bytes()),'https://www.census.gov/programs-surveys/stc.html','State government taxes only, national excludes DC; X not applicable. Unit thousands USD.')
    keys=['US' if a=='US' else STATES[a] for a in d['columns'][1:]];geo(s,keys)
    for r in d['rows']:
        metric(s,e,r[0],'USD',1000,'state_tax','State tax item '+r[0],[(g,'2025',parse(v),'official' if v!='X' else 'not_applicable',r[0]+' '+a) for a,g,v in zip(d['columns'][1:],keys,r[1:])])
    stats[s]={'numeric':d['receipt']['numeric'],'notApplicable':d['receipt']['notApplicable'],'geographies':len(keys)}
def operating():
    # Reuse prior facility & operator candidates; distinct identities, no implied company rank.
    s='EPAFRS';p=O/'epa.json';d,e=begin(s,p,'2026-12-05','ECHO FRS regulated facility examples, not enterprise owners; multiple sector affiliations nonadditive.','https://www.epa.gov/frs')
    dd={};groups=defaultdict(list);examples=0
    for g,sec,x in d['cells']:
        dd[g]=1
        groups[sec].append((g,'2026-12-05',x['facilityCount'],'official_derived','FRS unique facility/sector association'))
    geo(s,dd.keys())
    for sec,rr in groups.items():metric(s,e,sec,'count',1,'facility_presence','NAICS '+sec+' classified facilities',rr)
    stats[s]={'numeric':sum(map(len,groups.values())),'geographies':len(dd),'examplesRemainInSource':True}
    s='EIA860';p=O/'eia-operators.json';d=load(p);original=load(O/'eia.json')
    e=source(s,'2025',[p,O/'eia.json'],original['evidence']['url'],original['evidence']['sha256'],'https://www.eia.gov/electricity/data/eia860/','Operating power entities only; examples sorted by ID not valuation; public and cooperative entities excluded from I/Q counts.')
    keys=set(d['cells']);geo(s,keys|{g[:2] for g in keys if len(g)==5})
    for k in ('operatorCount','investorOwned'):
        metric(s,e,k,'count',1,'operator_presence',k,[(g,'2025',x[k],'official_derived','EIA reported utility/operator IDs') for g,x in d['cells'].items()])
    stats[s]={'numeric':len(keys)*2,'geographies':len(keys),'operators':d['receipt']['uniqueOperators'],'examplesRemainInSource':True}
def main():
    for k in ('wealth','debt'):sipp(k)
    irs();cbp();stc();operating()
    b=raw(m);put(OUT/'manifest.json',b)
    # Read back new manifest + all compressed objects and reconcile each fact count.
    refs=set();total=0
    for entry in m['entries']:
        for p in entry['parts']:
            z=(OUT/p['path']).read_bytes();assert sha(z)==p['sha256']
            b2=gzip.decompress(z);assert sha(b2)==p['rawSHA256'];j=json.loads(b2)
            assert len(j['rows'])==p['rows'];assert sum(r[6] is not None for r in j['rows'])==p['numeric']
            total+=p['numeric'];refs.add(p['sha256'])
    assert total==m['numeric']
    result={'schema':'wealthatlas-bulk-compact-receipt-v1','sourceCoverage':stats,'manifestSHA256':sha(b),'numeric':total,'rows':m['rows'],'observationObjects':len(refs),'status':'unsigned candidate, existing client whitelist does not accept new source identifiers; production index unchanged'}
    put(P/'compact-receipt.json',raw(result));print(json.dumps(result),flush=True)
if __name__=='__main__':main()
