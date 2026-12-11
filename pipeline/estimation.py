"""Reusable guarded estimation methods; no unknown values are replaced by zero."""
import math,statistics
from decimal import Decimal
def finite(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def quantile(v,q):
    s=sorted(v);i=(len(s)-1)*q;a=int(i);return s[a]+(s[min(a+1,len(s)-1)]-s[a])*(i-a)
def errors(pairs):
    p=list(pairs)
    if not p:return {'n':0}
    e=[abs(a-b)/abs(a) for a,b in p if a]
    return {'n':len(p),'medianAPE':statistics.median(e) if e else None,'p90APE':quantile(e,.9) if e else None,'WAPE':sum(abs(a-b) for a,b in p)/sum(abs(a) for a,b in p)}
def allocation(total,known,weights,*,partition_verified,unallocated=0):
    """Preserve known, distribute only the independently justified residual. Inputs use same source geography and metric."""
    if not partition_verified or not finite(total) or total<0 or not finite(unallocated) or unallocated<0 or set(known)&set(weights) or any(not finite(x) or x<0 for x in known.values()) or any(not finite(x) or x<=0 for x in weights.values()):return None
    residual=total-sum(known.values())-unallocated
    if residual<0:return None
    if not weights:return {'known':known,'estimated':{},'unallocated':residual+unallocated}
    den=sum(weights.values());out={k:residual*v/den for k,v in weights.items()}
    return {'known':known,'estimated':out,'unallocated':unallocated}
def equity_value(target,peers,*,asof,method,validation):
    """Peers must have common business/risk group, date, currency and valuation basis; validated holdout required.
    Multiples of equity/revenue, equity/profit, equity/book, or EV/EBITDA are distinct.
    Direct post-money observations are disclosures, not inferred values."""
    if not asof or not validation or validation.get('n',0)<20 or validation.get('p90APE',1)>.5:return None
    if method not in ('equity_revenue','equity_profit','equity_book','ev_ebitda'):return None
    base={'equity_revenue':'revenue','equity_profit':'profit','equity_book':'bookEquity','ev_ebitda':'ebitda'}[method]
    numerator='enterpriseValue' if method=='ev_ebitda' else 'equityValue'
    if target.get('basisVerified') is not True or not finite(target.get(base)) or target[base]<=0:return None
    comparable=[p for p in peers if p.get('id')!=target.get('id') and p.get('basisVerified') is True and p.get('group')==target.get('group') and p.get('asof')==asof and p.get('currency')==target.get('currency') and finite(p.get(base)) and p[base]>0 and finite(p.get(numerator)) and p[numerator]>0]
    if len({p.get('id') for p in comparable})<5:return None
    vals=[p[numerator]/p[base]*target[base] for p in comparable]
    if method=='ev_ebitda':
        adj=[target.get(k) for k in ('debt','cash','preferred','minority')]
        if not all(finite(x) and x>=0 for x in adj):return None
        debt,cash,pref,minority=adj; vals=[x-debt+cash-pref-minority for x in vals]
    if min(vals)<=0:return None
    point=statistics.median(vals);err=validation['p90APE']
    return {'status':'estimated','value':point,'lower':max(0,min(quantile(vals,.1),point/(1+err))),'upper':max(quantile(vals,.9),point/(1-err)),'method':method,'modelVersion':'equity-peer-v1','period':asof,'peerIds':[p['id'] for p in comparable],'validation':validation}
def social_net_wealth(components,*,complete_scope,ownership_consolidated,method='nonfinancial_external'):
    """Use either consolidated nonfinancial assets plus outside net claims, or an exact published national accounting identity.
    Never add market equity to the same corporate underlying assets."""
    if not complete_scope or not ownership_consolidated:return None
    required=('households_nonfinancial','noncorporate_nonfinancial','corporate_nonfinancial','government_nonfinancial','net_external_claims') if method=='nonfinancial_external' else ()
    if not required or set(components)!=set(required) or any(not finite(v) for v in components.values()) or any(components[k]<0 for k in required[:-1]):return None
    return sum(components.values())
def self_test():
    assert allocation(100,{'known':50},{'missing':1},partition_verified=True,unallocated=10)['estimated']['missing']==40
    assert allocation(10,{'x':11},{'y':1},partition_verified=True) is None
    assert allocation(100,{}, {'x':1},partition_verified=False) is None
    assert equity_value({},[],asof='2025',method='equity_book',validation={'n':1}) is None
    assert social_net_wealth({},complete_scope=False,ownership_consolidated=False) is None
if __name__=='__main__':self_test()
