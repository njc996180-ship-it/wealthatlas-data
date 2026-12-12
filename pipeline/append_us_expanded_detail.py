"""Use already collected CBP and EIA data for a strictly additive sequence 4 candidate."""
import json,base64,gzip,re
from collections import defaultdict,Counter
from pathlib import Path
from normalize_us_bulk import ROOT,P,O,ns,raw,sha,put,load,metric
from fdic_sod import STATES
OUT=ROOT/'production/us-expanded/v2';ns['OUT']=OUT
def readobj(ref):
    z=(OUT/ref['path']).read_bytes();assert sha(z)==ref['sha256']
    b=gzip.decompress(z);assert sha(b)==ref['rawSHA256'];return json.loads(b)
def main():
    d=json.loads(base64.b64decode(load(OUT/'index.json')['payload']))
    assert d['sequence']==3 and d['numeric']==1288647
    b=(OUT/d['path']).read_bytes();assert sha(b)==d['manifestSHA256']
    m=json.loads(b);ns['m']=m
    oldnumeric=m['numeric'];oldrows=m['rows'];oldentries={x['metric'] for x in m['entries']}
    # CBP: source county codes and actual 3-digit NAICS rows, never sum detail into GDP.
    s='CBP2023';e=s+':2023';groups=defaultdict(list);seen=set();counts=Counter()
    keys={row[2] for ref in m['directories'][s] for row in readobj(ref)['rows'] if row[3]=='county'}
    for f in sorted((P/'cbp').glob('*.json.gz')):
        doc=json.loads(gzip.decompress(f.read_bytes()))
        for row in doc['rows']:
            x=dict(zip(doc['columns'],row));k=x['naics']
            if not re.fullmatch(r'\d{3}(?:---|///)',k):continue
            k=k[:3]+'---'
            g=x['fipstate']+x['fipscty']
            if g not in keys:continue
            assert (g,k) not in seen;seen.add((g,k))
            for fld in ('est','emp','ap'):
                flag=x.get(fld+'_nf','');v=x[fld]
                valid=bool(re.fullmatch(r'\d+(?:\.\d+)?',v or '')) and (fld=='est' or flag in ('G','H','L',''))
                counts[fld]+=valid
                groups[k+':'+fld].append((g,'2023',v if valid else None,'official' if valid else 'missing',k+' '+fld+' noise flag='+flag))
    print('CBP three-digit observed',len(seen),len(groups),flush=True)
    assert len(seen)>0 and groups
    for k,rr in sorted(groups.items()):
        assert s+':'+k not in oldentries
        fld=k.split(':')[1];metric(s,e,k,'USD' if fld=='ap' else 'count',1000 if fld=='ap' else 1,'business_pattern','NAICS '+k.split(':')[0]+' '+{'est':'Establishments','emp':'Employment','ap':'Annual payroll'}[fld],rr)
    cbp={'regionIndustryRows':len(seen),'threeDigitIndustries':len(groups)//3,'numeric':sum(counts.values()),'metrics':dict(counts),'countyCodes':len({g for g,k in seen})}
    # EIA: actual reported I and Q operator IDs and local plant counts, not market cap or GDP.
    s='EIA860';e=s+':2025';d0=load(O/'eia.json');directory=[row for ref in m['directories'][s] for row in readobj(ref)['rows']]
    areas={row[2] for row in directory};groups=defaultdict(Counter);names={};types={}
    reportedTypes=defaultdict(set)
    for row in d0['rows']:
        if row[4]:reportedTypes[row[4]].add(row[6])
    ambiguous={uid for uid,tt in reportedTypes.items() if len(tt)>1}
    for pid,pname,st,co,uid,name,typ,kind,county in d0['rows']:
        if typ not in ('I','Q') or not uid or not name or uid in ambiguous:continue
        if uid in types and types[uid]!=typ:raise ValueError('operator type conflict '+uid)
        types[uid]=typ;names.setdefault(uid,name)
        for g in ('US',st,co):
            if g in areas:groups[(g,typ)][uid]+=1
    rows=defaultdict(list);covered=defaultdict(set)
    for (g,typ),c in sorted(groups.items()):
        key='investor_owned_operator_plants' if typ=='I' else 'independent_operator_plants'
        if typ=='I' and len(c)>=3:covered['investorOwned3plus'].add(g)
        if typ=='Q' and len(c)>=3:covered['independent3plus'].add(g)
        for uid,n in sorted(c.items()):
            ident=g+':EIA-'+uid;directory.append([s+':'+ident,s,ident,'institution',s+':'+g,names[uid],None,'unpartitioned'])
            rows[key].append((ident,'2025',n,'official_derived','EIA utility ID '+uid+'; type '+typ+'; reported plant count'))
    assert len({x[0] for x in directory})==len(directory)
    ns['directory'](s,directory)
    for k,rr in sorted(rows.items()):
        metric(s,e,k,'count',1,'operator_presence','Reported plants per '+('investor-owned utility' if k.startswith('investor') else 'independent power producer / qualifying facility')+' (not valuation)',rr)
    eia={'ambiguousOperatorIdsExcluded':len(ambiguous),'operatorIds':len(types),'investorOwnedOperatorIds':sum(x=='I' for x in types.values()),'independentOperatorIds':sum(x=='Q' for x in types.values()),'namedRegionOperatorAssociations':sum(map(len,rows.values())),'investorOwned3plusGeographies':len(covered['investorOwned3plus']),'independent3plusGeographies':len(covered['independent3plus']),'investorOwned3plusByLevel':dict(Counter('country' if x=='US' else 'state' if len(x)==2 else 'county' for x in covered['investorOwned3plus'])),'scope':'I/Q EIA operating entities; named associations by source geography only; distinct from enterprise valuations or total production. Investor-owned subset separate from Q and public entities.'}
    b=raw(m);assert len(b)<4000000;h=sha(b);put(OUT/'manifests'/(h+'.json'),b)
    desc={'schema':'wealthatlas-signed-compact-index-v1','dataset':'us-expanded','sequence':4,'minAppVersion':85,'manifestSHA256':h,'manifestBytes':len(b),'path':'manifests/'+h+'.json','rows':m['rows'],'numeric':m['numeric']}
    assert m['numeric']-oldnumeric==cbp['numeric']+eia['namedRegionOperatorAssociations']
    put(OUT/'candidate-descriptor-4.json',raw(desc))
    receipt={'descriptor':desc,'baseSequence':3,'newNumeric':m['numeric']-oldnumeric,'newRows':m['rows']-oldrows,'CBP':cbp,'EIA':eia,'status':'staged, unsigned; source files reused'}
    put(OUT/'candidate-receipt-4.json',raw(receipt));print(json.dumps(receipt),flush=True)
if __name__=='__main__':main()
