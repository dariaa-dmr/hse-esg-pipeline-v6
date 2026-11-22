import json
import sqlite3
from pathlib import Path
import pytest
from test_rfsd import setup_run, BASE, COMPANIES
from test_rfsd_collect import catalog, sample
from esg_pipeline.rfsd_collect_stage import append_collection
from esg_pipeline.snapshot_stage import append_snapshot
from esg_pipeline.company_snapshot import assemble, employee_projection
from esg_pipeline.financial_projection import project
from esg_pipeline.util import file_sha256


def test_technical_retry_same_inputs_preserves_attempt(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);path,entry=catalog(tmp_path)
    raw=(tmp_path/'source.csv').read_bytes();(tmp_path/'source.csv').unlink()
    args=dict(catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    first=append_collection(run,runtime,BASE/'database/registry.sql',**args)
    assert first['stage_status']=='FAILED' and first['summary']['retryable_failure']
    saved={p:p.read_bytes() for p in Path(first['outputs']['summary']).parent.iterdir()}
    (tmp_path/'source.csv').write_bytes(raw)
    second=append_collection(run,runtime,BASE/'database/registry.sql',**args)
    assert second['stage_status']=='SUCCEEDED_WITH_REVIEW'
    assert second['summary']['retry_of_stage_run_id']==first['stage_run_id']
    assert all(p.read_bytes()==b for p,b in saved.items())


def test_retry_changed_config_and_integrity_failure_blocked(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);path,entry=catalog(tmp_path)
    (tmp_path/'source.csv').unlink()
    args=dict(catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    append_collection(run,runtime,BASE/'database/registry.sql',**args)
    with pytest.raises(ValueError,match='new run'):
        append_collection(run,runtime,BASE/'database/registry.sql',**dict(args,target_year=2026))


def test_nontechnical_retry_rejected(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);path,entry=catalog(tmp_path)
    (tmp_path/'source.csv').write_text('corrupt')
    args=dict(catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    first=append_collection(run,runtime,BASE/'database/registry.sql',**args)
    assert not first['summary']['retryable_failure']
    with pytest.raises(ValueError,match='nontechnical'):
        append_collection(run,runtime,BASE/'database/registry.sql',**args)


def employee(**changes):
    return dict(dict(observation_id='EMP1',inn=COMPANIES[0]['identifier_value'],metric='employees',measure='AVERAGE_HEADCOUNT',value='0',unit='PERSONS',reference_period=2025,source='SPARK',epistemic_status='VERIFIED',evidence_ids=['E1']),**changes)


def test_employee_zero_conflict_and_estimate_boundary():
    assert employee_projection([employee()],2025)['latest_available']['value']=='0'
    assert employee_projection([employee(),employee(observation_id='EMP2',value='1')],2025)['latest_available']['status']=='CONFLICT'
    with pytest.raises(ValueError,match='estimates'):
        employee_projection([employee(epistemic_status='ESTIMATED')],2025)
    with pytest.raises(ValueError):employee_projection([employee(value='1.5')],2025)


def test_snapshot_preserves_roles_rows_and_source_descriptions():
    cid=COMPANIES[0]['company_candidate_id']
    links=[dict(company_candidate_id=cid,source_record_id='S1',Description='Unverified old text'),dict(company_candidate_id=cid,source_record_id='S2')]
    geo=[dict(company_candidate_id=cid,semantic_role='REGISTRATION',approval_status='APPROVED_SHADOW')]
    financial=project(COMPANIES,sample(),[],2025,True)
    row=assemble(COMPANIES,links,geo,financial,[],2025,[])[0]
    assert len(row['source_records'])==2
    assert row['geography']['REGISTRATION']['status']=='APPROVED_SHADOW'
    assert row['geography']['OPERATION']['status']=='UNKNOWN'
    assert row['description']['status']=='NOT_GENERATED'
    assert row['size_decision']['status']=='NOT_EVALUATED'
    assert any(r.get('Description')=='Unverified old text' for r in row['source_records'])
    with pytest.raises(ValueError,match='orphan'):
        assemble(COMPANIES,[dict(company_candidate_id='FOREIGN')],[],[],[],2025,[])


def test_registered_snapshot_repeatability_and_no_release(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);path,_=catalog(tmp_path)
    append_collection(run,runtime,BASE/'database/registry.sql',catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    a=append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)
    b=append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)
    assert Path(a['outputs']['snapshot']).read_bytes()==Path(b['outputs']['snapshot']).read_bytes()
    assert a['summary']['companies']==1 and a['summary']['release_created'] is False
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert c.execute('SELECT COUNT(*) FROM releases').fetchone()[0]==0
        for path,sha in c.execute('SELECT path,sha256 FROM artifacts'):
            assert file_sha256(runtime/path)==sha


def test_snapshot_refuses_tampered_finance(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);path,_=catalog(tmp_path)
    r=append_collection(run,runtime,BASE/'database/registry.sql',catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    Path(r['outputs']['financial_projection']).write_text('{}')
    with pytest.raises(ValueError,match='integrity'):
        append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)


def test_full_phase11_rfsd_snapshot_leaves_geo_unchanged(tmp_path):
    from test_phase10_spark_structure_v2 import Phase10SparkStructureV2Tests
    from esg_pipeline.geo_approval import run_phase11
    x=Phase10SparkStructureV2Tests();x.setUp()
    try:
        runtime=tmp_path/'runtime'
        result=run_phase11(x._input_for_inns(['0274051582']),runtime,x.ddl,**x._common(),spark_structure_bundle_path=x.fixtures,spark_geo_completion_policy_v2_path=x.p10v2)
        before={p:file_sha256(Path(p)) for p in result['phase11']['outputs'].values()}
        path,_=catalog(tmp_path);run=result['phase11']['run_id']
        append_collection(run,runtime,x.ddl,catalog_path=path,target_year=2025,cache=tmp_path/'cache')
        added=append_snapshot(run,runtime,x.ddl,target_year=2025)
        assert added['summary']['companies']==1
        row=json.loads(Path(added['outputs']['snapshot']).read_text())
        assert row['source_records'] and row['taxonomy_assignments']
        assert all(file_sha256(Path(p))==h for p,h in before.items())
    finally:x.tearDown()


def test_schema_rejects_accidental_promotion():
    from esg_pipeline.contracts import validate
    from jsonschema import ValidationError
    row=project(COMPANIES,sample(),[],2025,True)[0]
    row['canonical_fact_writes']=1
    with pytest.raises(ValidationError):validate('financial_projection_v1',row)


def test_revision_change_requires_metadata_refresh(monkeypatch):
    from esg_pipeline import rfsd_discover
    monkeypatch.setattr(rfsd_discover,'fetch',lambda url:{'sha':'b'*40})
    with pytest.raises(ValueError,match='revision changed'):
        rfsd_discover.discover({'expected_dataset_revision':'a'*40})


def test_real_legacy_report_conversion_preserves_unknown(tmp_path):
    import csv
    from esg_pipeline.rfsd_legacy import convert
    from esg_pipeline.rfsd import read_rows
    source=BASE/'tests/fixtures/rfsd_legacy/matches_2024.csv'
    output=tmp_path/'legacy_normalized.csv'
    report=convert(source,output)
    rows=list(read_rows(output))
    assert report['rows']==len(rows)==170
    assert len({row['inn'] for _,row in rows})==170
    assert all(row['totals_adjustment']==row['articulated']=='' for _,row in rows)
    original=list(csv.DictReader(source.open(encoding='utf-8-sig')))
    assert [r['RFSD_line_2110'] for r in original]==[r['line_2110'] for _,r in rows]
    assert report['unit_conversion_performed'] is False


def test_one_command_enrichment_snapshot(tmp_path,capsys):
    from esg_pipeline.cli import main
    runtime,run,_,_=setup_run(tmp_path);path,_=catalog(tmp_path)
    main(['--runtime',str(runtime),'--ddl',str(BASE/'database/registry.sql'),'enrich-snapshot',
          '--run-id',run,'--target-year','2025','--cache',str(tmp_path/'cache'),'--catalog',str(path)])
    result=json.loads(capsys.readouterr().out)
    assert result['snapshot']['summary']['companies']==1
    assert result['rfsd']['summary']['downstream_side_effects']==0


def test_employee_different_measures_never_compete():
    result=employee_projection([employee(),employee(observation_id='EMP2',measure='HEADCOUNT_AT_DATE',value='100')],2025)
    assert result['latest_available']['status']=='INCOMPARABLE_MEASURES'
    assert len(result['observations'])==2 and len(result['by_measure'])==2
