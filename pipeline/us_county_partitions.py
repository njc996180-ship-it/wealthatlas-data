"""Prepare bounded, immutable US Census population partitions for a future signed app feed.
This is unsigned staging, not an active app release; never infer BEA boundary equivalence.
"""
import json, re
from pathlib import Path
from us_county_pop import ROOT, STATES, parse
from wdi_collect import digest, json_bytes, need

OUT=ROOT.parent/'us-county-partitions'
MAX=1_000_000

def write(path, body):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        need(path.read_bytes()==body,'immutable partition collision')
    else:
        tmp=path.with_suffix('.tmp')
        tmp.write_bytes(body)
        need(tmp.read_bytes()==body,'partition write readback')
        tmp.replace(path)

def partition(candidate, original):
    source=candidate['source']
    need(candidate['schema']=='wealthatlas-us-census-pop-candidate-v1' and candidate['productionFeed'] is False,'wrong candidate type')
    need(len(original)==source['rawBytes'] and digest(original)==source['rawSHA256'],'raw source hash mismatch')
    need(parse(original,source['vintage'],source['sourceUrl'])==candidate,'candidate differs from official raw reparse')
    need(set(candidate['states'])==STATES,'state catalogue mismatch')
    periods=sorted(next(iter(candidate['states'].values()))['population'])
    result={}
    seen=set()
    for state in sorted(STATES):
        parent=candidate['states'][state]
        children={k:v for k,v in sorted(candidate['counties'].items()) if v['stateFips']==state}
        need(bool(children),'empty county partition')
        need(not seen.intersection(children),'duplicate county')
        seen.update(children)
        for code,r in children.items():
            need(re.fullmatch(state+r'\d{3}',code) and r['fips']==code and sorted(r['population'])==periods,'invalid child identity or periods')
        need(sorted(parent['population'])==periods,'invalid state periods')
        for p in periods:
            need(parent['population'][p]==sum(r['population'][p] for r in children.values()),'county partition sum mismatch')
        result[state]={'schema':'wealthatlas-us-population-state-candidate-v1','productionFeed':False,'stateFips':state,'source':source,'metric':candidate['metric'],'periods':periods,'state':parent,'counties':children,'countyCount':len(children),'observationCount':(len(children)+1)*len(periods),'geographyNote':candidate['geography']['note']}
    need(seen==set(candidate['counties']),'county coverage mismatch')
    need(sum(r['observationCount'] for r in result.values())==candidate['observationCount'],'observation count mismatch')
    return result

def verify(manifest, out):
    need(manifest['productionFeed'] is False and manifest['schema']=='wealthatlas-us-population-partitions-candidate-v1','invalid staging manifest')
    need(len(manifest['partitions'])==len(STATES),'missing partitions')
    seen=set();states=set();observations=0
    for entry in manifest['partitions']:
        state=entry['stateFips']
        need(state in STATES and state not in states,'state duplication')
        states.add(state)
        expected=f"releases/{manifest['candidateSHA256']}/{state}.json"
        need(entry['path']==expected,'invalid partition path')
        body=(out/expected).read_bytes()
        need(0<len(body)<=MAX and len(body)==entry['bytes'] and digest(body)==entry['sha256'],'partition integrity mismatch')
        row=json.loads(body)
        need(row['stateFips']==state and row['source']==manifest['source'] and row['productionFeed'] is False,'partition identity mismatch')
        need(row['countyCount']==entry['countyCount']==len(row['counties']),'county count mismatch')
        need(row['observationCount']==entry['observationCount']==(len(row['counties'])+1)*len(row['periods']),'observation count mismatch')
        need(not seen.intersection(row['counties']),'duplicate counties across partitions')
        seen.update(row['counties']);observations+=row['observationCount']
    need(states==STATES and len(seen)==manifest['countyCount'] and observations==manifest['observationCount'],'aggregate mismatch')

def prepare():
    source_bytes=(ROOT/'latest-candidate.json').read_bytes()
    candidate=json.loads(source_bytes)
    sha=candidate['source']['rawSHA256']
    need(re.fullmatch('[a-f0-9]{64}',sha) is not None,'invalid source hash')
    original=(ROOT/'raw'/(sha+'.csv')).read_bytes()
    groups=partition(candidate,original)
    candidate_hash=digest(source_bytes)
    entries=[]
    for state,row in groups.items():
        body=json_bytes(row)
        need(0<len(body)<=MAX,'partition exceeds size limit')
        path=f'releases/{candidate_hash}/{state}.json'
        write(OUT/path,body)
        entries.append({'stateFips':state,'path':path,'bytes':len(body),'sha256':digest(body),'countyCount':row['countyCount'],'observationCount':row['observationCount']})
    manifest={'schema':'wealthatlas-us-population-partitions-candidate-v1','productionFeed':False,'candidateSHA256':candidate_hash,'source':candidate['source'],'countyCount':len(candidate['counties']),'observationCount':candidate['observationCount'],'partitions':entries}
    verify(manifest,OUT)
    # Negative test against actual candidate; no fake data is written.
    import copy
    tampered=copy.deepcopy(manifest);tampered['partitions'][0]['sha256']='0'*64
    try:verify(tampered,OUT)
    except (ValueError,RuntimeError,AssertionError):pass
    else:raise RuntimeError('tampered partition manifest accepted')
    # Manifest is deliberately unsigned and must not be consumed as production.
    target=OUT/'latest-candidate.json';body=json_bytes(manifest)
    if target.exists():
        prior=json.loads(target.read_bytes())
        verify(prior,OUT)
        need(prior['source']['vintage']<=manifest['source']['vintage'],'partition vintage regression')
        if target.read_bytes()==body:
            print('Partition candidate unchanged',flush=True)
            return
    tmp=target.with_suffix('.tmp');tmp.write_bytes(body)
    need(tmp.read_bytes()==body,'manifest write mismatch')
    tmp.replace(target)
    verify(json.loads(target.read_bytes()),OUT)
    print('PARTITIONS VALIDATED',len(entries),'states',manifest['countyCount'],'counties',manifest['observationCount'],'observations; max shard bytes',max(e['bytes'] for e in entries),'manifest sha256',digest(body),flush=True)

if __name__=='__main__':prepare()
