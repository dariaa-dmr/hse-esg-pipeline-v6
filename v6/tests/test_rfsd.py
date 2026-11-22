import copy
import csv
import json
import sqlite3
from pathlib import Path

import pytest
from esg_pipeline.rfsd import observations, reconcile, read_rows, validate_metadata
from esg_pipeline.rfsd_stage import append_rfsd_shadow
from esg_pipeline.foundation import Foundation
from esg_pipeline.util import file_sha256

BASE = Path(__file__).resolve().parents[1]
COMPANIES = [{'identifier_type': 'INN', 'identifier_value': '0274051582', 'company_candidate_id': 'C1'}]
META = {'dataset_version': 'TEST_FIXTURE', 'dataset_revision': 'synthetic-v1', 'source_url': 'https://example.org/rfsd-fixture', 'retrieved_at': '2026-10-08T12:00:00Z', 'input_unit': 'THOUSAND_RUB', 'unit_evidence': 'Synthetic fixture explicit unit', 'partition_year': 2025}
ROW = {'inn': '0274051582', 'line_2110': '1234.567', 'filed': '1', 'imputed': '0', 'outlier': '0', 'totals_adjustment': '0', 'articulated': '1'}


def obs(rows=None, meta=None):
    return observations(enumerate(rows or [ROW], 1), COMPANIES, meta or META, 'a' * 64, 2025)


def fact(value='1234567', **kwargs):
    return dict(fact_id='F1', inn='0274051582', metric='revenue', reference_period=2025, value_rub=value, unit='RUB', provider='SPARK', fact_status='VERIFIED', entity_scope='LEGAL_ENTITY_UNCONSOLIDATED', evidence_ids=['SPARK-E1'], **kwargs)


def test_decimal_units_zero_and_identity():
    rows, _, _, _ = obs([ROW, dict(ROW, inn='1234567890')])
    assert rows[0]['value_rub'] == '1234567'
    assert rows[0]['inn'] == '0274051582'
    assert rows[0]['epistemic_status'] == 'SOURCE_REPORTED'
    zero = obs([dict(ROW, line_2110='0')])[0][0]
    missing = obs([dict(ROW, line_2110='')])[0][0]
    assert zero['value_rub'] == '0' and zero['status'] == 'SOURCE_REPORTED_READY'
    assert missing['value_rub'] is None and missing['status'] == 'REVIEW'


@pytest.mark.parametrize('change', [
    {'imputed':'1'}, {'outlier':'1'}, {'filed':'0'}, {'filed':''},
    {'totals_adjustment':'1'}, {'articulated':''}, {'line_2110':'NaN'},
    {'line_2110':'Infinity'}, {'line_2110':'abc'}, {'line_2110':'-1'},
    {'year':'2024'}, {'year':'2025.1'}, {'imputed':'2'},
])
def test_uncertain_values_are_review(change):
    row = obs([dict(ROW, **change)])[0][0]
    assert row['status'] == 'REVIEW'
    assert reconcile([row], [fact()])[0]['comparison_status'] == 'NOT_COMPARABLE_REVIEW'


def test_duplicate_and_conflicting_evidence_retained():
    for b, reason in [(ROW, 'DUPLICATE_OBSERVATION'), (dict(ROW, line_2110='2'), 'CONFLICTING_RFSD_OBSERVATIONS')]:
        rows = obs([ROW, b])[0]
        assert len(rows) == 2 and len({r['evidence_id'] for r in rows}) == 2
        assert all(reason in r['reasons'] for r in rows)


def test_identity_missing_year_and_coverage():
    result = obs([dict(ROW, inn='274051582'), dict(ROW, inn='1234567890')])
    assert result[0] == [] and result[2][0]['status'] == 'SOURCE_MISSING'
    assert result[3]['scanned'] == 2
    meta = dict(META); meta.pop('partition_year')
    assert obs(meta=meta)[0][0]['status'] == 'REVIEW'


def test_metadata_units_fail_closed():
    for key in META:
        meta = dict(META); meta.pop(key)
        if key != 'partition_year':
            with pytest.raises(ValueError): validate_metadata(meta)
    with pytest.raises(ValueError): validate_metadata(dict(META, input_unit='UNKNOWN'))


def test_comparison_does_not_mutate_verified_values():
    row = obs()[0][0]
    for facts, expected in [([], 'VERIFIED_VALUE_MISSING'), ([fact()], 'MATCH'), ([fact('99')], 'MISMATCH'), ([fact(), fact()], 'VERIFIED_SNAPSHOT_AMBIGUOUS')]:
        before = copy.deepcopy(facts)
        assert reconcile([row], facts)[0]['comparison_status'] == expected
        assert facts == before
    bad = fact(); bad['entity_scope'] = 'GROUP'
    with pytest.raises(ValueError): reconcile([row], [bad])


