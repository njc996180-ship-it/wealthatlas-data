"""Public data acquisition pilot, not an application update feed.
Collect WDI GDP and population only. Retain original bytes and compare same-year
coverage. Never sign/promote a production manifest or touch app/user data.
"""
import datetime as dt
import hashlib
import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'pilot' / 'wdi'
API = 'https://api.worldbank.org/v2/'
INDICATORS = {'NY.GDP.MKTP.CD': 'USD', 'SP.POP.TOTL': 'people'}
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'
TERMS = 'https://www.worldbank.org/ext/en/legal/terms-conditions/datasets'


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')


def request(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'WealthAtlas-public-data-pilot/1.0'})
            with urllib.request.urlopen(req, timeout=25) as res:
                need(res.status == 200 and res.geturl().startswith(API), 'unexpected response or redirect')
                raw = res.read(2_000_001)
            need(0 < len(raw) <= 2_000_000, 'response size invalid')
            return raw
        except (OSError, TimeoutError):
            if i == 2:
                raise
            time.sleep(2 ** i)


def unpack(raw, source=None):
    j = json.loads(raw)
    need(isinstance(j, list) and len(j) == 2 and isinstance(j[0], dict) and isinstance(j[1], list), 'invalid WDI response')
    h, rows = j
    need(int(h['page']) == int(h['pages']) == 1 and int(h['total']) == len(rows) and len(rows) > 0, 'incomplete response')
    if source is not None:
        need(str(h.get('sourceid')) == source, 'not WDI source 2')
    return h, rows


def metadata(raw):
    _, rows = unpack(raw)
    codes = {}
    for r in rows:
        c = r['id']
        need(isinstance(c, str) and re.fullmatch('[A-Z0-9]{3}', c) and c not in codes, 'invalid metadata code')
        region = r['region']
        need(isinstance(region, dict) and isinstance(region.get('id'), str) and isinstance(region.get('value'), str), 'missing country classification')
        codes[c] = 'aggregate' if region['id'] == 'NA' or region['value'] == 'Aggregates' else 'economy'
    need(sum(v == 'economy' for v in codes.values()) >= 200 and codes.get('WLD') == 'aggregate', 'incomplete geographic metadata')
    return codes


def candidate(raw, code, year, codes, required, previous, today):
    h, rows = unpack(raw, '2')
    release = h['lastupdated']
    need(dt.date.fromisoformat(release).isoformat() == release and '2026-04-08' <= release <= today.isoformat(), 'invalid, older than baseline, or future release date')
    need(year >= '2024' and int(year) < today.year, 'not completed year')
    if previous:
        need(year >= previous['period'] and release >= previous['release'], 'older candidate')
    values, aggregates, unclassified, seen = {}, {}, {}, set()
    for r in rows:
        need(r['indicator']['id'] == code and r['date'] == year, 'mixed indicator/year')
        c = r['countryiso3code']
        if not c:
            continue
        need(isinstance(c, str) and re.fullmatch('[A-Z0-9]{3}', c) and c not in seen, 'invalid/duplicate code')
        seen.add(c)
        v = r['value']
        if v is None:
            continue
        need(type(v) in (int, float) and math.isfinite(v) and v >= 0, 'invalid value')
        need(code != 'SP.POP.TOTL' or (type(v) is int and v <= 9007199254740991), 'population is not an integer count')
        target = values if codes.get(c) == 'economy' else aggregates if codes.get(c) == 'aggregate' else unclassified
        target[c] = v
    need(aggregates.get('WLD', 0) > 0 and aggregates.get('EUU', 0) > 0, 'missing independent world or EU total')
    missing = sorted(set(required) - set(values))
    if previous:
        missing = sorted(set(missing) | (set(previous['values']) - set(values)))
        need(set(previous['aggregates']) <= set(aggregates), 'aggregate coverage regression')
    need(not missing, 'missing required economies: ' + ','.join(missing))
    if previous and year == previous['period'] and release == previous['release']:
        need(all(values.get(c) == v for c, v in previous['values'].items()) and all(aggregates.get(c) == v for c, v in previous['aggregates'].items()), 'same-release values changed')
    return {'indicator': code, 'period': year, 'release': release, 'unit': INDICATORS[code], 'source': API + 'country/all/indicator/' + code + '?date=' + year + '&format=json&source=2&per_page=400', 'rawSHA256': digest(raw), 'values': values, 'aggregates': aggregates, 'unclassified': unclassified, 'economyCount': len(values), 'worldTotal': aggregates['WLD']}


def collect(root=ROOT, fetch=request, today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    baseline = json.loads((root / 'baseline-coverage.json').read_text())
    latest = root / 'latest-candidate.json'
    old = json.loads(latest.read_text()) if latest.exists() else {'indicators': {}}
    meta_url = API + 'country/all?format=json&per_page=400'
    meta = fetch(meta_url)
    codes = metadata(meta)
    archive = {digest(meta): meta}
    result = {'schema': 'wealthatlas-wdi-cloud-candidate-v1', 'productionFeed': False, 'source': 'World Bank, World Development Indicators', 'license': LICENSE, 'terms': TERMS, 'geographySource': meta_url, 'geographyRawSHA256': digest(meta), 'indicators': {}}
    for code in INDICATORS:
        prior = old['indicators'].get(code)
        floor = int(prior['period']) if prior else 2024
        rejected = []
        selected = None
        for y in range(today.year - 1, floor - 1, -1):
            year = str(y)
            url = API + 'country/all/indicator/' + code + '?date=' + year + '&format=json&source=2&per_page=400'
            try:
                raw = fetch(url)
                archive[digest(raw)] = raw
                parsed = candidate(raw, code, year, codes, baseline[code], prior, today)
                selected = parsed
                print(code, year, parsed['release'], parsed['economyCount'], 'VALIDATED', flush=True)
                break
            except (ValueError, KeyError, TypeError, OSError, OverflowError) as e:
                rejected.append({'period': year, 'reason': str(e)[:2000]})
                print(code, year, 'REJECTED', str(e)[:2000], flush=True)
        need(selected is not None, 'no valid comparable candidate for ' + code + '; retain prior files')
        selected['rejectedYears'] = rejected
        result['indicators'][code] = selected
    # Validate all inputs before writing. Git commit is the publication transaction.
    raw_dir = root / 'raw'
    raw_dir.mkdir(parents=True, exist_ok=True)
    for sha, raw in archive.items():
        target = raw_dir / (sha + '.json')
        if target.exists():
            need(target.read_bytes() == raw, 'raw archive collision')
        else:
            tmp = target.with_suffix('.tmp')
            tmp.write_bytes(raw)
            tmp.replace(target)
        need(digest(target.read_bytes()) == sha, 'archive readback failure')
    body = json_bytes(result)
    tmp = latest.with_suffix('.tmp')
    tmp.write_bytes(body)
    need(tmp.read_bytes() == body, 'candidate readback failure')
    tmp.replace(latest)
    print('Candidate staged; not an application feed', digest(body), flush=True)
    return result


if __name__ == '__main__':
    collect()
