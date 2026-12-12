"""Extract explicit TRI parent-company evidence, never treat facility as a firm.
Join county FIPS from RSEI only with exact facility ID/state/county agreement.
Retain source-local relations; no valuation, GDP or headquarters claims."""
import csv,hashlib,io,json,re,urllib.request
from collections import defaultdict,Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'pilot/us-tri-parent'
TRI='https://data.epa.gov/efservice/downloads/tri/mv_tri_basic_download/2024_US/csv'
RSEI='https://www.epa.gov/system/files/other-files/2024-03/facility_data_rsei_v2312.csv'
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'WealthAtlas public statistics/1.0'}),timeout=100) as f:
        b=f.read(200000001);assert f.status==200 and 0<len(b)<=200000000
    try:t=b.decode('utf-8-sig')
    except UnicodeDecodeError:t=b.decode('cp1252')
    reader=csv.DictReader(io.StringIO(t))
    cols={re.sub(r'^\d+\s*[.]\s*','',x.strip()).upper():x for x in reader.fieldnames}
    return reader,cols,{'url':url,'sha256':hashlib.sha256(b).hexdigest(),'bytes':len(b)}
def norm(s):return ' '.join(s.upper().strip().split())
def field(cols,*names):
    for n in names:
        if n in cols:return cols[n]
    raise ValueError('missing '+str(names)+' fields '+str(list(cols)[:40]))
def main():
    rr,c,ev=get(RSEI)
    rid=field(c,'FACILITYID');rf=field(c,'FIPS');rs=field(c,'STATE');rc=field(c,'COUNTY')
    cross=defaultdict(set)
    for line,row in enumerate(rr,2):
        f=row[rf].strip().zfill(5)
        if re.fullmatch(r'\d{5}',f) and f!='00000' and row[rid].strip():
            cross[norm(row[rid])].add((f,norm(row[rs]),norm(row[rc])))
    # Frozen ACS county identifiers; never invent a mapping.
    p=ROOT/'pilot/us-effective-gaps/B25081.json';acs=json.loads(p.read_bytes())
    counties={g.split('US')[1] for g,v in acs['rows'] if g.startswith('050')}
    tr,c,te=get(TRI)
    fields={k:field(c,*v) for k,v in {'year':['YEAR'],'id':['TRIFID','TRIFD','TRI FACILITY ID'],'frs':['FRS ID','FRS_ID'],'county':['COUNTY'],'state':['STATE','ST'],'parent':['PARENT CO NAME'],'duns':['PARENT CO DB NUM'],'standard':['STANDARDIZED PARENT COMPANY NAME','STANDARDIZED PARENT CO NAME','STANDARD PARENT CO NAME'],'federal':['FEDERAL FACILITY IND','FEDERAL FACILITY'],'naics':['PRIMARY NAICS']}.items()}
    rejected=Counter();facilities=defaultdict(dict);total=0
    missing={'','NA','N/A','NONE','NO PARENT COMPANY','NO PARENT','NOT APPLICABLE','NOT AVAILABLE','UNKNOWN','NULL','0'}
    for line,row in enumerate(tr,2):
        total+=1
        v={k:norm(row[col]) for k,col in fields.items()}
        if v['year']!='2024':raise ValueError('wrong reporting year')
        if v['federal'] not in ('NO','N'):rejected['federal_or_unknown']+=1;continue
        if v['parent'] in missing or v['standard'] in missing:rejected['no_explicit_parent']+=1;continue
        if not re.fullmatch(r'\d{6}',v['naics']):rejected['invalid_naics']+=1;continue
        matches=cross.get(v['id'],set());matches={f for f,st,co in matches if st==v['state'] and co==v['county'] and f in counties}
        if len(matches)!=1:rejected['unmatched_or_ambiguous_county']+=1;continue
        f=next(iter(matches));duns=re.sub(r'[- ]','',v['duns'])
        if not re.fullmatch(r'\d{9}',duns) or len(set(duns))==1:duns=''
        key=(f,v['naics'],v['standard'],v['parent'],duns,v['frs'])
        facilities[v['id']].setdefault(key,line)
    rows=[];conflicts=0
    for id,values in sorted(facilities.items()):
        # Multiple chemical reports do not multiply facilities; conflicting parent/geography/industry withheld.
        if len(values)!=1:conflicts+=1;continue
        (f,n,standard,parent,duns,frs),line=next(iter(values.items()))
        rows.append([id,frs,f,n,standard,parent,duns,line])
    assert len(rows)>1000
    # DUNS is evidence, not a guaranteed identifier of the standardized ultimate parent.
    # Group only by EPA-standardized parent label, call counts labels not legal firms.
    groups=defaultdict(lambda:defaultdict(set));geo=defaultdict(set)
    for id,frs,f,n,std,parent,duns,line in rows:
        for g in ('USA',f[:2],f):
            groups[g,n[:3]][std].add(id);geo[g].add(std)
    top=[]
    for (g,n),parents in sorted(groups.items()):
        chosen=sorted(parents,key=lambda k:(-len(parents[k]),k))[:5]
        top.append([g,n,[[k,len(parents[k]),sorted(parents[k])[:5]] for k in chosen],len(parents)])
    cov={k:{'any':sum(len(g)==n for g in geo if g!='USA') if n!=3 else int('USA' in geo),'threePlus':sum(len(v)>=3 and ((g=='USA') if n==3 else len(g)==n) for g,v in geo.items())} for k,n in [('country',3),('state',2),('county',5)]}
    receipt={'schema':'wealthatlas-tri-parent-receipt-v1','year':2024,'scope':'Explicit facility-reported US parent and EPA-standardized label; RSEI v2.3.12 (RY2022) county crosswalk only for agreeing facility ID, state and county; excludes conflicts. Historical reporting evidence, not current ownership verification, headquarters, company valuation, or industry output. No individual contacts retained.','evidence':[ev,te],'dictionary':'https://www.epa.gov/toxics-release-inventory-tri-program/tri-basic-data-files-calendar-years-1987-present','countyTargetSHA256':hashlib.sha256(p.read_bytes()).hexdigest(),'inputForms':total,'distinctFacilities':len(rows),'excludedConflictingFacilities':conflicts,'rejectedForms':dict(rejected),'parentLabels':len({r[4] for r in rows}),'geographyCoverage':cov,'geoIndustryCells':len(top),'cellsWithThreePlus':sum(x[3]>=3 for x in top),'countyIndustryCells':sum(len(x[0])==5 for x in top),'countyIndustryCellsWithThreePlus':sum(len(x[0])==5 and x[3]>=3 for x in top)}
    OUT.mkdir(parents=True,exist_ok=True)
    for name,obj in [('receipt.json',receipt),('facility-parent-relations.json',{'columns':['triFacilityId','frsId','sourceCountyFIPS','facilityNAICS','epaStandardizedParent','reportedParent','reportedParentDUNS','sourceLine'],'rows':rows}),('representatives.json',{'columns':['geo','naics3','selectedParentLabelFacilityCountEvidence','distinctParentLabels'],'rows':top})]:
        (OUT/name).write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':'))+'\n')
    print(json.dumps(receipt),flush=True)
if __name__=='__main__':main()
