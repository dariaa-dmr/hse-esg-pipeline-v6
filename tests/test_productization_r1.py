from pathlib import Path
import csv,hashlib,json,shutil,zipfile
import pytest
from fastapi.testclient import TestClient
from esg_pipeline.productization import initialize,verify_baseline,freeze_file,Orchestrator,register_import,replay,checked_path,canonical
from esg_pipeline.bulk_intake import audit,read_cohort,members,run_intake
from esg_pipeline.control_read import Reader
from app.backend.main import create_app
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def ws(tmp_path):
    for name in ['v6','validation']:
        shutil.copytree(ROOT/name,tmp_path/name,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
    for name in ['CURRENT_BASELINE.json','V2_SHA256SUMS.json']:shutil.copy2(ROOT/name,tmp_path/name)
    base=json.loads((ROOT/'CURRENT_BASELINE.json').read_text());p=Path('data/immutable/checkpoints')/base['baseline_package'];(tmp_path/p.parent).mkdir(parents=True);shutil.copy2(ROOT/p,tmp_path/p)
    initialize(tmp_path);return tmp_path

def cohort(p,inns):
    p.write_text('inn\n'+'\n'.join(inns)+'\n');return p

def xml(inn,method):
    tag='ShortName' if method=='CompanyStructure' else 'ShortNameRus'
    return f'<Response><Data><Report><INN>{inn}</INN><{tag}>Fixture</{tag}></Report></Data></Response>'.encode()

def delivery(p,inn='0278202401'):
    p.mkdir();(p/f'{inn}.xml').write_bytes(xml(inn,'CompanyStructure'));(p/f'extendedReport_{inn}.xml').write_bytes(xml(inn,'ExtendedReport'));return p

def test_baseline_hash_and_init_idempotent(ws):
    assert verify_baseline(ws)['files_verified']==256
    assert initialize(ws)==initialize(ws)
    assert (ws/'runtime/pipeline_registry.sqlite').exists()

@pytest.mark.parametrize('target',['v6/src/esg_pipeline/snapshot_policy.py','v6/policies/geo_source_registry_v2.json','data/immutable/checkpoints/Description_Authorization_Policy_v2.zip'])
def test_baseline_tamper_blocks(ws,target):
    # Fault injection modifies only the temporary copy, including read-only archive mode.
    (ws/target).chmod(0o644)
    with (ws/target).open('ab') as f:f.write(b'changed')
    with pytest.raises(ValueError):verify_baseline(ws)

def test_immutable_exclusive_copy(tmp_path):
    a=tmp_path/'a';a.write_bytes(b'raw');b=freeze_file(a,tmp_path/'b')
    with pytest.raises(FileExistsError):freeze_file(a,b)
    assert b.read_bytes()==b'raw'

def test_artifact_mutation_detected(ws):
    p=ws/'raw';p.write_bytes(b'raw');aid=register_import(ws,p,'RAW');o=Orchestrator(ws)
    registered=checked_path(o.f,aid);registered.chmod(0o644);registered.write_bytes(b'tamper')
    with pytest.raises(ValueError):checked_path(o.f,aid)
    o.close()

def test_failed_dependency_and_retry_history(ws):
    o=Orchestrator(ws);called=[]
    def fail(paths,out,refs):raise ValueError('fixture failure')
    def ok(paths,out,refs):called.append(True);p=out/'x';p.write_bytes(b'ok');return 'SUCCEEDED',{'x':p}
    first=o.execute([{'name':'a','handler':fail},{'name':'b','handler':ok,'dependencies':['a']}],{})
    assert first['stages']=={'a':'FAILED','b':'SKIPPED'} and called==[]
    second=o.execute([{'name':'a','handler':ok}],{},first['run_id'])
    assert second['run_id']!=first['run_id']
    assert o.f.registry.query_one('SELECT status FROM pipeline_runs WHERE run_id=?',(first['run_id'],))['status']=='FAILED'
    assert o.f.registry.query_one('SELECT parent_run_id FROM pipeline_runs WHERE run_id=?',(second['run_id'],))['parent_run_id']==first['run_id']
    o.close()

@pytest.mark.parametrize('status',['SUCCEEDED','SUCCEEDED_WITH_REVIEW','WAITING_INPUT','FAILED'])
def test_dependency_status_semantics(ws,status):
    o=Orchestrator(ws);called=[]
    def first(p,out,r):return status,{}
    def next_(p,out,r):called.append(True);return 'SUCCEEDED',{}
    o.execute([{'name':'a','handler':first},{'name':'b','dependencies':['a'],'handler':next_}],{})
    assert bool(called)==(status in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'});o.close()

def test_artifact_refs_flow_and_deterministic_rerun(ws):
    o=Orchestrator(ws)
    def a(paths,out,refs):p=out/'value';p.write_bytes(b'fixture');return 'SUCCEEDED',{'value':p}
    def b(paths,out,refs):assert paths['value'].read_bytes()==b'fixture';assert refs['value'].startswith('ART_');return 'SUCCEEDED',{}
    steps=[{'name':'a','handler':a},{'name':'b','dependencies':['a'],'inputs':['value'],'handler':b}]
    r1=o.execute(steps,{});r2=o.execute(steps,{},r1['run_id'])
    assert r1['artifacts']['value']!=r2['artifacts']['value']
    assert checked_path(o.f,r1['artifacts']['value']).read_bytes()==checked_path(o.f,r2['artifacts']['value']).read_bytes();o.close()

def test_invalid_dag_rejected(ws):
    o=Orchestrator(ws)
    with pytest.raises(ValueError):o.execute([{'name':'a','dependencies':['missing']}],{})
    assert not o.f.registry.query_all('SELECT * FROM pipeline_runs');o.close()

def test_intake_pair_leading_zero_and_deterministic(tmp_path):
    source=delivery(tmp_path/'raw');c=cohort(tmp_path/'cohort.csv',['0278202401'])
    a=audit(source,c,tmp_path/'a',1);b=audit(source,c,tmp_path/'b',1)
    assert a==b and a['status']=='PASS' and a['observed_leading_zero_inn']==1
    assert a['complete_method_pairs']==1
    for p in (tmp_path/'a').iterdir():assert p.read_bytes()==(tmp_path/'b'/p.name).read_bytes()

@pytest.mark.parametrize('fault,metric',[('missing','missing_companies'),('duplicate','duplicate_files'),('malformed','malformed_files'),('mismatch','identity_mismatches'),('root','unexpected_structure'),('extra','extra_companies')])
def test_intake_faults(tmp_path,fault,metric):
    source=delivery(tmp_path/'raw');c=cohort(tmp_path/'cohort.csv',['0278202401'])
    if fault=='missing':c=cohort(c,['0278202401','1234567890'])
    if fault=='duplicate':shutil.copy2(source/'0278202401.xml',source/'copy.xml')
    if fault=='malformed':(source/'bad.xml').write_text('<')
    if fault=='mismatch':(source/'1234567890.xml').write_bytes(xml('0278202401','CompanyStructure'))
    if fault=='root':(source/'bad.xml').write_text('<Wrong/>')
    if fault=='extra':(source/'extra.xml').write_bytes(xml('1234567890','CompanyStructure'))
    r=audit(source,c,tmp_path/'out',2 if fault=='missing' else 1)
    assert r[metric]>0 and r['status']=='FAIL'

def test_missing_method_not_complete(tmp_path):
    source=delivery(tmp_path/'raw');(source/'extendedReport_0278202401.xml').unlink()
    r=audit(source,cohort(tmp_path/'cohort.csv',['0278202401']),tmp_path/'out',1)
    assert r['missing_companies']==0 and r['complete_method_pairs']==0 and r['status']=='FAIL'

@pytest.mark.parametrize('inns',[['278202401'],['0278202401','0278202401'],['2.78202401E8']])
def test_invalid_expected_cohort_not_repaired(tmp_path,inns):
    with pytest.raises(ValueError):read_cohort(cohort(tmp_path/'c.csv',inns),len(inns))

@pytest.mark.parametrize('name',['../escape.xml','/absolute.xml','a\\evil.xml'])
def test_archive_unsafe_paths_rejected(tmp_path,name):
    p=tmp_path/'raw.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr(name,b'raw')
    with pytest.raises(ValueError):list(members(p))

def test_intake_registered_chain_and_failed_gate(ws):
    d=delivery(ws/'source');c=cohort(ws/'cohort.csv',['0278202401'])
    first=run_intake(ws,d,c,expected_count=1);assert first['status']=='SUCCEEDED'
    (d/'bad.xml').write_text('<bad')
    second=run_intake(ws,d,c,expected_count=1,parent=first['run_id']);assert second['stages']['bulk_readiness']=='SKIPPED'
    assert Reader(ws).run(first['run_id'])['status']=='SUCCEEDED'

@pytest.fixture
def populated(ws):replay(ws);return ws

@pytest.mark.parametrize('endpoint',['health','dashboard','runs','companies','review','artifacts','releases','budibase'])
def test_api_read_endpoints(populated,endpoint):
    client=TestClient(create_app(populated));assert client.get('/api/'+endpoint).status_code==200

def test_company_provenance_and_filters(populated):
    reader=Reader(populated);inn=reader.companies()[0]['inn'];r=reader.company(inn)
    assert r['provenance'] and r['description_authorization']['facts']==[]
    assert any('policy_version' in p['pointer'] for p in r['provenance'])
    assert reader.review(status='DENY',category='identity')
    assert reader.review(reason='DOES_NOT_EXIST')==[]
    client=TestClient(create_app(populated));assert client.get('/api/companies/'+inn).status_code==200
    assert client.get('/api/companies/0000000000').status_code==404
    assert client.get('/api/companies?limit=999999').status_code==422
    assert client.post('/api/budibase',json={}).status_code==405

def test_api_does_not_mutate_registry(populated):
    p=populated/'runtime/pipeline_registry.sqlite';before=hashlib.sha256(p.read_bytes()).hexdigest()
    client=TestClient(create_app(populated))
    for path in ['dashboard','runs','artifacts','companies','review','releases','budibase']:client.get('/api/'+path)
    assert hashlib.sha256(p.read_bytes()).hexdigest()==before

def test_replay_history_no_generation_and_exact_bytes(populated):
    reader=Reader(populated);first=reader.runs()[0];a=reader.authorizations()
    second=replay(populated,first['run_id']);assert len(reader.runs())==2
    assert canonical(a)==canonical(reader.authorizations(second['run_id']))
    assert all(not x['facts'] for x in a) and len(a)==445
    assert reader.query('SELECT * FROM releases')==[]

def test_existing_phase11_chain_reused(ws):
    from esg_pipeline.productization import run_existing_shadow
    p=ws/'fixture.csv'
    p.write_text('Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\nАгропродовольственный сектор,Сельское хозяйство,Птицеводство и яичное производство,Test,ООО Тест,1234567890,Вологодская область,,,D,,fixture\n')
    result=run_existing_shadow(ws,p)
    reader=Reader(ws);run=reader.run(result['run_id'])
    assert len(run['stages'])==12
    assert run['stages'][-1]['stage_name']=='11_geo_approval_shadow'
    assert all(s['status'] in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'} for s in run['stages'])
    assert reader.query('SELECT * FROM releases')==[]
