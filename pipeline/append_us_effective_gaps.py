"""Append previously collected housing/tax facts using existing compact contract.
No new acquisition, no signing, no activation; requires app>=86 source registration."""
import base64,json,gzip
from collections import defaultdict,Counter
from pathlib import Path
from normalize_us_bulk import ROOT,ns,raw,sha,put,load,metric,source,directory
OUT=ROOT/'production/us-expanded/v2';ns['OUT']=OUT
P=ROOT/'pilot/us-effective-gaps'
def main():
    d=json.loads(base64.b64decode(load(OUT/'index.json')['payload'],validate=True))
    assert d['sequence']==4 and d['numeric']==1625141
    b=(OUT/d['path']).read_bytes();assert sha(b)==d['manifestSHA256']
    m=json.loads(b);ns['m']=m
    receipt=load(P/'receipt.json')['results'];counts={}
    for table,unit,kind in [('B25075','count','housing_distribution'),('B25077','USD','housing_median'),('B25081','count','mortgage_status_count'),('B25082','USD','housing_gross_assets')]:
        p=P/(table+'.json');assert sha(p.read_bytes())==receipt[table]['sha256']
        doc=load(p);s='ACS5'+table
        assert s not in m['directories'] and doc['source']==table
        e=source(s,'2020-2024',[p],doc['evidence'][0]['url'],doc['evidence'][0]['sha256'],'https://www.census.gov/programs-surveys/acs/technical-documentation.html',doc['scope'])
        D=[];groups=defaultdict(list);keys={g for g,_ in doc['rows']}
        for g,vals in doc['rows']:
            code=g.split('US')[1];level={'010':'country','040':'state','050':'county'}[g[:3]]
            parent=None if level=='country' else '0100000US' if level=='state' else '0400000US'+code[:2]
            assert parent is None or parent in keys
            D.append([s+':'+g,s,g,level,None if parent is None else s+':'+parent,g,None,'unpartitioned'])
            assert len(vals)==len(doc['fields'])
            for f,(v,moe,a,b) in zip(doc['fields'],vals):
                for tag,num,rawv,k in [('estimate',v,a,kind),('moe',moe,b,'survey_margin_of_error')]:
                    assert num is None or str(num)==rawv
                    groups[(f['id']+':'+tag,f['label'],k)].append((g,'2020-2024',num,'official_survey_estimate' if num is not None else 'missing',f['id']+' '+tag+' raw='+rawv))
        directory(s,D);before=m['numeric']
        for (key,label,k),rr in sorted(groups.items()):metric(s,e,key,unit,1,k,label+' / '+key.rsplit(':',1)[1],rr)
        counts[s]=m['numeric']-before
        assert counts[s]==receipt[table]['numeric']+receipt[table]['marginOfError']
    # Existing 2023 finance source/release and directory: append only new metric IDs.
    p=P/'finance-tax-items-2023.json';assert sha(p.read_bytes())==receipt['finance']['sha256']
    doc=load(p);s='CensusGovFin2023';e=s+':2023'
    old={x[0] for x in m['metrics']};keys=set()
    for ref in m['directories'][s]:
        z=(OUT/ref['path']).read_bytes();assert sha(z)==ref['sha256']
        b=gzip.decompress(z);assert sha(b)==ref['rawSHA256']
        keys.update(x[2] for x in json.loads(b)['rows'])
    flags={'R':'reported','I':'census_imputation','S':'substitute_source','A':'census_adjustment','M':'missing','N':'not_applicable'}
    groups=defaultdict(list);seen=set()
    for g,name,k,v,flag,line in doc['rows']:
        assert g in keys and (g,k) not in seen and s+':'+k not in old and flag in flags
        seen.add((g,k));groups[k].append((g,'2023',v,flags[flag],doc['sourceFile']+' line '+str(line)+' '+flag+' '+k))
    before=m['numeric']
    for k,rr in sorted(groups.items()):metric(s,e,k,'USD',1000,'government_unit_finance','Census government tax item '+k,rr)
    counts[s]=m['numeric']-before;assert counts[s]==receipt['finance']['numeric']
    assert m['numeric']-d['numeric']==sum(counts.values())==261860
    b=raw(m);assert len(b)<4000000;h=sha(b);put(OUT/'manifests'/(h+'.json'),b)
    desc={'schema':'wealthatlas-signed-compact-index-v1','dataset':'us-expanded','sequence':5,'minAppVersion':86,'manifestSHA256':h,'manifestBytes':len(b),'path':'manifests/'+h+'.json','rows':m['rows'],'numeric':m['numeric']}
    put(OUT/'candidate-descriptor-5.json',raw(desc));put(OUT/'candidate-receipt-5.json',raw({'descriptor':desc,'baseSequence':4,'newNumericIncludingMOE':sum(counts.values()),'newObserved':134035,'newMOE':127825,'sourceCounts':counts,'activation':'pending app compatibility and original-key signing'}))
    print(json.dumps(desc),flush=True)
if __name__=='__main__':main()