def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def setup_run(tmp_path):
    runtime = tmp_path / 'runtime'
    with_foundation = Foundation(runtime, BASE / 'database/registry.sql')
    f = with_foundation
    run = f.create_run(code_version='test', config_hash='test')
    stage = f.start_stage(run, '05_company_resolution_shadow', code_version='test', config_hash='test')
    path = f.stage_dir(stage) / 'outputs/companies.csv'; write_csv(path, COMPANIES)
    aid = f.register_existing_artifact(path, 'COMPANIES', stage_run_id=stage)
    f.attach_output(stage, aid, 'candidates'); f.finish_stage(stage); f.set_run_status(run, 'SUCCEEDED'); f.registry.close()
    src = tmp_path / 'rfsd.csv'; write_csv(src, [ROW, dict(ROW, imputed='1', line_2110='2')])
    meta = tmp_path / 'metadata.json'; meta.write_text(json.dumps(META))
    return runtime, run, src, meta


def test_stage_lineage_retry_schema_and_no_release(tmp_path):
    runtime, run, src, meta = setup_run(tmp_path)
    before = file_sha256(src)
    args = dict(input_path=src, metadata_path=meta)
    a = append_rfsd_shadow(run, runtime, BASE/'database/registry.sql', **args)
    b = append_rfsd_shadow(run, runtime, BASE/'database/registry.sql', **args)
    assert a['stage_status'] == b['stage_status'] == 'SUCCEEDED_WITH_REVIEW'
    assert a['stage_run_id'] != b['stage_run_id']
    assert Path(a['outputs']['observations']).read_bytes() == Path(b['outputs']['observations']).read_bytes()
    assert before == file_sha256(src)
    from jsonschema import validate
    for role, path in a['outputs'].items():
        schema = json.loads((BASE/'schemas'/('rfsd_' + role + '_v1.schema.json')).read_text())
        content = Path(path).read_text()
        for row in ([json.loads(content)] if role == 'summary' else [json.loads(x) for x in content.splitlines()]):
            validate(row, schema)
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert c.execute('SELECT COUNT(*) FROM releases').fetchone()[0] == 0
        for path, sha in c.execute('SELECT path,sha256 FROM artifacts'):
            assert file_sha256(runtime/path) == sha
        assert c.execute("SELECT COUNT(*) FROM stage_runs WHERE stage_name='rfsd_source_reported_shadow'").fetchone()[0] == 2


def test_stage_failure_records_error_and_blocks_retry(tmp_path):
    runtime, run, src, meta = setup_run(tmp_path)
    src.write_text('inn,year\n0274051582,2025\n')
    with pytest.raises(ValueError): append_rfsd_shadow(run, runtime, BASE/'database/registry.sql', input_path=src, metadata_path=meta)
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
        assert c.execute('SELECT status FROM pipeline_runs').fetchone()[0] == 'FAILED'
        assert c.execute("SELECT status FROM stage_runs WHERE stage_name='rfsd_source_reported_shadow'").fetchone()[0] == 'FAILED'


def test_parquet_and_csv_equivalence(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    csv_path = tmp_path/'sample.csv'; write_csv(csv_path, [ROW])
    parq = tmp_path/'sample.parquet'; pq.write_table(pa.Table.from_pylist([ROW]), parq)
    assert list(read_rows(csv_path, 2025)) == list(read_rows(parq, 2025))
    with pytest.raises(ValueError): list(read_rows(parq))


def test_append_after_real_phase11_leaves_geo_unchanged(tmp_path):
    from test_phase10_spark_structure_v2 import Phase10SparkStructureV2Tests
    from esg_pipeline.geo_approval import run_phase11
    x = Phase10SparkStructureV2Tests(); x.setUp()
    try:
        runtime = tmp_path/'full_runtime'
        result = run_phase11(x._input_for_inns(['0274051582']), runtime, x.ddl,
                             **x._common(), spark_structure_bundle_path=x.fixtures,
                             spark_geo_completion_policy_v2_path=x.p10v2)
        geo = {p: file_sha256(Path(p)) for p in result['phase11']['outputs'].values()}
        source = tmp_path/'source.csv'; write_csv(source, [ROW])
        meta = tmp_path/'metadata.json'; meta.write_text(json.dumps(META))
        added = append_rfsd_shadow(result['phase11']['run_id'], runtime, x.ddl, input_path=source, metadata_path=meta)
        assert added['stage_status'] == 'SUCCEEDED'
        assert added['summary']['observations'] == 1
        assert all(file_sha256(Path(p)) == sha for p, sha in geo.items())
        assert added['summary']['verified_fact_writes'] == 0
    finally:
        x.tearDown()
