"""Recompute fixed target index from auditable source counts and inspect signed edition.
Full per-geography audit is app/us_coverage.py in the referenced source archive.
Never infer app acceptance from data publication; reuse unaffected slots."""
import base64,json,hashlib,gzip
from pathlib import Path
from fractions import Fraction
from collections import Counter
R=Path(__file__).resolve().parents[1]
C=R/'pilot/us-data-checkpoint.json'
P=R/'production/us-expanded/v1'
def read(p):return json.loads(p.read_bytes())
def digest(b):return hashlib.sha256(b).hexdigest()
def index(lenses):
    assert len(lenses)==7
    return round(float(sum(Fraction(v['available'],v['denominator']) for v in lenses.values())/7)*100,4)
def summarize_eia(p,target):
    raw=p.read_bytes();e=json.loads(raw);groups={};kind_counts=Counter()
    kinds={'I':'investor_owned_utility','Q':'independent_power_producer_or_qualifying_facility','M':'public_operator','P':'public_operator','F':'public_operator','S':'public_operator','C':'cooperative','COM':'commercial_or_industrial_host','IND':'commercial_or_industrial_host'}
    for row in e['rows']:
        _,_,st,co,uid,name,typ,*_=row
        kind=kinds.get(typ,'unknown');kind_counts[kind]+=1
        if not uid or not name or typ not in ('I','Q'):continue
        for g in ('US',st,co):
            if g!='US' and g not in target:continue
            group=groups.setdefault(g,{})
            x=group.setdefault(uid,{'id':'EIA-'+uid,'name':name,'kind':kind,'reportedPlants':0})
            x['reportedPlants']+=1
    cells={}
    for g,m in sorted(groups.items()):
        items=list(m.values())
        cells[g]={'operatorCount':len(items),'investorOwned':sum(x['kind']=='investor_owned_utility' for x in items),'examples':sorted(items,key=lambda x:x['id'])[:5]}
    receipt={'regions':len(cells),'states':sum(g!='US' and len(g)==2 for g in cells),'counties':sum(len(g)==5 for g in cells),'uniqueOperators':cells.get('US',{}).get('operatorCount',0),'threePlus':sum(x['operatorCount']>=3 for x in cells.values()),'investorOwnedThreePlus':sum(x['investorOwned']>=3 for x in cells.values())}
    summary={'schema':'wealthatlas-eia-operator-associations-v1','source':'EIA860','sourceSHA256':e['evidence']['sha256'],'sourceCandidateBlob':hashlib.sha1(('blob '+str(len(raw))+'\0').encode()+raw).hexdigest(),'period':2025,'scope':'I and Q are reported power operators, not verified active parent companies; no local GDP ranking; public operators, cooperatives, COM/IND hosts excluded from power-operator examples. Examples sorted by stable ID, not economic ranking.','kindCounts':dict(kind_counts),'cells':cells,'receipt':receipt,'productionReady':False}
    output=p.parent/'eia-operators.json'
    text=json.dumps(summary,ensure_ascii=False,separators=(',',':'))+'\n'
    if not output.exists() or output.read_text()!=text:output.write_text(text)
    return receipt
def main():
    c=read(C);v=c['coverageProgress']
    d=json.loads(base64.b64decode(read(P/'index.json')['payload'],validate=True))
    b=(P/d['path']).read_bytes();assert digest(b)==d['manifestSHA256']
    m=json.loads(b);assert m['numeric']==d['numeric']
    # Compute complete ACS table geography availability from the published numeric estimate cells.
    # Use PEP 2025 frozen reference; no denominator change on subsequent releases.
    states=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
    pep=read(R/'pilot/us-county-pop/latest-candidate.json')
    target={''}|states|{k for k in pep['counties'] if k[:2] in states};assert len(target)==3196
    out={}
    for table in ('B01001','B14001','B24080','C24010'):
        es=[e for e in m['entries'] if e['source']=='ACS5'+table and e['metric'].endswith(':estimate')]
        if not es:continue
        counts=Counter()
        for e in es:
            period=max(p['lastPeriod'] for p in e['parts'])
            for p in e['parts']:
                if not p['firstPeriod']<=period<=p['lastPeriod']:continue
                z=(P/p['path']).read_bytes();assert digest(z)==p['sha256']
                raw=gzip.decompress(z);assert digest(raw)==p['rawSHA256']
                for r in json.loads(raw)['rows']:
                    if r[3]==period and r[6] is not None:counts[r[1].split('US')[-1]]+=1
        out[table]={'available':sum(counts[g]==len(es) for g in target),'denominator':len(target)}
    if len(out)==4 and all(x['available']==3196 for x in out.values()):
        assert v['after']['population']['denominator']==15980
        v['after']['population'].update(available=15980,official=15980,missing=0,percent=100)
    v['indexBefore']=index(v['before']);v['indexAfter']=index(v['after']);v['deltaPercentagePoints']=round(v['indexAfter']-v['indexBefore'],4)
    v['publishedSourceCoverage']={'sequence':d['sequence'],'manifestSHA256':d['manifestSHA256'],'numeric':d['numeric'],'ACSCompleteTables':out}
    # Candidate-only evidence is not added to the seven published lenses.
    candidate=R/'pilot/us-operating-locations'
    if (candidate/'epa.json').exists():
        f=read(candidate/'epa.json');cells=f['cells']
        eligible=[(a,b,x) for a,b,x in cells if (a=='US' or a in target) and b!='92']
        v['candidateFacilityCoverage']={'source':'ECHO FRS subset','classifiedCells':len(eligible),'threePlusFacilityCells':sum(x['facilityCount']>=3 for a,b,x in eligible),'geographies':len({a for a,b,x in eligible}),'denominator':v['detailed']['representativeSectorGeoCells']['denominator'],'note':'facility evidence only, not enterprise coverage'}
    if (candidate/'eia.json').exists():
        v['candidateEIAOperators']=summarize_eia(candidate/'eia.json',target)
    if (candidate/'fdic.json').exists():
        f=read(candidate/'fdic.json')['cells']
        v['candidateFDIC']={'regions':len(f),'threePlusInstitutions':sum(x['institutions']>=3 for x in f.values()),'note':'candidate source-code joins; retain fixed published coverage until same app audit'}
    if (R/'pilot/census-stc/2025-candidate.json').exists():
        v['candidateStateTaxFY2025']=read(R/'pilot/census-stc/2025-candidate.json')['receipt']
    print(json.dumps(v,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
