"""Synthetic response fixtures. Never publish these numbers."""
import datetime as dt
import json
import tempfile
from pathlib import Path
from wdi_collect import collect, digest, INDICATORS

BASE = json.loads((Path(__file__).resolve().parents[1] / 'pilot' / 'wdi' / 'baseline-coverage.json').read_text())
ALL = sorted(set().union(*map(set, BASE.values())))
TODAY = dt.date(2026, 12, 11)
def raw(x): return json.dumps(x).encode()
def payload(rows, **extras): return raw([{'page': 1, 'pages': 1, 'total': len(rows), **extras}, rows])
META = payload([{'id': c, 'region': {'id': 'EU' if c not in ('WLD','EUU') else 'NA', 'value': 'Region' if c not in ('WLD','EUU') else 'Aggregates'}} for c in ALL + ['WLD','EUU']])
def fetcher(break_population=False, corrupt=False):
    def fetch(url):
        if '/indicator/' not in url: return META
        code = next(c for c in INDICATORS if c in url)
        year = url.split('date=')[1][:4]
        rows = [{'countryiso3code': c, 'date': year, 'indicator': {'id': code}, 'value': 10 if c not in ('WLD','EUU') else 10000} for c in BASE[code] + ['WLD','EUU']]
        if code == 'NY.GDP.MKTP.CD' and year == '2025': rows[0]['value'] = None
        if break_population and code == 'SP.POP.TOTL': rows[0]['value'] = None
        if corrupt and code == 'NY.GDP.MKTP.CD': rows[1]['countryiso3code'] = rows[0]['countryiso3code']
        return payload(rows,sourceid='2',lastupdated='2026-11-11')
    return fetch
with tempfile.TemporaryDirectory() as d:
    p=Path(d); (p/'baseline-coverage.json').write_text(json.dumps(BASE))
    r=collect(p,fetcher(),TODAY)
    assert r['indicators']['NY.GDP.MKTP.CD']['period']=='2024'
    assert r['indicators']['SP.POP.TOTL']['period']=='2025'
    assert r['indicators']['NY.GDP.MKTP.CD']['rejectedYears']
    assert r['productionFeed'] is False
    old=(p/'latest-candidate.json').read_bytes(); before={f.name:digest(f.read_bytes()) for f in (p/'raw').glob('*.json')}
    assert all(name==sha+'.json' for name,sha in before.items())
    collect(p,fetcher(),TODAY); assert (p/'latest-candidate.json').read_bytes()==old
    for ff in (fetcher(True),fetcher(corrupt=True)):
        try: collect(p,ff,TODAY)
        except ValueError: pass
        else: raise AssertionError('invalid batch accepted')
        assert (p/'latest-candidate.json').read_bytes()==old
        assert {f.name:digest(f.read_bytes()) for f in (p/'raw').glob('*.json')}==before
print('PASS synthetic tests: coverage fallback, separate years, idempotence, duplicate/bad batch rejection, raw hashes, prior preservation')
