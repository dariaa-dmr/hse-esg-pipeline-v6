"""R3 fixtures explicitly prove native paths; no live providers or generation."""
from pathlib import Path
from copy import deepcopy
import csv,json,socket
import pytest
from test_productization_r1 import ws
import test_phase10_spark_structure_v2 as geo_fixture
from test_phase05 import success_payload
from test_rfsd import fact
from test_evidence_policy import observation,reported,bundle,D,E
from test_description_authorization import configured,build,metrics
from esg_pipeline.geo_approval import run_phase11
from esg_pipeline.rfsd_collect_stage import append_collection
from esg_pipeline.evidence_policy_stage import append_policy_shadow
from esg_pipeline.snapshot_stage import append_snapshot
from esg_pipeline.description_builder import DescriptionInputBuilder
from esg_pipeline.productization import canonical
from esg_pipeline.util import file_sha256
from esg_pipeline.control_read import Reader

@pytest.fixture(autouse=True)
def no_source_network(monkeypatch):
    def deny(*a,**k):raise AssertionError('R3_NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket.socket,'connect',deny)
    monkeypatch.setattr(socket,'create_connection',deny)

@pytest.fixture
def native(ws):
    x=geo_fixture.Phase10SparkStructureV2Tests();x.setUp()
    try:
        src=x._input_for_inns(['0274051582']);response=x.root/'response.jsonl'
        response.write_text(json.dumps({'inn':'0274051582','provider_status':'SUCCESS','payload':success_payload('0274051582','ООО Company 0')})+'\n')
        args=x._common();args['response_bundle_path']=response
        legal=x._legacy_spark_bundle();legal.write_text(legal.read_text(encoding='utf-8-sig').replace('1234567890','0274051582'),encoding='utf-8-sig');args['spark_geo_bundle_path']=legal
        result=run_phase11(src,ws/'runtime',ws/'v6/database/registry.sql',**args,spark_structure_bundle_path=x.fixtures,spark_geo_completion_policy_v2_path=x.p10v2)
        run=result['phase11']['run_id'];reader=Reader(ws)
        cid=reader.query("SELECT artifact_id FROM artifacts WHERE artifact_type LIKE '%CANDIDATE%' LIMIT 1")
        # Native IDs, never injected Snapshot values.
        import sqlite3
        with sqlite3.connect(ws/'runtime/pipeline_registry.sqlite') as db:
            path=db.execute("SELECT a.path FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name='05_company_resolution_shadow' AND o.output_role='candidates'",(run,)).fetchone()[0]
        p=Path(path);p=p if p.is_absolute() else ws/'runtime'/p
        c=list(csv.DictReader(p.open(encoding='utf-8-sig')))[0]
        cat=ws/'synthetic_catalog.json';raw=ws/'v6/examples/rfsd/synthetic.csv';meta=json.loads((ws/'v6/examples/rfsd/synthetic_metadata.json').read_text())
        cat.write_text(json.dumps({'contract':'RFSD_CATALOG_V1','partitions':[{'path':str(raw),'format':'csv','sha256':file_sha256(raw),'metadata':meta}]}))
        verified=ws/'verified.jsonl';verified.write_text(json.dumps(fact())+'\n')
        append_collection(run,ws/'runtime',ws/'v6/database/registry.sql',catalog_path=cat,verified_path=verified,target_year=2025,cache=ws/'runtime/cache/synthetic')
        employee=observation('EMP_R3',company_id=c['company_candidate_id'],metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],evidence_type='SPARK_EMPLOYEE_OBSERVATION',value='45')
        emp=ws/'employees.json';emp.write_text(json.dumps({'metrics':[E],'observations':[employee],'search':[]}))
        scope=ws/'scope.json';scope.write_text(json.dumps({'contract':'EXPLICIT_DESCRIPTION_SCOPE_V1','description_fields':[D,E]}))
        pol=append_policy_shadow(run,ws/'runtime',ws/'v6/database/registry.sql',employees_policy_path=emp,description_scope_path=scope)
        snap=append_snapshot(run,ws/'runtime',ws/'v6/database/registry.sql',target_year=2025)
        row=json.loads(Path(snap['outputs']['snapshot']).read_text(encoding='utf-8').splitlines()[0]);pa=next(a for a in row['input_artifacts'] if a['artifact_type']=='EVIDENCE_POLICY_POLICY_SNAPSHOT')
        ref=reader.query('SELECT * FROM artifacts WHERE path=?',(str(Path(snap['outputs']['snapshot']).relative_to(ws/'runtime')),))[0]
        builder=DescriptionInputBuilder(json.loads(Path(pol['outputs']['policy_snapshot']).read_text(encoding='utf-8')),json.loads(Path(pol['outputs']['input_bundle']).read_text(encoding='utf-8')),{'artifact_id':ref['artifact_id'],'sha256':ref['sha256']},{'artifact_id':pa['artifact_id'],'sha256':pa['sha256']})
        yield ws,run,row,builder
    finally:x.tearDown()

