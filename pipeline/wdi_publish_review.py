"""Automatic prepublication gate for existing signed WDI v1. Never signs."""
import base64, datetime as dt, json, re, subprocess, tempfile
from pathlib import Path
from wdi_collect import candidate, metadata, digest, json_bytes, need, INDICATORS

ROOT=Path(__file__).resolve().parents[1]
PUB='MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArK8bRyFzGAetkNidQLUPxhFurlTnAz/Cu7qQZ+iRtCHAvgBGU5YAqsC1YcuAOR048bFaS/ZfCAaz486yP0WueH5wGaZ0lSBO1yKIknUeOnwE5LFBW3+rt+ER1mrBD30Uu+WzpN9pUFMhC4nJpRtQAIU2HkCOUdxsFBDUa6sC25eT0D6sYY2LhH9uY40tPXtQ1lIcA1+cOJJxFhWixLuYGIR6K2iZMg2ucyk1/uSF6YRZ5DtvqFQTz7G0j/dyjVTkmdXzpAde/gHfDlLWwYHZRJxPdhT3MlwzjLCG0yILn+8srXUkm77S4vGRUt0k7n70FEn4R6KNkwKyhcW2OIGQkQIDAQAB'
def git(*args):return subprocess.check_output(['git','-C',str(ROOT),*args])
def blob(commit,path):return git('show',commit+':'+path)
def load():
    now=dt.datetime.now(dt.timezone.utc).date()
    commit=git('rev-parse','HEAD').decode().strip()
    need(re.fullmatch('[0-9a-f]{40}',commit),'bad commit')
    env=json.loads(blob(commit,'production/wdi/v1/manifest.json'))
    payload=base64.b64decode(env['payload'],validate=True)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        (p/'pub.der').write_bytes(base64.b64decode(PUB))
        (p/'payload').write_bytes(payload)
        (p/'sig').write_bytes(base64.b64decode(env['signature'],validate=True))
        subprocess.run(['openssl','dgst','-sha256','-verify',str(p/'pub.der'),'-keyform','DER','-signature',str(p/'sig'),str(p/'payload')],check=True)
    old=json.loads(payload)
    need(old['schema']=='wealthatlas-wdi-signed-v1' and type(old['sequence']) is int and old['sequence']>=1 and old['minAppVersion']==59 and set(old['series'])==set(INDICATORS),'invalid active manifest')
    need(re.fullmatch('[0-9a-f]{40}',old['sourceCommit']),'bad old commit')
    c=json.loads(blob(commit,'pilot/wdi/latest-candidate.json'))
    need(c['schema']=='wealthatlas-wdi-cloud-candidate-v1' and c['productionFeed'] is False and set(c['indicators'])==set(INDICATORS),'bad staging candidate')
    baseline=json.loads(blob(commit,'pilot/wdi/baseline-coverage.json'))
    def raw_at(ref,sha):
        need(re.fullmatch('[a-f0-9]{64}',sha),'invalid SHA')
        b=blob(ref,'pilot/wdi/raw/'+sha+'.json')
        need(len(b)<=2_000_000 and digest(b)==sha,'raw hash mismatch')
        return b
    geo=metadata(raw_at(commit,c['geographyRawSHA256']))
    series={};changes={}
    for code in INDICATORS:
        prior=old['series'][code];cr=c['indicators'][code]
        previous_raw=raw_at(old['sourceCommit'],prior['sha256'])
        need(len(previous_raw)==prior['size'],'old raw size mismatch')
        p=candidate(previous_raw,code,prior['period'],geo,baseline[code],None,now)
        need(p['release']==prior['release'],'old release mismatch')
        raw=raw_at(commit,cr['rawSHA256'])
        n=candidate(raw,code,cr['period'],geo,baseline[code],p,now)
        need(all(n[k]==cr[k] for k in ('period','release','values','aggregates','unclassified','economyCount','rawSHA256','unit')),'staging parse mismatch')
        series[code]={'period':n['period'],'release':n['release'],'sha256':digest(raw),'size':len(raw)}
        changes[code]={'oldPeriod':p['period'],'newPeriod':n['period'],'oldRelease':p['release'],'newRelease':n['release'],'addedEconomies':len(set(n['values'])-set(p['values'])),'revisedEconomies':sum(n['values'][k]!=v for k,v in p['values'].items()),'aggregateChanges':sum(n['aggregates'][k]!=v for k,v in p['aggregates'].items())+len(set(n['aggregates'])-set(p['aggregates'])),'observedEconomies':n['economyCount']}
    changed=any(x['oldPeriod']!=x['newPeriod'] or x['oldRelease']!=x['newRelease'] or x['addedEconomies'] or x['revisedEconomies'] or x['aggregateChanges'] for x in changes.values())
    result={'schema':'wealthatlas-wdi-publish-review-v1','productionFeed':False,'activeSequence':old['sequence'],'activeManifestSHA256':digest(payload),'status':'ready-for-signing' if changed else 'unchanged','changes':changes}
    if changed:
        proposal={'schema':old['schema'],'sequence':old['sequence']+1,'minAppVersion':old['minAppVersion'],'publishedAt':now.isoformat(),'sourceCommit':commit,'series':series}
        result['unsignedProposal']=proposal
        result['sourceCommit']=commit
    else:result['note']='No economic values, coverage or source release changed; do not increment sequence.'
    return result
if __name__=='__main__':
    r=load();p=ROOT/'pilot/wdi/publish-review.json';b=json_bytes(r);tmp=p.with_suffix('.tmp');tmp.write_bytes(b);tmp.replace(p);print(r['status'],json.dumps(r['changes']),flush=True)
