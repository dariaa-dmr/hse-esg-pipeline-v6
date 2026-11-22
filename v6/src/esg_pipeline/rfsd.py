"""Offline RFSD revenue observations. Never selects or overwrites verified facts."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

CONTRACT = 'RFSD_REVENUE_OBSERVATION_V1'
FLAGS = ('filed', 'imputed', 'outlier', 'totals_adjustment', 'articulated')
REQUIRED = {'inn', 'line_2110', 'filed', 'imputed', 'outlier'}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def inn(value):
    text = str(value or '').strip()
    return text if re.fullmatch(r'[0-9]{10}|[0-9]{12}', text) else None


def number(value):
    if value is None or str(value).strip().lower() in {'', 'na', 'nan', 'null', 'none'}:
        return None
    try:
        n = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError('invalid numeric value') from exc
    if not n.is_finite():
        raise ValueError('non-finite numeric value')
    return n


def decimal_text(value):
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def flag(value):
    try:
        n = number(value)
    except ValueError:
        return 'INVALID'
    return int(n) if n in (Decimal(0), Decimal(1)) else ('UNKNOWN' if n is None else 'INVALID')


def validate_metadata(meta):
    for key in ('dataset_version', 'dataset_revision', 'source_url', 'retrieved_at', 'unit_evidence'):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise ValueError(f'metadata requires {key}')
    if not meta['source_url'].startswith(('https://', 'http://')):
        raise ValueError('source_url must be an explicit HTTP(S) source URL')
    if meta.get('input_unit') not in ('RUB', 'THOUSAND_RUB'):
        raise ValueError('input_unit must be declared; units are never inferred')
    year = meta.get('partition_year')
    if year is not None and (type(year) is not int or not 1900 <= year <= 2100):
        raise ValueError('invalid partition_year')


def read_rows(path, partition_year=None):
    """Read one immutable CSV or Parquet file, retaining 1-based row lineage."""
    path = Path(path)
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            names = reader.fieldnames or []
            if len(names) != len(set(names)) or not REQUIRED <= set(names):
                raise ValueError('duplicate or missing RFSD columns')
            if 'year' not in names and partition_year is None:
                raise ValueError('year column or explicit partition_year required')
            for index, row in enumerate(reader, 1):
                if None in row or any(v is None for v in row.values()):
                    raise ValueError(f'malformed CSV row {index}')
                yield index, row
    elif path.suffix.lower() == '.parquet':
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise ValueError('Parquet input requires the optional pyarrow dependency') from exc
        reader = pq.ParquetFile(path)
        names = reader.schema_arrow.names
        if not REQUIRED <= set(names):
            raise ValueError('missing RFSD Parquet columns')
        if 'year' not in names and partition_year is None:
            raise ValueError('year column or explicit partition_year required')
        columns = sorted((REQUIRED | set(FLAGS) | {'year'}) & set(names))
        index = 0
        for batch in reader.iter_batches(batch_size=8192, columns=columns):
            for row in batch.to_pylist():
                index += 1
                yield index, row
    else:
        raise ValueError('RFSD input must be a CSV or Parquet file')


def company_index(companies):
    result = {}
    for row in companies:
        if row.get('identifier_type') != 'INN':
            continue
        key = inn(row.get('identifier_value'))
        cid = row.get('company_candidate_id')
        if not key or not cid:
            raise ValueError('invalid company identity')
        if key in result and result[key] != cid:
            raise ValueError('ambiguous company INN')
        result[key] = cid
    if not result:
        raise ValueError('no INN company candidates')
    return result


def observations(rows, companies, meta, raw_sha256, target_year):
    validate_metadata(meta)
    if type(target_year) is not int or not 1900 <= target_year <= 2100:
        raise ValueError('invalid target year')
    targets = company_index(companies)
    output, diagnostics = [], []
    counts = Counter()
    multiplier = Decimal(1000 if meta['input_unit'] == 'THOUSAND_RUB' else 1)
    for index, raw in rows:
        counts['scanned'] += 1
        key = inn(raw.get('inn'))
        if not key:
            counts['invalid_identity'] += 1
            diagnostics.append({'row': index, 'reason': 'INVALID_INN'})
            continue
        if key not in targets:
            counts['out_of_scope'] += 1
            continue
        reasons = []
        year_value = raw.get('year', meta.get('partition_year'))
        try:
            y = number(year_value)
            if y is None or y != y.to_integral_value() or not 1900 <= y <= 2100:
                raise ValueError('invalid year')
            year = int(y)
            if meta.get('partition_year') is not None and year != meta['partition_year']:
                reasons.append('PARTITION_YEAR_MISMATCH')
        except ValueError:
            year = None
            reasons.append('INVALID_YEAR')
        values = {name: flag(raw.get(name)) for name in FLAGS}
        try:
            amount = number(raw.get('line_2110'))
            if amount is None:
                reasons.append('MISSING_REVENUE')
            elif amount < 0:
                reasons.append('NEGATIVE_REVENUE')
        except ValueError:
            amount = None
            reasons.append('INVALID_REVENUE')
        if year != target_year:
            reasons.append('NOT_TARGET_YEAR')
        for name, expected in (('filed', 1), ('imputed', 0), ('outlier', 0)):
            if values[name] != expected:
                reasons.append(name.upper() + '_' + str(values[name]))
        if values['totals_adjustment'] != 0:
            reasons.append('TOTALS_ADJUSTMENT_' + str(values['totals_adjustment']))
        if values['articulated'] != 1:
            reasons.append('ARTICULATION_' + str(values['articulated']))
        rub = decimal_text(amount * multiplier) if amount is not None else None
        row = {
            'contract_version': CONTRACT,
            'evidence_id': 'RFSD_' + digest([raw_sha256, index, meta])[:24],
            'company_candidate_id': targets[key], 'inn': key,
            'metric': 'revenue', 'reference_period': year, 'entity_scope': 'LEGAL_ENTITY_UNCONSOLIDATED',
            'source': 'RFSD', 'evidence_type': 'RFSD_FINANCIAL_STATEMENT_REVENUE',
            'epistemic_status': 'SOURCE_REPORTED', 'display_label': 'По данным РББО/RFSD',
            'source_value_kind': 'RECONSTRUCTED' if values['imputed'] == 1 else 'DATASET_REPORTED',
            'raw_value': None if raw.get('line_2110') is None else str(raw['line_2110']),
            'value_rub': rub, 'input_unit': meta['input_unit'], 'unit': 'RUB',
            'source_field': 'line_2110', 'dataset_version': meta['dataset_version'],
            'dataset_revision': meta['dataset_revision'], 'source_url': meta['source_url'],
            'retrieved_at': meta['retrieved_at'], 'raw_artifact_sha256': raw_sha256,
            'raw_row_number': index, 'source_flags': values,
            'status': 'REVIEW' if reasons else 'SOURCE_REPORTED_READY',
            'reasons': sorted(set(reasons)),
        }
        row['observation_key'] = digest([CONTRACT, key, year, 'revenue', meta['dataset_version'], meta['dataset_revision'], rub, values])
        output.append(row)
        counts['matched_rows'] += 1
    by_key = defaultdict(list)
    for row in output:
        by_key[(row['inn'], row['reference_period'])].append(row)
    for group in by_key.values():
        if len(group) > 1:
            reason = 'DUPLICATE_OBSERVATION' if len({r['observation_key'] for r in group}) == 1 else 'CONFLICTING_RFSD_OBSERVATIONS'
            for row in group:
                row['status'] = 'REVIEW'
                row['reasons'] = sorted(set(row['reasons'] + [reason]))
    coverage = []
    for key, cid in sorted(targets.items()):
        found = by_key.get((key, target_year), [])
        coverage.append({'inn': key, 'company_candidate_id': cid, 'reference_period': target_year,
                         'status': 'PRESENT' if found else 'SOURCE_MISSING', 'observation_count': len(found)})
    counts['matched_companies'] = len({r['inn'] for r in output})
    return output, diagnostics, coverage, dict(counts)


def reconcile(obs, verified):
    """Read-only comparison against an explicit caller-supplied verified SPARK snapshot."""
    index = defaultdict(list)
    for fact in verified:
        required = ('fact_id', 'inn', 'metric', 'reference_period', 'value_rub', 'unit', 'provider', 'fact_status', 'entity_scope', 'evidence_ids')
        if any(k not in fact for k in required):
            raise ValueError('incomplete verified fact contract')
        if fact['provider'] != 'SPARK' or fact['fact_status'] != 'VERIFIED' or fact['unit'] != 'RUB' or fact['metric'] != 'revenue' or fact['entity_scope'] != 'LEGAL_ENTITY_UNCONSOLIDATED':
            raise ValueError('unsupported verified fact semantics')
        if not fact['fact_id'] or not isinstance(fact['evidence_ids'], list) or not fact['evidence_ids'] or not all(isinstance(x, str) and x for x in fact['evidence_ids']):
            raise ValueError('verified fact provenance missing')
        if not inn(fact['inn']) or type(fact['reference_period']) is not int or number(fact['value_rub']) is None:
            raise ValueError('invalid verified fact value/identity/period')
        index[(fact['inn'], fact['reference_period'])].append(fact)
    result = []
    for row in obs:
        facts = index.get((row['inn'], row['reference_period']), [])
        if row['status'] != 'SOURCE_REPORTED_READY':
            status = 'NOT_COMPARABLE_REVIEW'
        elif not facts:
            status = 'VERIFIED_VALUE_MISSING'
        elif len(facts) != 1:
            status = 'VERIFIED_SNAPSHOT_AMBIGUOUS'
        else:
            status = 'MATCH' if number(row['value_rub']) == number(facts[0]['value_rub']) else 'MISMATCH'
        result.append({'evidence_id': row['evidence_id'], 'inn': row['inn'], 'reference_period': row['reference_period'],
                       'comparison_status': status, 'verified_fact_ids': [f['fact_id'] for f in facts],
                       'rfsd_value_rub': row['value_rub'], 'verified_values_rub': [f['value_rub'] for f in facts],
                       'action': 'REVIEW' if status in {'MISMATCH', 'VERIFIED_SNAPSHOT_AMBIGUOUS'} else 'RETAIN_SEPARATELY'})
    return result
