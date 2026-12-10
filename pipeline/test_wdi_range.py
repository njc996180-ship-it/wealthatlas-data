import datetime as dt, json
from wdi_range import collect_one
from wdi_collect import digest
today=dt.date(2026,12,11)
code='NV.IND.TOTL.CD'
codes={'USA':'economy','JPN':'economy','WLD':'aggregate'}
def fixture(value=-1,dup=False,release='2026-11-11'):
    rows=[{'countryiso3code':c,'date':'2025','indicator':{'id':code},'value':v} for c,v in [('USA',value),('JPN',2),('WLD',3)]]
    if dup: rows[1]['countryiso3code']='USA'
    return json.dumps([{'page':1,'pages':1,'total':3,'sourceid':'2','lastupdated':release},rows]).encode()
s,a=collect_one(code,codes,lambda _:fixture(),today)
assert s['annual']['2025']['economy']['USA']==-1 and s['observationCount']==2 and s['economyCount']==2
assert all(digest(v)==k for k,v in a.items())
for raw in [fixture(dup=True),fixture(value=7),fixture(release='2026-10-01')]:
    try: collect_one(code,codes,lambda _:raw,today,s)
    except ValueError: pass
    else: raise AssertionError('bad candidate accepted')
print('PASS range collector targeted tests')