def test_all_native_categories_reach_authorization(native):
    ws,run,row,builder=native;out=builder.build(row);mm=set(metrics(out))
    assert {'company_name','sector','industry','subindustry','registration_region','operation_location','revenue','employees'}<=mm
    assert 'headquarters' not in mm
    assert row['identity']['identifier_value']=='0274051582'
    assert row['identity']['preferred_name_source']=='DADATA'
    assert len([f for f in out['facts'] if f['fact']['metric']=='operation_location'])==len(row['geography']['OPERATION']['facts'])
    assert row['revenue']['dimensions'][0]['latest_source_reported']['value'] is not None
    assert row['revenue']['dimensions'][0]['canonical_fact']['status'] in {'VERIFIED','VERIFIED_SOURCE_PREFERRED'}
    assert canonical(out)==canonical(builder.build(row))
    assert all(s.get('artifact_ref') for s in row['source_records'] if s.get('record_kind')=='NATIVE_GEO_SUPPORT')
    assert Reader(ws).query('SELECT * FROM releases')==[]

def test_native_missing_pointer_blocks_snapshot(native):
    ws,run,row,builder=native
    # Removing an upstream file blocks rather than silently using another source.
    from esg_pipeline.snapshot_geo_bridge import bridge
    with pytest.raises(ValueError,match='BROKEN_POINTER'):
        bridge([row],[],[],[],[],{})

@pytest.mark.parametrize('n',[0,1,3])
def test_operation_cardinality_no_truncation(n):
    row,b=configured();g=row['geography']['OPERATION']['facts'][0]
    row['geography']['OPERATION']={'status':'APPROVED_SHADOW' if n else 'UNKNOWN','facts':[dict(g,normalized_address='Fixture '+str(i),geo_approved_fact_id='F'+str(i)) for i in range(n)]}
    assert len([f for f in build(row,b)['facts'] if f['fact']['metric']=='operation_location'])==n

@pytest.mark.parametrize('category',['identity','taxonomy','geography'])
@pytest.mark.parametrize('state',['SOURCE_REPORTED','REVIEW','UNKNOWN','CONFLICT'])
def test_independent_negative_states(category,state):
    row,b=configured()
    if category=='identity':row['identity']['resolution_outcome_shadow']=state;forbidden={'company_name'}
    elif category=='taxonomy':row['taxonomy_assignments'][0]['taxonomy_outcome_shadow']=state;forbidden={'sector','industry','subindustry'}
    else:row['geography']['OPERATION']['status']=state;forbidden={'operation_location','operation_region'}
    assert not forbidden & set(metrics(build(row,b)))

