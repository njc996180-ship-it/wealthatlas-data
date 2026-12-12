"""Append verified compact source candidates to signed seq2; do not activate before original-key signature."""
import json,base64,hashlib,gzip,shutil
from pathlib import Path
from decimal import Decimal
from collections import Counter
from coverage_progress import index
R=Path(__file__).resolve().parents[1];old=R/'production/us-expanded/v1';new=R/'production/us-expanded/v2'
candidate=R/'pilot/us-bulk-gaps/compact-candidate'
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def raw(x):return (json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def put(p,b):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
def check(root,m):
    dirs={};seen=set();refs={};counts=Counter()
    def obj(ref):
        assert ref['path']=='objects/'+ref['sha256']+'.json.gz'
        z=(root/ref['path']).read_bytes();assert len(z)==ref['bytes']<=350000 and sha(z)==ref['sha256']
        b=gzip.decompress(z);assert len(b)==ref['rawBytes']<=1500000 and sha(b)==ref['rawSHA256'];refs[ref['path']]=root/ref['path'];return json.loads(b)
    for s,parts in m['directories'].items():
        d={}
        for p in parts:
            a=obj(p);assert a['source']==s and a['schema']=='wealthatlas-compact-directory-v1'
            for row in a['rows']:
                assert len(row)==8 and row[1]==s and row[0] not in d
                d[row[0]]=row
        assert all(x[4] is None or x[4] in d for x in d.values()),s
        dirs[s]=d
    md={x[0]:x for x in m['metrics']}
    for e in m['entries']:
        n=rows=0
        for p in e['parts']:
            a=obj(p);assert a['release']==e['release'] and a['metric']==e['metric'] and len(a['rows'])==p['rows']
            k=0
            for row in a['rows']:
                assert len(row)==10 and row[0]==e['release'] and row[2]==e['metric'] and row[1] in dirs[e['source']]
                key=tuple(row[:5]);assert key not in seen;seen.add(key)
                if row[6] is not None:
                    assert Decimal(row[5])*Decimal(str(md[e['metric']][3]))==Decimal(row[6])
                    k+=1
            assert k==p['numeric'];n+=k;rows+=p['rows']
        assert n==e['numeric'] and rows==e['rows'];counts[e['source']]+=n
    assert sum(counts.values())==m['numeric'] and len(seen)==m['rows']
    return refs,counts
def main():
    desc=json.loads(base64.b64decode(read(old/'index.json')['payload']))
    b=(old/desc['path']).read_bytes();assert desc['sequence']==2 and sha(b)==desc['manifestSHA256']
    m=json.loads(b);c=read(candidate/'manifest.json');receipt=read(candidate.parent/'compact-receipt.json')
    assert sha((candidate/'manifest.json').read_bytes())==receipt['manifestSHA256'] and c['numeric']==234035
    # Existing signed objects were previously independently audited; keep all original refs unchanged.
    prevrefs={p['path']:old/p['path'] for parts in m['directories'].values() for p in parts}
    prevrefs.update({p['path']:old/p['path'] for e in m['entries'] for p in e['parts']})
    refs,counts=check(candidate,c)
    assert not set(m['directories'])&set(c['directories'])
    for key in ('directories','policies'):m[key].update(c[key])
    for key in ('entries','metrics','releases'):m[key]+=c[key]
    for key in ('rows','numeric'):m[key]+=c[key]
    for rel,p in {**prevrefs,**refs}.items():
        out=new/rel;out.parent.mkdir(parents=True,exist_ok=True)
        if not out.exists():shutil.copyfile(p,out)
    b=raw(m);assert len(b)<4000000;h=sha(b);put(new/'manifests'/(h+'.json'),b)
    descriptor={'schema':'wealthatlas-signed-compact-index-v1','dataset':'us-expanded','sequence':3,'minAppVersion':85,'manifestSHA256':h,'manifestBytes':len(b),'path':'manifests/'+h+'.json','rows':m['rows'],'numeric':m['numeric']}
    put(new/'candidate-descriptor.json',raw(descriptor))
    put(new/'candidate-receipt.json',raw({'descriptor':descriptor,'originalNumeric':desc['numeric'],'addedNumeric':sum(counts.values()),'sourceCounts':dict(counts),'objects':len({**prevrefs,**refs}),'activation':'pending original signature'}))
    print(json.dumps(descriptor),flush=True)
if __name__=='__main__':main()
