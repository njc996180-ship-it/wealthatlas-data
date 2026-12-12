"""Independent signed expanded dataset integrity audit; never uses private keys."""
import base64,hashlib,json,gzip,subprocess,tempfile,sys
from pathlib import Path
from us_derived import PUBLIC
ROOT=Path(__file__).resolve().parents[1]/('production/us-expanded/'+(sys.argv[1] if len(sys.argv)>1 else 'v1'))
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    env=json.loads((ROOT/'index.json').read_bytes());p=base64.b64decode(env['payload'],validate=True);sig=base64.b64decode(env['signature'],validate=True)
    with tempfile.TemporaryDirectory() as t:
        t=Path(t);(t/'key.der').write_bytes(base64.b64decode(PUBLIC));(t/'payload').write_bytes(p);(t/'signature').write_bytes(sig)
        subprocess.run(['openssl','pkey','-pubin','-inform','DER','-in',str(t/'key.der'),'-out',str(t/'key.pem')],check=True)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(t/'key.pem'),'-signature',str(t/'signature'),str(t/'payload')],check=True)
    d=json.loads(p);assert d['dataset']=='us-expanded' and d['minAppVersion']>=83
    assert d['path']=='manifests/'+d['manifestSHA256']+'.json'
    b=(ROOT/d['path']).read_bytes();assert len(b)==d['manifestBytes'] and sha(b)==d['manifestSHA256']
    m=json.loads(b);assert m['schema']=='wealthatlas-compact-fact-shards-v1'
    refs=set()
    def read(r):
        assert r['path']=='objects/'+r['sha256']+'.json.gz'
        b=(ROOT/r['path']).read_bytes();assert len(b)==r['bytes']<=350000 and sha(b)==r['sha256']
        a=gzip.decompress(b);assert len(a)==r['rawBytes']<=1500000 and sha(a)==r['rawSHA256']
        refs.add(r['sha256']);return json.loads(a)
    dirs={}
    for s,parts in m['directories'].items():
        keys=set()
        for ref in parts:
            x=read(ref);assert x['schema']=='wealthatlas-compact-directory-v1' and x['source']==s
            for row in x['rows']:
                assert len(row)==8 and row[1]==s and row[0] not in keys;keys.add(row[0])
        dirs[s]=keys
    seen=set();rows=numeric=0
    for e in m['entries']:
        er=en=0
        for ref in e['parts']:
            x=read(ref);assert x['schema']=='wealthatlas-compact-observations-v1' and x['release']==e['release'] and x['metric']==e['metric']
            n=0
            for row in x['rows']:
                assert len(row)==10 and row[0]==e['release'] and row[2]==e['metric'] and row[1] in dirs[e['source']]
                key=tuple(row[:5]);assert key not in seen;seen.add(key);n+=row[6] is not None
            assert len(x['rows'])==ref['rows'] and n==ref['numeric']
            er+=ref['rows'];en+=n
        assert er==e['rows'] and en==e['numeric'];rows+=er;numeric+=en
    assert rows==m['rows']==d['rows'] and numeric==m['numeric']==d['numeric']
    print(json.dumps({'verified':True,'sequence':d['sequence'],'rows':rows,'numeric':numeric,'objects':len(refs),'manifestSHA256':d['manifestSHA256']}))
if __name__=='__main__':main()
