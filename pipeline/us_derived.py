"""Re-use signed BEA industry source + frozen official BEA GDP/income; no new BEA download."""
import base64,gzip,hashlib,json,subprocess,tempfile,statistics,sys
from pathlib import Path
from collections import defaultdict
from estimation import allocation,errors,quantile,self_test
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'pilot'/'us-derived'
PUBLIC='MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArK8bRyFzGAetkNidQLUPxhFurlTnAz/Cu7qQZ+iRtCHAvgBGU5YAqsC1YcuAOR048bFaS/ZfCAaz486yP0WueH5wGaZ0lSBO1yKIknUeOnwE5LFBW3+rt+ER1mrBD30Uu+WzpN9pUFMhC4nJpRtQAIU2HkCOUdxsFBDUa6sC25eT0D6sYY2LhH9uY40tPXtQ1lIcA1+cOJJxFhWixLuYGIR6K2iZMg2ucyk1/uSF6YRZ5DtvqFQTz7G0j/dyjVTkmdXzpAde/gHfDlLWwYHZRJxPdhT3MlwzjLCG0yILn+8srXUkm77S4vGRUt0k7n70FEn4R6KNkwKyhcW2OIGQkQIDAQAB'
def digest(b):return hashlib.sha256(b).hexdigest()
def load(p):return json.loads(p.read_bytes())
def save(p,j):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(j,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
def industry():
    root=ROOT/'production/us-industry/v1';env=load(root/'manifest.json')
    payload=base64.b64decode(env['payload'],validate=True);signature=base64.b64decode(env['signature'],validate=True)
    with tempfile.TemporaryDirectory() as t:
        p=Path(t);(p/'key.der').write_bytes(base64.b64decode(PUBLIC));(p/'payload').write_bytes(payload);(p/'signature').write_bytes(signature)
        subprocess.run(['openssl','pkey','-pubin','-inform','DER','-in',str(p/'key.der'),'-out',str(p/'pub.pem')],check=True)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(p/'pub.pem'),'-signature',str(p/'signature'),str(p/'payload')],check=True)
    m=json.loads(payload);assert m['dataset']=='us-industry'
    chunks=[]
    for part in m['parts']:
        b=base64.b64decode((root/part['path']).read_bytes().strip(),validate=True)
        assert len(b)==part['bytes'] and digest(b)==part['sha256'];chunks.append(b)
    z=b''.join(chunks);assert len(z)==m['gzipBytes'] and digest(z)==m['gzipSHA256']
    raw=gzip.decompress(z);assert len(raw)==m['dataBytes'] and digest(raw)==m['dataSHA256']
    return json.loads(raw),m
# mutually exclusive broad NAICS sectors, not aggregate subtotals
SECTORS={'3':'农林牧渔','6':'采矿与油气','10':'公用事业','11':'建筑','12':'制造业','34':'批发','35':'零售','36':'运输与仓储','45':'信息产业','51':'金融与保险','56':'房地产及租赁','60':'专业科技服务','64':'企业管理','65':'行政支持及废物管理','69':'教育服务','70':'医疗与社会援助','76':'艺术娱乐休闲','79':'住宿餐饮','82':'其他服务','83':'政府及政府企业'}
STATES=set('01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56'.split())
def advantages(d,m):
    codes={a[0]:i for i,a in enumerate(d['metrics'])};year=d['periods'][-1];idx=len(d['periods'])-1
    def val(geo,line):
        x,flag=d['rows'][geo][codes[line]]
        v=x[idx]
        return int(v) if flag[idx]=='0' and v is not None else None
    national=val('00000','1');assert national>0
    result=defaultdict(dict);counts=defaultdict(int)
    for geo,meta in d['geography'].items():
        if geo!='00000' and geo[:2] not in STATES:continue
        total=val(geo,'1')
        if total is None or total<=0:continue
        items=[]
        for line,label in SECTORS.items():
            v=val(geo,line);nat=val('00000',line)
            if v is None or v<0 or not nat or nat<=0:continue
            share=v/total;LQ=share/(nat/national)
            items.append({'metricId':'CAGDP2:'+line,'industryCode':d['metrics'][codes[line]][2],'name':label,'value':v*1000,'unit':'USD','localShare':share,'nationalShareOfIndustry':v/nat,'locationQuotient':LQ,'status':'official','derivedRatios':True})
        if not items:continue
        level='national' if geo=='00000' else 'state' if geo.endswith('000') else 'county_or_BEA_area'
        counts[level]+=1;counts['numericSectorFactsReused']+=len(items)
        strong=sorted((x for x in items if x['locationQuotient']>=1 and x['localShare']>=.01),key=lambda x:(-x['locationQuotient'],-x['value'],x['metricId']))[:5]
        if len(strong)>=3:counts['atLeast3Specialized']+=1
        group='US' if geo=='00000' else geo[:2]
        result[group][geo]={'geoId':meta[1],'sourceGeoId':geo,'sourceName':meta[0],'totalGDP':total*1000,'status':'official','sectorCoverage':len(items),'sectorDenominator':len(SECTORS),'sizeTop5':sorted(items,key=lambda x:(-x['value'],x['metricId']))[:5],'specializationTop5':strong}
    source={'provider':'BEA CAGDP2','period':year,'sourceURL':m['sourceURL'],'sourceSHA256':m['sourceSHA256'],'signedDataSHA256':m['dataSHA256'],'classification':d['classification'],'method':'local industry GDP / local total GDP divided by national same industry GDP / national total GDP. National share = local industry GDP / national industry GDP. Excludes withheld and negative values; no redistribution or estimates. LQ >= 1 and local share >= 1% is a descriptive specialization rule, not competitive performance. Source scope preserved; no crosswalk invented.'}
    for old in (OUT/'advantages').glob('*.json'):
        if old.stem not in result:old.unlink()
    for group,rows in result.items():save(OUT/'advantages'/f'{group}.json',{'schema':'wealthatlas-regional-advantage-v1','productionReady':False,'source':source,'regions':rows})
    return {'coverage':dict(counts),'denominator':{'sourceGeographies':sum(k=='00000' or k[:2] in STATES for k in d['geography']),'stateOrDC':51,'sectorsPerRegion':20},'period':year,'source':source}
