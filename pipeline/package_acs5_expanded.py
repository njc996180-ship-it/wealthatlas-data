"""Append four already collected ACS tables to existing signed compact edition. No re-collection."""
import base64,gzip,hashlib,json
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'production/us-expanded/v1'
def raw(x):return (json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p):return json.loads(p.read_bytes())
def put(p,b):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
def obj(x):
    b=raw(x);z=gzip.compress(b,mtime=0);h=sha(z);assert 0<len(z)<=350000 and len(b)<=1500000
    put(OUT/'objects'/f'{h}.json.gz',z)
    return {'sha256':h,'path':f'objects/{h}.json.gz','bytes':len(z),'rawSHA256':sha(b),'rawBytes':len(b)}
old=json.loads(base64.b64decode(load(OUT/'index.json')['payload']))
assert old['sequence']==1 and old['numeric']==80119
b=(OUT/old['path']).read_bytes();assert sha(b)==old['manifestSHA256'];m=json.loads(b)
counts={}
for g in ('B01001','B14001','B24080','C24010'):
    p=ROOT/'pilot'/'acs5-2024'/(g+'.json');d=load(p);s='ACS5'+g;e=s+':2020-2024';period='2020-2024'
    assert d['geographyCounts']=={'010':1,'040':51,'050':3144}
    url=d['evidence'][0]['url'];m['releases'].append([e,s,d['evidence'][0]['sha256'],sha(p.read_bytes()),url,period,'ACS 2020-2024 five-year official survey estimates. Geography source code; overlapping categories not additive. 90% MOE separate metrics.'])
    m['policies'][s]='https://www.census.gov/about/policies/quality.html'
    directory=[]
    for k,v in d['rows']:
        geo=k.split('US')[1];level={'010':'country','040':'state','050':'county'}[k[:3]]
        directory.append([s+':'+k,s,k,level,None if level=='country' else s+':0100000US' if level=='state' else s+':0400000US'+geo[:2],geo or 'United States',None,'unpartitioned'])
    m['directories'][s]=[obj({'schema':'wealthatlas-compact-directory-v1','source':s,'rows':directory[i:i+1500]}) for i in range(0,len(directory),1500)]
    n=missing=moe=0
    for i,f in enumerate(d['fields']):
        for j,suffix in enumerate(('estimate','moe')):
            mid=s+':'+f['id']+':'+suffix
            m['metrics'].append([mid,s,'count',1,'population_survey',0,f['label']+' · '+('90% margin of error' if j else 'estimate')])
            rr=[]
            for k,vals in d['rows']:
                val=vals[i][j];v=None if val is None else str(val)
                rr.append([e,s+':'+k,mid,period,'population_survey',v,v,'official_survey_estimate' if v is not None else 'missing',f['id']+' '+suffix,period])
            rr.sort(key=lambda x:x[1]);parts=[]
            for start in range(0,len(rr),1600):
                a=rr[start:start+1600];ref=obj({'schema':'wealthatlas-compact-observations-v1','release':e,'metric':mid,'rows':a})
                ref.update(rows=len(a),numeric=sum(x[6] is not None for x in a),firstPeriod=period,lastPeriod=period);parts.append(ref)
            numeric=sum(x['numeric'] for x in parts)
            m['entries'].append({'release':e,'metric':mid,'source':s,'parts':parts,'rows':len(rr),'numeric':numeric});m['rows']+=len(rr);m['numeric']+=numeric
            if j:moe+=numeric
            else:n+=numeric;missing+=len(rr)-numeric
    assert n==d['numericValues'] and moe==d['marginOfErrorValues'] and missing==d['missing']
    counts[g]={'numeric':n,'moe':moe,'missing':missing,'geographies':d['geographyCounts']}
b=raw(m);assert len(b)<4000000
h=sha(b);put(OUT/'manifests'/f'{h}.json',b)
desc={'schema':'wealthatlas-signed-compact-index-v1','dataset':'us-expanded','sequence':2,'minAppVersion':84,'manifestSHA256':h,'manifestBytes':len(b),'path':f'manifests/{h}.json','rows':m['rows'],'numeric':m['numeric']}
put(OUT/'candidate-descriptor-2.json',raw(desc));put(ROOT/'pilot'/'acs5-2024'/'packaged-receipt.json',raw({'baseline':old['numeric'],'tables':counts,'descriptor':desc,'activation':'pending signature'}))
print(json.dumps(desc),flush=True)
