from copy import deepcopy
from itertools import permutations
import json
import pytest
from esg_pipeline.evidence_policy import assess, build_snapshot, reconcile_group, completeness, write_shadow, CAPABILITIES
D=['revenue','ANNUAL_REVENUE','LEGAL_ENTITY_UNCONSOLIDATED','RUB']
E=['employees','AVERAGE_HEADCOUNT','LEGAL_ENTITY','PERSONS']
ASOF='2026-10-09T11:19:44+03:00'
def observation(oid='S1',**changes):
    o=dict(observation_id=oid,company_id='A',metric='revenue',measurement_semantics='ANNUAL_REVENUE',entity_scope='LEGAL_ENTITY_UNCONSOLIDATED',unit='RUB',source='SPARK',evidence_type='SPARK_VERIFIED_REVENUE_SNAPSHOT',reference_year=2025,value='100',origin='SOURCE',quality_status='READY',evidence_ids=['e-'+oid],validation=dict(successful_read=True,metric_established=True,period_established=True,measurement_semantics_established=True,entity_established=True,value_valid=True))
    o.update(changes);return o

def reported(**kw):return observation('R1',source='RFSD',evidence_type='RFSD_FINANCIAL_STATEMENT_REVENUE',value='120',**kw)
def bundle(rows=None,**kw):
    b=dict(run_id='fixture',as_of_date=ASOF,cohort=['A'],metrics=[D],observations=rows or [],search=[dict(company_id='A',dimension=D,plan=['SPARK','RFSD'],executions={'SPARK':'FOUND','RFSD':'FOUND'})],description_fields=[D]);b.update(kw);return b

def metric(b):return build_snapshot(b)['companies'][0]['metrics'][0]

def test_T02_unknown_provider_cannot_claim_verified():
    r=assess(observation(source='UNREGISTERED',trust='VERIFIED'),{'A'},ASOF)
    assert r['trust']=='QUARANTINED' and not r['admissible_for_reference_year']

def test_T03_verified_preferred_and_discrepancy_retained():
    m=metric(bundle([observation(),reported()]))
    assert m['latest_available']['status']=='VERIFIED_SOURCE_PREFERRED'
    assert m['latest_available']['value']=='100' and m['reconciliation'][0]['discrepancy_recorded']
    assert m['description']['authorized']

def test_T04_verified_conflict_no_winner():
    m=metric(bundle([observation(),observation('S2',value='120')]))
    assert m['latest_verified']['status']=='REVIEW' and m['latest_verified']['value'] is None
    assert not m['description']['authorized']

def test_T05_reported_conflict_no_winner():
    r=reported();r2=dict(r,observation_id='R2',value='130')
    assert metric(bundle([r,r2]))['latest_available']['value'] is None

def test_T06_freshness_independent():
    m=metric(bundle([observation(reference_year=2024),reported()]))
    assert m['latest_verified']['year']==2024 and m['latest_available']['year']==2025
    assert m['latest_verified']['historical_fallback']

@pytest.mark.parametrize('value',[None,''])
def test_T08_null_does_not_set_reference(value):
    assert metric(bundle([observation(value=value)]))['reference_year'] is None

def test_T09_zero_not_missing():assert metric(bundle([observation(value='0')]))['latest_verified']['value']=='0'

def test_T10_independent_metric_periods():
    emp=observation('E',metric='employees',measurement_semantics='AVERAGE_HEADCOUNT',entity_scope='LEGAL_ENTITY',unit='PERSONS',evidence_type='SPARK_EMPLOYEE_OBSERVATION',reference_year=2024)
    mm=build_snapshot(bundle([observation(),emp],metrics=[D,E]))['companies'][0]['metrics']
    assert {m['reference_year'] for m in mm}=={2024,2025}
    assert all(m['latest_verified']['historical_fallback'] is False for m in mm)

def test_T11_historical_gap():
    m=metric(bundle([observation(reference_year=2024),observation('B',company_id='B')],cohort=['A','B']))
    assert m['latest_verified']['reference_gap_years']==1

def test_T12_no_calendar_default():assert metric(bundle())['reference_year'] is None

def test_T13_partial_search_keeps_value():
    b=bundle([observation()]);b['search'][0]['executions']['RFSD']='FAILED';m=metric(b)
    assert m['search']['state']=='INCOMPLETE' and m['latest_verified']['value']=='100'

def test_T14_complete_empty_unknown():assert metric(bundle())['outcome']=='UNKNOWN_WITHIN_DECLARED_SCOPE'
def test_T15_not_started():assert metric(bundle(search=[]))['outcome']=='NOT_CHECKED'
def test_T16_future_year_retained():
    r=build_snapshot(bundle([observation(reference_year=2027)]));assert len(r['observations'])==1 and r['reference_periods'][0]['reference_year'] is None