def backtest():
    gd=load(ROOT/'pilot/regional-economy/CAGDP1/latest-candidate.json');inc=load(ROOT/'pilot/regional-economy/CAINC1/latest-candidate.json')
    g=gd['series']['gdp_current_usd']['regions'];i=inc['series']['personal_income_current_usd']['regions']
    states=sorted(k for k in g if k.endswith('000') and k!='00000')
    candidates=(0,.5,1,1.5)
    def run(year,alpha):
        y=str(year);p=str(year-1);pairs=[];eligible=0;cases=0;rejections=defaultdict(int);rows=[]
        for s in states:
            if s[:2] in {'02','09','15','51'}:rejections['boundary_exception']+=1;continue
            keys=sorted(k for k in g if k.startswith(s[:2]) and g[k]['level']=='county_or_area')
            if len(keys)<5:rejections['too_few_children']+=1;continue
            if not all(k in i and g[k]['name']==i[k]['name'] and all(t in g[k]['values'] and t in i[k]['values'] and g[k]['values'][t]>0 and i[k]['values'][t]>0 for t in [p,y]) for k in keys):rejections['missing_or_mismatch']+=1;continue
            actual={k:g[k]['values'][y] for k in keys};total=g[s]['values'][y]
            # Source BEA area partition only; no inference of administrative equivalence. Exact rounding tolerance of $1000 per published child/parent.
            if abs(sum(actual.values())-total)>500*(len(keys)+1):rejections['not_closed']+=1;continue
            eligible+=1;cases+=len(keys)
            for fold in range(5):
                hidden=[k for k in keys if int(k[-3:])%5==fold]
                if not hidden:continue
                known={k:v for k,v in actual.items() if k not in hidden}
                weights={k:g[k]['values'][p]*(i[k]['values'][y]/i[k]['values'][p])**alpha for k in hidden}
                z=allocation(total,known,weights,partition_verified=True)
                if z is None:rejections['negative_residual']+=1;continue
                for k,v in z['estimated'].items():
                    pairs.append((actual[k],v))
                    rows.append([k,y,actual[k],round(v),alpha])
        return {'stats':errors(pairs),'states':eligible,'eligibleCountyCount':cases,'rejections':dict(rejections)},rows
    calibration={}
    for a in candidates:
        r,rows=run(2023,a);calibration[str(a)]=r
    eligible=[a for a in candidates if calibration[str(a)]['stats']['n']>0]
    if not eligible:return {'status':'blocked','reason':'no comparable closed source partitions','calibration':calibration}
    best=min(eligible,key=lambda a:calibration[str(a)]['stats']['WAPE']);validation={};allrows=[]
    for y in (2024,2025):
        selected,rows=run(y,best);baseline,_=run(y,0)
        validation[str(y)]={'selected':selected,'priorGDPBaseline':baseline};allrows+=rows
    save(OUT/'gdp-holdout-predictions.json',{'schema':'wealthatlas-holdout-validation-v1','status':'validation_only','columns':['BEA_geo','period','officialUSD','predictedUSD','alpha'],'rows':allrows})
    return {'modelVersion':'gdp-residual-prior-income-v1','status':'backtested_only','calibration2023':calibration,'selectedAlpha':best,'validation':validation,'sourceHashes':[gd['source']['rawSHA256'],inc['source']['rawSHA256']],'method':'Prior GDP times current/previous personal income growth raised to alpha, state residual constraint, deterministic five folds. Uses actual parent and non-held-out counties. Held-out facts never replace official values. No actual estimates for unknown administrative boundaries or suppressed industry cells. A backtest is not evidence for unseen geographic levels.'}
def main():
    self_test();d,m=industry();a=advantages(d,m);b=backtest()
    receipt={'schema':'wealthatlas-us-derived-receipt-v1','industry':a,'gdpModel':b,'productionReady':False}
    save(OUT/'receipt.json',receipt);print(json.dumps(receipt,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
