"""Prepare immutable unsigned population shards; only a separate authorized signer
can activate a production manifest. Reuses public source partitions pinned to exact commit.
"""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
NYC={'36005','36047','36061','36081','36085'}
PIN='cec0be43cc0808c9cb4d6e5c237986ea58d6687f'
MAX=1_000_000
def need(c,m):
    if not c:raise ValueError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
def raw(o):return json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def fetch(path,commit):
    need(re.fullmatch('[a-f0-9]{40}',commit) and re.fullmatch('[A-Za-z0-9_./-]+',path) and '..' not in path,'invalid pinned path')
    b=subprocess.check_output(['git','show',commit+':pilot/us-county-partitions/'+path],cwd=ROOT)
    need(0<len(b)<=MAX,'source part limit');return b
def validate(d,countries):
    ns={n['id']:n for n in d['nodes']}
    need(d['schemaVersion']==2 and len(ns)==len(d['nodes']),'schema or duplicate node')
    for n in ns.values():
        p=n['parent'];seen={n['id']}
        while p in ns:
            need(p not in seen,'cycle');seen.add(p);p=ns[p]['parent']
        need(p in countries,'invalid country')
    keys=set()
    for f in d['facts']:
        k=(f['geoId'],f['metric'],f['period'])
        need(k not in keys and f['geoId'] in ns and f['source'] in d['sources'] and f['metric']=='population' and type(f['value']) is int and f['value']>=0 and f['period']==f['periodStart']==f['periodEnd'] and f['unit']=='人' and f['currency'] is None and f['scale']==1,'invalid population fact');keys.add(k)
    return d
def convert(manifest,entry,body,legacy,countries):
    state=entry['stateFips'];source=manifest['source'];vintage=source['vintage']
    need(state in STATES and type(vintage) is int and 2024<=vintage<=2029,'invalid state or vintage')
    need(entry['path']==f"releases/{manifest['candidateSHA256']}/{state}.json",'invalid partition path')
    need(0<len(body)<=MAX and len(body)==entry['bytes'] and sha(body)==entry['sha256'],'partition integrity mismatch')
    d=json.loads(body);parent=d['state'];children=d['counties']
    need(d['schema']=='wealthatlas-us-population-state-candidate-v1' and d['productionFeed'] is False and d['source']==source and d['stateFips']==state,'partition identity mismatch')
    need(parent['fips']==parent['stateFips']==state and parent['name']==parent['stateName'],'invalid parent')
    periods=[f'{y}-07-01' for y in range(2020,vintage+1)]
    need(d['periods']==periods and sorted(parent['population'])==periods,'unexpected periods')
    need(len(children)==d['countyCount']==entry['countyCount'] and len(children)>0,'county count mismatch')
    need(source['dataset']==f'CO-EST{vintage}-ALLDATA' and re.fullmatch('[a-f0-9]{64}',source['rawSHA256']) is not None,'invalid source identity')
    url=f'https://www2.census.gov/programs-surveys/popest/datasets/2020-{vintage}/counties/totals/co-est{vintage}-alldata.csv'
    need(source['sourceUrl']==url,'unexpected source URL')
    sid=f'US-Census-PEP-{vintage}-{source["rawSHA256"][:16]}'
    nodes=[legacy['US-'+state]]
    if state=='36':nodes.append(legacy['US-NYC']);need(NYC<=set(children),'missing NYC boroughs')
    facts=[]
    def values(row,geo):
        need(sorted(row['population'])==periods,'missing period')
        for period in periods:
            v=row['population'][period]
            need(type(v) is int and v>=0,'invalid population')
            facts.append({'geoId':geo,'metric':'population','period':period,'periodStart':period,'periodEnd':period,'value':v,'unit':'人','currency':None,'scale':1,'scope':f'美国人口普查局7月1日常住人口估计（Vintage {vintage}）','classification':f'US-Census-PEP-{vintage}','source':sid,'status':'official_survey_estimate','revision':0,'sourceTable':source['dataset'],'sourceCode':row['fips'],'sourceSHA256':source['rawSHA256']})
    values(parent,'US-'+state)
    for code,row in sorted(children.items()):
        need(re.fullmatch(state+r'\d{3}',code) is not None and row['fips']==code and row['stateFips']==state and row['stateName']==parent['name'] and isinstance(row['name'],str) and bool(row['name']),'invalid county identity')
        gid='US-'+code
        if gid in legacy:
            node=legacy[gid]
            need(code in NYC and node['parent']=='US-NYC' and node['statisticalParent']=='US-'+state,'legacy county mapping requires review')
        else:
            node={'id':gid,'name':row['name'],'nameNative':row['name'],'aliases':[row['name']],'parent':'US-'+state,'level':'县或县等价统计区','code':code,'codeSystem':'US-ANSI-county','relationType':'statistical','source':sid,'statisticalParent':'US-'+state,'boundaryVintage':vintage}
        nodes.append(node);values(row,gid)
    for p in periods:
        need(parent['population'][p]==sum(row['population'][p] for row in children.values()),'population reconciliation mismatch')
    need(len(facts)==entry['observationCount']==d['observationCount'],'observation count mismatch')
    out={'schemaVersion':2,'releaseId':f'census-pep-{vintage}-{state}-{source["rawSHA256"][:12]}','nodes':nodes,'facts':facts,'sources':{sid:url}}
    validate(out,countries)
    return out