@pytest.mark.parametrize('metric,dim,etype',[('revenue',D,'SPARK_VERIFIED_REVENUE_SNAPSHOT'),('employees',E,'SPARK_EMPLOYEE_OBSERVATION')])
@pytest.mark.parametrize('origin,value',[('ESTIMATE','10'),('IMPUTED','10'),('ESTIMATE','10..20'),('SOURCE',None)])
def test_estimates_ranges_absence_never_exact(metric,dim,etype,origin,value):
    o=observation(metric=metric,measurement_semantics=dim[1],entity_scope=dim[2],unit=dim[3],evidence_type=etype,origin=origin,value=value)
    row,b=configured(bundle([o],metrics=[dim],description_fields=[dim],search=[]))
    assert metric not in metrics(build(row,b))

@pytest.mark.parametrize('count,span',[ (1,'same'),(2,'same'),(2,'industry'),(2,'sector')])
def test_native_taxonomy_multilabel(count,span):
    from esg_pipeline.taxonomy import TaxonomyReference,assess_record
    from esg_pipeline.company_resolution import resolve_companies
    from esg_pipeline.company_snapshot import assemble
    from esg_pipeline.snapshot_policy import integrate
    from esg_pipeline.evidence_policy import build_snapshot
    from esg_pipeline.description_authorization import authorize_description_facts
    root=Path(__file__).resolve().parents[1]/'v6';ref=TaxonomyReference(root/'references/taxonomy_current_prod_20260930/taxonomy_reference_v1.csv')
    first=ref.rows[0]
    rest=next(r for r in ref.rows if r['subindustry']!=first['subindustry'] and (r['sector']!=first['sector'] if span=='sector' else r['sector']==first['sector'] and (r['industry']!=first['industry'] if span=='industry' else r['industry']==first['industry'])))
    links=[]
    for i,t in enumerate([first,rest][:count]):
        raw={'Sector':t['sector'],'Industry':t['industry'],'Subindustry':t['subindustry'],'INN':'0274051582','source_record_id':'S'+str(i),'CompanyName':'fixture','provider_status':'NOT_CHECKED'}
        links.append(assess_record(raw,ref,{}).output_row())
    companies,links,_=resolve_companies(links,json.loads((root/'policies/company_resolution_policy_v1.json').read_text()))
    rows=assemble(companies,links,[],[],[],2025,[]);b=bundle([],cohort=[companies[0]['company_candidate_id']],search=[])
    rows=integrate(rows,build_snapshot(b),b,{'artifact_id':'fixture','sha256':'a'*64})
    out=authorize_description_facts(rows[0]);assert len([x for x in out['facts'] if x['fact']['metric']=='subindustry'])==count

@pytest.mark.parametrize('case',['missing','unknown','conflicting_parent'])
def test_taxonomy_nonqualifying_native_selection(case):
    from esg_pipeline.taxonomy import TaxonomyReference,assess_record
    root=Path(__file__).resolve().parents[1]/'v6';ref=TaxonomyReference(root/'references/taxonomy_current_prod_20260930/taxonomy_reference_v1.csv');t=ref.rows[0]
    raw={'Sector':t['sector'],'Industry':t['industry'],'Subindustry':t['subindustry']}
    raw['Subindustry']='' if case=='missing' else 'NOT_IN_AUDITED_REFERENCE' if case=='unknown' else next(r['subindustry'] for r in ref.rows if r['sector']!=t['sector'])
    assert assess_record(raw,ref,{}).shadow_outcome=='FAIL'

def test_explicit_scope_never_activates_unknown_capability(native):
    ws,run,_,_=native;p=ws/'invalid_scope.json';p.write_text(json.dumps({'contract':'EXPLICIT_DESCRIPTION_SCOPE_V1','description_fields':[['employees','RANGE','GROUP','PERSONS']]}))
    with pytest.raises(ValueError,match='unsupported description scope'):append_policy_shadow(run,ws/'runtime',ws/'v6/database/registry.sql',description_scope_path=p)

def test_native_current_provenance_resolves(native):
    from esg_pipeline.provenance_audit import audit_workspace
    result=audit_workspace(native[0])
    assert result['broken_current_pointers']==0,[e for e in result['entries'] if e['status']=='BROKEN_POINTER'][:5]
