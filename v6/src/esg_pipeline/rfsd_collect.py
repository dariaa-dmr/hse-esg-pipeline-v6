"""Repeatable, catalog-driven RFSD acquisition and historical gap filling.
No changes to verified facts. Run with python -m esg_pipeline.rfsd_collect.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen
from collections import defaultdict
from .rfsd import observations, read_rows, company_index, reconcile, number


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def materialize(entry, cache, catalog_dir, network_log=None):
    """Immutable content-addressed cache; retry never trusts partial downloads."""
    expected = entry['sha256']
    if len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
        raise ValueError('invalid catalog SHA256')
    suffix = entry['format']
    if suffix not in ('csv', 'parquet'):
        raise ValueError('unsupported format')
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / (expected + '.' + suffix)
    if dest.exists() and sha(dest) == expected:
        return dest
    fd, name = tempfile.mkstemp(dir=cache, suffix='.partial')
    try:
        with os.fdopen(fd, 'wb') as out:
            if entry.get('path'):
                stream = (Path(catalog_dir) / entry['path']).open('rb')
            else:
                url = entry['download_url']
                if not url.startswith('https://'):
                    raise ValueError('HTTPS download required')
                if network_log is not None:
                    network_log.append(dict(operation="download", url=url, status="ATTEMPTED"))
                stream = urlopen(url, timeout=60)
            with stream:
                if hasattr(stream, 'geturl') and not stream.geturl().startswith('https://'):
                    raise ValueError('insecure redirect')
                for block in iter(lambda: stream.read(1024*1024), b''):
                    out.write(block)
        if sha(name) != expected:
            raise ValueError('download checksum mismatch')
        os.replace(name, dest)
        return dest
    finally:
        Path(name).unlink(missing_ok=True)


def select_coverage(companies, obs, verified, target_year, acquisition_complete):
    """Target year first, then latest earlier year; verified wins within a year.
    Review values remain visible as candidates, never promoted to verified.
    """
    targets = company_index(companies)
    groups = defaultdict(list)
    for row in obs:
        y = row['reference_period']
        if y is not None and y <= target_year and row['value_rub'] is not None and number(row['value_rub']) >= 0:
            if 'PARTITION_YEAR_MISMATCH' not in row['reasons']:
                groups[row['inn']].append(dict(row, origin='RFSD'))
    # Validate the trusted snapshot even when observations are empty.
    reconcile([], verified)
    for fact in verified:
        if fact['inn'] in targets and 1900 <= fact['reference_period'] <= target_year and number(fact['value_rub']) >= 0:
            groups[fact['inn']].append(dict(fact, origin='SPARK', evidence_id=fact['fact_id']))
    result = []
    for key, cid in sorted(targets.items()):
        choices = groups[key]
        selected = []
        if choices:
            latest = max(r['reference_period'] for r in choices)
            selected = [r for r in choices if r['reference_period'] == latest]
            trusted = [r for r in selected if r['origin'] == 'SPARK']
            selected = trusted or selected
        conflict = len({number(r['value_rub']) for r in selected}) > 1
        year = selected[0]['reference_period'] if selected else None
        quality = ('VERIFIED' if selected and selected[0]['origin'] == 'SPARK' else
                   'SOURCE_REPORTED_REVIEW' if any(r.get('status') == 'REVIEW' for r in selected) else 'SOURCE_REPORTED')
        status = ('CONFLICT' if conflict else quality) if selected else ('NOT_FOUND' if acquisition_complete else 'SEARCH_INCOMPLETE')
        result.append(dict(inn=key, company_candidate_id=cid, metric='revenue', target_year=target_year,
            selected_year=year, historical_fallback=year is not None and year != target_year,
            age_years=target_year-year if year is not None else None, status=status,
            value_rub=None if conflict or not selected else selected[0]['value_rub'], unit='RUB',
            sources=sorted({r['origin'] for r in selected}),
            display_label='; '.join(sorted({('По данным РББО/RFSD' if r['origin']=='RFSD' else 'СПАРК: верифицировано') for r in selected})),
            selected_quality_reasons=sorted({reason for r in selected for reason in r.get('reasons', [])}),
            evidence_ids=sorted({r['evidence_id'] for r in selected}),
            candidate_values=sorted({r['value_rub'] for r in selected}),
            search_complete=acquisition_complete, verified_facts_modified=False))
    return result


def collect(catalog_path, companies, verified, cache, target_year, network_log=None):
    network_log = [] if network_log is None else network_log
    if type(target_year) is not int or not 1900 <= target_year <= 2100:
        raise ValueError('invalid target year')
    catalog_path = Path(catalog_path)
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    if catalog.get('contract') != 'RFSD_CATALOG_V1' or not catalog.get('partitions'):
        raise ValueError('nonempty RFSD_CATALOG_V1 required')
    entries=catalog['partitions']
    keys=[(r.get('sha256'),r.get('metadata',{}).get('partition_year')) for r in entries]
    if len(keys)!=len(set(keys)):
        raise ValueError('duplicate catalog partition')
    company_index(companies)
    identity_exclusions=[dict(company_candidate_id=c.get('company_candidate_id'), status='IDENTITY_NOT_SEARCHABLE', reason='RFSD_REQUIRES_INN', identifier_type=c.get('identifier_type')) for c in companies if c.get('identifier_type')!='INN']
    reconcile([], verified)
    obs, audit, diagnostics = [], [], []
    for entry in catalog['partitions']:
        try:
            meta = entry['metadata']
            year = meta['partition_year']
            if type(year) is not int or not 1900 <= year <= 2100:
                raise ValueError('invalid partition year')
            if year > target_year:
                audit.append(dict(sha256=entry.get('sha256'), year=year, status='FUTURE_SKIPPED'))
                continue
            path = materialize(entry, cache, catalog_path.parent, network_log)
            rows, diag, _, counts = observations(read_rows(path, year), companies, meta, entry['sha256'], year)
            obs.extend(rows)
            diagnostics.extend(dict(d, partition_sha256=entry['sha256']) for d in diag)
            audit.append(dict(sha256=entry['sha256'], year=year, status='READ', counts=counts))
        except Exception as exc:
            from .rfsd_retry import retryable
            audit.append(dict(sha256=entry.get('sha256'), status='ERROR', error=str(exc), error_type=type(exc).__name__, retryable=retryable(exc)))
    # Detect conflicts across partitions, not only inside individual files.
    groups = defaultdict(list)
    for row in obs:
        groups[(row['inn'], row['reference_period'])].append(row)
    for group in groups.values():
        if len({r['value_rub'] for r in group}) > 1:
            for row in group:
                row['status'] = 'REVIEW'
                row['reasons'] = sorted(set(row['reasons'] + ['CONFLICTING_RFSD_OBSERVATIONS']))
    complete = any(r['status'] == 'READ' for r in audit) and all(r['status'] != 'ERROR' for r in audit)
    coverage = select_coverage(companies, obs, verified, target_year, complete)
    from .financial_projection import project
    financial = project(companies, obs, verified, target_year, complete)
    from .contracts import validate
    for row in financial: validate('financial_projection_v1',row)
    return dict(contract='RFSD_COLLECTION_V1', catalog_sha256=sha(catalog_path),
        target_year=target_year, acquisition_complete=complete,
        retryable_failure=bool([r for r in audit if r['status']=='ERROR']) and all(r.get('retryable',False) for r in audit if r['status']=='ERROR'), search_scope='DECLARED_CATALOG_ONLY',
        identity_exclusions=identity_exclusions, observations=obs, comparisons=reconcile(obs, verified), coverage=coverage, financial_projection=financial,
        network_log=network_log, acquisition_network_calls=len(network_log),
        network_count_semantics='APPLICATION_REQUEST_ATTEMPTS_EXCLUDING_HTTP_REDIRECTS', downstream_side_effects=0,
        acquisition_log=audit, diagnostics=diagnostics,
        summary=dict(companies=len(coverage), identity_excluded=len(identity_exclusions), with_value=sum(r['value_rub'] is not None for r in coverage),
                     historical=sum(r['historical_fallback'] for r in coverage),
                     unresolved=sum(r['value_rub'] is None for r in coverage), final_fact_writes=0))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalog', required=True)
    p.add_argument('--companies', required=True, help='Phase05 company candidates JSONL')
    p.add_argument('--verified-revenue', help='Verified SPARK revenue JSONL')
    p.add_argument('--target-year', required=True, type=int)
    p.add_argument('--cache', required=True)
    p.add_argument('--output', required=True, help='New immutable attempt directory')
    a = p.parse_args()
    def jsonl(path):
        return [json.loads(s) for s in Path(path).read_text(encoding='utf-8').splitlines() if s.strip()]
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    result = collect(a.catalog, jsonl(a.companies), jsonl(a.verified_revenue) if a.verified_revenue else [], a.cache, a.target_year)
    for key in ('observations','comparisons','coverage','financial_projection','identity_exclusions','network_log','acquisition_log','diagnostics'):
        (out/(key+'.jsonl')).write_text(''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in result.pop(key)),encoding='utf-8')
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    if not result['acquisition_complete']:
        raise SystemExit(2)

if __name__ == '__main__':
    main()
