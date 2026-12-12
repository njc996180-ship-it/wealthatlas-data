"""Activate the v86 compatibility index only; preserve v85 index and objects."""
import base64,json,hashlib,subprocess,tempfile
from pathlib import Path
from stage_us_expanded_v2 import check
from us_derived import PUBLIC
ROOT=Path(__file__).resolve().parents[1]/'production/us-expanded/v2'
def sha(b):return hashlib.sha256(b).hexdigest()
def readindex(path):
    env=json.loads(path.read_bytes());payload=base64.b64decode(env['payload'],validate=True);sig=base64.b64decode(env['signature'],validate=True)
    with tempfile.TemporaryDirectory() as t:
        t=Path(t);(t/'key.der').write_bytes(base64.b64decode(PUBLIC));(t/'payload').write_bytes(payload);(t/'sig').write_bytes(sig)
        subprocess.run(['openssl','pkey','-pubin','-inform','DER','-in',str(t/'key.der'),'-out',str(t/'key.pem')],check=True)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(t/'key.pem'),'-signature',str(t/'sig'),str(t/'payload')],check=True)
    d=json.loads(payload);assert d['schema']=='wealthatlas-signed-compact-index-v1' and d['dataset']=='us-expanded' and d['path']=='manifests/'+d['manifestSHA256']+'.json'
    b=(ROOT/d['path']).read_bytes();assert len(b)==d['manifestBytes'] and sha(b)==d['manifestSHA256']
    m=json.loads(b);assert m['schema']=='wealthatlas-compact-fact-shards-v1' and m['rows']==d['rows'] and m['numeric']==d['numeric']
    return d,m
def main():
    old,base=readindex(ROOT/'index.json')
    candidate=ROOT/'signed-candidate-5.json';new,m=readindex(candidate)
    assert old['sequence']==4 and new['sequence']==5 and new['minAppVersion']==86
    assert new==json.loads((ROOT/'candidate-descriptor-5.json').read_bytes())
    assert all(m[k].get(s)==x for k in ('directories','policies') for s,x in base[k].items())
    key=lambda x:(x['release'],x['metric'])
    oldkeys={key(x):x for x in base['entries']};entries={key(x):x for x in m['entries']}
    assert len(entries)==len(m['entries']) and all(entries.get(k)==x for k,x in oldkeys.items())
    for kind in ('metrics','releases'):
        prior={x[0]:x for x in base[kind]};current={x[0]:x for x in m[kind]}
        assert len(current)==len(m[kind]) and all(current.get(k)==x for k,x in prior.items())
    delta=[x for x in m['entries'] if key(x) not in oldkeys];sources={e['source'] for e in delta}
    assert sources=={'ACS5B25075','ACS5B25077','ACS5B25081','ACS5B25082','CensusGovFin2023'} and len(delta)==100
    dd={**m,'directories':{s:m['directories'][s] for s in sources},'entries':delta,'rows':m['rows']-base['rows'],'numeric':m['numeric']-base['numeric']}
    assert dd['numeric']==261860
    refs,counts=check(ROOT,dd)
    assert counts=={'ACS5B25075':172584,'ACS5B25077':6382,'ACS5B25081':57528,'ACS5B25082':19156,'CensusGovFin2023':6210}
    target=ROOT/'index-v86.json'
    if target.exists():
        prior,_=readindex(target);assert prior['sequence']<=new['sequence']
        if prior['sequence']==new['sequence']:assert target.read_bytes()==candidate.read_bytes()
    target.write_bytes(candidate.read_bytes());assert readindex(target)[0]==new
    print(json.dumps({'sequence':5,'verified':True,'oldSequenceRetained':4,'newNumeric':dd['numeric'],'newRows':dd['rows'],'deltaObjectsVerified':len(refs),'sourceCounts':dict(counts),'manifestSHA256':new['manifestSHA256'],'index':'index-v86.json'}))
if __name__=='__main__':main()