def immutable(path,b):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():need(path.read_bytes()==b,'immutable path collision '+str(path))
    else:
        tmp=path.with_suffix('.tmp');tmp.write_bytes(b);need(tmp.read_bytes()==b,'write readback');tmp.replace(path)
def run(commit,sequence):
    legacy={n['id']:n for n in json.loads((ROOT/'pipeline/us_population_navigation.json').read_bytes())['nodes']}
    need(len(legacy)==57 and all('US-'+s in legacy for s in STATES),'navigation identities')
    m=json.loads(fetch('latest-candidate.json',commit))
    need(m['schema']=='wealthatlas-us-population-partitions-candidate-v1' and m['productionFeed'] is False and len(m['partitions'])==51 and {e['stateFips'] for e in m['partitions']}==STATES,'partition manifest')
    rid='us-pop-'+commit[:16]+'-s'+str(sequence);entries=[];county=set()
    root=ROOT/'production/us-population/v1'
    for e in sorted(m['partitions'],key=lambda e:e['stateFips']):
        s=e['stateFips'];d=convert(m,e,fetch(e['path'],commit),legacy,{'USA'});b=raw(d)
        need(len(b)<=MAX,'normalized shard too large')
        path=f'releases/{rid}/{s}.json';immutable(root/path,b)
        for n in d['nodes']:
            if re.fullmatch(r'US-\d{5}',n['id']):need(n['id'] not in county,'duplicate county');county.add(n['id'])
        entries.append({'state':s,'path':path,'bytes':len(b),'sha256':sha(b),'observations':len(d['facts'])})
    need(len(county)==m['countyCount']==3144 and sum(e['observations'] for e in entries)==m['observationCount']==19170,'coverage mismatch')
    payload=raw({'schema':'wealthatlas-state-population-v1','sequence':sequence,'minAppVersion':61,'releaseId':rid,'sourceCommit':commit,'shards':entries})
    immutable(ROOT/'pilot/us-population-contract'/f'{rid}.json',payload)
    print('UNSIGNED PROPOSAL',rid,'SHA256',sha(payload),'shards',len(entries),'observations',sum(e['observations'] for e in entries),flush=True)
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--commit',default=PIN);a.add_argument('--sequence',type=int,default=1);x=a.parse_args();need(x.sequence>0,'invalid sequence');run(x.commit,x.sequence)