def test_T17_incomparable_dimensions_rejected():
    a=assess(observation(),{'A'},ASOF);b=dict(a,measurement_semantics='INTERIM_REVENUE')
    with pytest.raises(ValueError,match='incomparable'):reconcile_group([a,b])

def test_T18_reported_description_denied():assert not metric(bundle([reported()]))['description']['authorized']
def test_T20_size_does_not_filter():
    r=build_snapshot(bundle([observation(value='1')],cohort=['A','B']));assert r['cohort_count']==2 and r['size_decision']=='NOT_EVALUATED'

def test_T21_retry_identity_and_tamper(tmp_path):
    b=bundle([observation()]);out=tmp_path/'run';a=write_shadow(b,out)
    assert write_shadow(b,out)==a
    with pytest.raises(ValueError,match='changed'):write_shadow(dict(b,as_of_date='2026-10-10T00:00:00Z'),out)
    (out/'snapshot.json').write_text('{}')
    with pytest.raises(ValueError,match='tampered'):write_shadow(b,out)

def test_T22_historical_verified_axes():
    m=metric(bundle([observation(reference_year=2024),reported()]))
    assert m['latest_verified']['canonical'] and m['latest_verified']['historical_fallback']

def test_T24_checked_sources_not_verified_only():
    assert 'RFSD' in build_snapshot(bundle([reported()]))['reference_periods'][0]['checked_sources']

def test_R1_review_known_period():
    r=assess(observation(quality_status='REVIEW'),{'A'},ASOF)
    assert r['admissible_for_reference_year'] and not r['admissible_for_canonical_use']

def test_R2_review_period_uncertain():
    o=observation(quality_status='REVIEW');o['validation']['period_established']=False
    assert not assess(o,{'A'},ASOF)['admissible_for_reference_year']

@pytest.mark.parametrize('origin',['IMPUTED','ESTIMATED','DERIVED','UNKNOWN'])
def test_R3_imputed_not_evidence(origin):assert metric(bundle([observation(origin=origin)]))['reference_year'] is None

def test_R4_original_provenance():
    r=build_snapshot(bundle([observation(),observation('D',origin='DERIVED',value='8.333')]))
    assert r['reference_periods'][0]['reference_year_evidence_ids']==['S1']
    assert len(r['source_records'])==2

def test_R5_review_latest_fallback():
    m=metric(bundle([observation(quality_status='REVIEW'),observation('OLD',reference_year=2024)]))
    assert m['reference_year']==2025 and m['latest_verified']['year']==2024
    assert m['latest_verified']['historical_fallback']

@pytest.mark.parametrize('field',['metric_established','period_established','measurement_semantics_established','entity_established','successful_read'])
def test_admissibility_checks_are_independent(field):
    o=observation();o['validation'][field]=False;assert not assess(o,{'A'},ASOF)['admissible_for_reference_year']

def test_out_of_cohort_and_duplicate_identity():
    with pytest.raises(ValueError,match='out-of-cohort'):build_snapshot(bundle([observation(company_id='X')]))
    with pytest.raises(ValueError,match='cohort'):build_snapshot(bundle(cohort=['A','A']))

def test_exact_duplicates_preserved_but_not_double_counted():
    o=observation();r=build_snapshot(bundle([o,o]));assert len(r['source_records'])==2 and len(r['observations'])==1
    with pytest.raises(ValueError,match='collision'):build_snapshot(bundle([o,observation(value='99')]))

def test_order_independent_resolution():
    rows=[observation(),reported(),observation('OLD',reference_year=2024)]
    result=[build_snapshot(bundle(list(p)))['companies'] for p in permutations(rows)]
    assert all(r==result[0] for r in result)

def test_boolean_value_and_string_validation_not_admitted():
    o=observation(value=True);assert not assess(o,{'A'},ASOF)['admissible_for_canonical_use']
    o=observation();o['validation']['period_established']='true';assert not assess(o,{'A'},ASOF)['admissible_for_reference_year']

def test_description_needs_explicit_field_permission():assert not metric(bundle([observation()],description_fields=[]))['description']['authorized']

def test_search_plan_rejects_unplanned_and_bad_states():
    with pytest.raises(ValueError):completeness(['A'],{'B':'FOUND'})
    with pytest.raises(ValueError):completeness(['A'],{'A':'UNKNOWN_MAGIC'})
    assert completeness(['A'],{'A':'FAILED'})['state']=='INCOMPLETE'
    assert completeness([],{})['state']=='NOT_STARTED'

