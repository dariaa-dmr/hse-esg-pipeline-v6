import json,sqlite3
from copy import deepcopy
from pathlib import Path
import pytest
from test_evidence_policy import observation,reported,bundle,D,E
from test_rfsd import setup_run,BASE,COMPANIES
from test_rfsd_collect import catalog
from esg_pipeline.evidence_policy import build_snapshot
from esg_pipeline.snapshot_policy import integrate
from esg_pipeline.company_snapshot import assemble
from esg_pipeline.evidence_policy_stage import append_policy_shadow
from esg_pipeline.snapshot_stage import append_snapshot
from esg_pipeline.rfsd_collect_stage import append_collection

def cards():return assemble([dict(COMPANIES[0],company_candidate_id='A')],[],[],[],[],2025,[])
def apply(b):return integrate(cards(),build_snapshot(b),b,{'artifact_id':'X','sha256':'a'*64})[0]

def test_independent_years_and_addressable_trace():
    e=observation('E',metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],evidence_type='SPARK_EMPLOYEE_OBSERVATION',reference_year=2024)
    r=apply(bundle([observation(),reported(),e],metrics=[D,E]))
    for name,year in [('revenue',2025),('employees',2024)]:
        m=r[name]['dimensions'][0];assert m['reference_year']==year
        fact=m['canonical_fact'];assert fact['year']==year
        decision=next(d for d in m['decisions'] if d['decision_id']==fact['decision_id'])
        assert decision['selected_observation_ids']==fact['observation_ids']
        assert set(fact['assessment_ids'])<= {a['assessment_id'] for a in m['assessments']}
    assert len(r['revenue']['dimensions'][0]['observations'])==2
    assert r['geography']==cards()[0]['geography']

@pytest.mark.parametrize('rows',[[],[observation(quality_status='REVIEW')],[reported()],[observation(),observation('X',value='200')]])
def test_no_promotion(rows):
    r=apply(bundle(rows));m=r['revenue']['dimensions'][0]
    assert m['canonical_fact'] is None
    if rows and rows[0].get('source')=='RFSD':assert m['latest_source_reported']['value']=='120'
    else:assert m['latest_verified']['value'] is None and not m['latest_verified']['observation_ids']

def test_review_new_year_retains_verified_historical():
    m=apply(bundle([observation(quality_status='REVIEW'),observation('old',reference_year=2024)]))['revenue']['dimensions'][0]
    assert m['reference_year']==2025 and m['canonical_fact']['year']==2024

def test_tampered_result_rejected():
    b=bundle([observation()]);p=build_snapshot(b);p['companies'][0]['metrics'][0]['latest_verified']['value']='999'
    with pytest.raises(ValueError,match='policy result'):integrate(cards(),p,b,{})

def test_registered_policy_snapshot_path_and_legacy_preserved(tmp_path):
    runtime,run,_,_=setup_run(tmp_path);cat,_=catalog(tmp_path)
    collection=append_collection(run,runtime,BASE/'database/registry.sql',catalog_path=cat,target_year=2025,cache=tmp_path/'cache')
    legacy=Path(collection['outputs']['financial_projection']);before=legacy.read_bytes()
    emp=observation('EMP',company_id=COMPANIES[0]['company_candidate_id'],metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],evidence_type='SPARK_EMPLOYEE_OBSERVATION',reference_year=2024)
    ep=tmp_path/'emp.json';ep.write_text(json.dumps(dict(metrics=[E],observations=[emp],search=[])))
    policy=append_policy_shadow(run,runtime,BASE/'database/registry.sql',employees_policy_path=ep)
    a=append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)
    r=json.loads(Path(a['outputs']['snapshot']).read_text().splitlines()[0])
    assert r['revenue']['decision_layer']=='EVIDENCE_POLICY_SHADOW_V1_1'
    assert r['employees']['dimensions'][0]['canonical_fact']['year']==2024
    assert legacy.read_bytes()==before
    b=append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)
    assert Path(a['outputs']['snapshot']).read_bytes()==Path(b['outputs']['snapshot']).read_bytes()
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:assert c.execute('select count(*) from releases').fetchone()[0]==0
    Path(policy['outputs']['policy_snapshot']).write_text('{}')
    with pytest.raises(ValueError,match='integrity'):append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)

def test_policy_scope_and_zero():
    r=apply(bundle([observation(value='0')]))
    assert r['contract_version']=='COMPANY_SNAPSHOT_CANDIDATE_V2'
    assert r['revenue']['dimensions'][0]['canonical_fact']['value']=='0'
    assert r['employees']==cards()[0]['employees']

def test_wrong_cohort_rejected():
    b=bundle([observation(company_id='B')],cohort=['B'],search=[])
    with pytest.raises(ValueError,match='cohort mismatch'):integrate(cards(),build_snapshot(b),b,{})

@pytest.mark.parametrize('damage',['missing_output','failed_stage'])
def test_existing_broken_policy_never_falls_back(tmp_path,damage):
    runtime,run,_,_=setup_run(tmp_path);cat,_=catalog(tmp_path)
    append_collection(run,runtime,BASE/'database/registry.sql',catalog_path=cat,target_year=2025,cache=tmp_path/'cache')
    policy=append_policy_shadow(run,runtime,BASE/'database/registry.sql')
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
        if damage=='missing_output':c.execute("delete from stage_outputs where stage_run_id=? and output_role='policy_snapshot'",(policy['stage_run_id'],))
        else:c.execute("update stage_runs set status='FAILED' where stage_run_id=?",(policy['stage_run_id'],))
    with pytest.raises(ValueError):append_snapshot(run,runtime,BASE/'database/registry.sql',target_year=2025)