def test_timezone_and_incomplete_output_rejected(tmp_path):
    with pytest.raises(ValueError,match='timezone'):build_snapshot(bundle(as_of_date='2026-10-09'))
    out=tmp_path/'run';out.mkdir()
    with pytest.raises(ValueError,match='incomplete'):write_shadow(bundle(),out)

def test_existing_rfsd_adapter_integration(tmp_path):
    from test_rfsd import COMPANIES,fact
    from test_rfsd_collect import catalog
    from esg_pipeline.rfsd_collect import collect
    from esg_pipeline.evidence_adapters import financial_bundle
    path,_=catalog(tmp_path)
    cat=json.loads(path.read_text());cat['partitions'][0]['metadata']['partition_year']=2025;path.write_text(json.dumps(cat))
    c=collect(path,COMPANIES,[fact('1')],tmp_path/'cache',2025)
    b=financial_bundle(COMPANIES,c,[fact('1')],run_id='ADAPTER',as_of_date=ASOF)
    m=build_snapshot(b)['companies'][0]['metrics'][0]
    assert m['latest_verified']['value']=='1'
    assert m['latest_available']['status']=='VERIFIED_SOURCE_PREFERRED'
    assert m['search']['state']=='COMPLETE_WITHIN_DECLARED_SCOPE'
    assert not m['description']['authorized']


def test_T23_fixed_period_is_explicit_separate_route():
    from esg_pipeline.company_snapshot import employee_projection
    from test_prebulk_readiness import employee
    assert employee_projection([employee(reference_period=2025)],2024)['latest_verified']['value'] is None
    with pytest.raises(ValueError,match='fixed period'):build_snapshot(bundle(mode='FIXED_PERIOD'))

def test_snapshot_preserves_unresolved_source_links_and_rejects_orphans():
    from esg_pipeline.snapshot_stage import partition_source_links
    companies=[{'company_candidate_id':'A'}]
    good={'company_candidate_id':'A','source_record_id':'S'}
    bad={'company_candidate_id':'','source_record_id':'U','verification_status':'INVALID_IDENTIFIER','resolution_outcome_shadow':'FAIL','INN':'200626188'}
    bound,unresolved=partition_source_links(companies,[good,bad])
    assert bound==[good] and unresolved[0]['INN']=='200626188'
    assert unresolved[0]['snapshot_disposition']=='PRESERVED_IDENTITY_REVIEW'
    with pytest.raises(ValueError,match='orphan'):partition_source_links(companies,[dict(bad,company_candidate_id='GHOST')])
    with pytest.raises(ValueError,match='orphan'):partition_source_links(companies,[dict(bad,verification_status='VERIFIED')])

def test_registered_policy_stage_repeatability_and_integrity(tmp_path):
    from test_rfsd import setup_run,BASE
    from test_rfsd_collect import catalog
    from esg_pipeline.rfsd_collect_stage import append_collection
    from esg_pipeline.evidence_policy_stage import append_policy_shadow
    runtime,run,_,_=setup_run(tmp_path);path,_=catalog(tmp_path)
    c=append_collection(run,runtime,BASE/'database/registry.sql',catalog_path=path,target_year=2025,cache=tmp_path/'cache')
    a=append_policy_shadow(run,runtime,BASE/'database/registry.sql');b=append_policy_shadow(run,runtime,BASE/'database/registry.sql')
    from pathlib import Path
    assert Path(a['outputs']['policy_snapshot']).read_bytes()==Path(b['outputs']['policy_snapshot']).read_bytes()
    assert all(a['checks'].values())
    Path(c['outputs']['observations']).write_text('{}')
    with pytest.raises(ValueError,match='integrity'):append_policy_shadow(run,runtime,BASE/'database/registry.sql')

def test_T07_catalog_year_without_successful_read_cannot_set_reference():
    o=observation();o['validation']['successful_read']=False
    b=bundle([o]);b['search'][0]['executions']={'SPARK':'FAILED','RFSD':'FAILED'}
    r=build_snapshot(b)
    assert r['reference_periods'][0]['reference_year'] is None
    assert r['reference_periods'][0]['discovery_completeness']=='INCOMPLETE'

def test_T19_geo_shadow_not_authorized_by_metric_policy():
    o=observation(metric='OPERATION',measurement_semantics='LOCATION',unit='ADDRESS',entity_scope='LEGAL_ENTITY',evidence_type='SPARK_STRUCTURAL_OPERATION_LOCATION')
    d=['OPERATION','LOCATION','LEGAL_ENTITY','ADDRESS']
    r=build_snapshot(bundle([o],metrics=[d],search=[],description_fields=[d]))
    assert not r['companies'][0]['metrics'][0]['description']['authorized']
    assert r['observations'][0]['trust']=='QUARANTINED'
