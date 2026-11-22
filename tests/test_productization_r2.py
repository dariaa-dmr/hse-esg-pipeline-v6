from pathlib import Path
import hashlib, importlib.util, socket, sqlite3, subprocess, sys, json
import pytest
from fastapi.testclient import TestClient
from test_productization_r1 import ws,populated
from esg_pipeline.productization import Orchestrator,register_import,checked_path,replay
from esg_pipeline.operations import exclusive_lock,reconcile,diagnostics
from esg_pipeline.control_read import Reader
from app.backend.main import create_app
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('launcher',ROOT/'scripts/start.py');launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)

def test_kernel_lock_rejects_competing_operator(tmp_path):
    p=tmp_path/'operator.lock'
    with exclusive_lock(p):
        with pytest.raises(RuntimeError,match='OPERATOR_BUSY'):
            with exclusive_lock(p):pass
    with exclusive_lock(p):pass

def test_crashed_operator_recovery_preserves_outputs_and_retry(ws):
    script="""import os,sys
from pathlib import Path
from esg_pipeline.productization import Orchestrator
from esg_pipeline.operations import exclusive_lock
root=Path(sys.argv[1])
with exclusive_lock(root/'runtime/operator.lock'):
 o=Orchestrator(root)
 def crash(paths,out,refs):
  (out/'partial').write_bytes(b'partial-not-reusable')
  os._exit(17)
 o.execute([{'name':'crash_fixture','handler':crash}],{})
"""
    r=subprocess.run([sys.executable,'-c',script,str(ws)])
    assert r.returncode==17
    reader=Reader(ws);run=reader.runs()[0];partial=next((ws/'runtime/runs').rglob('partial'));before=partial.read_bytes()
    assert diagnostics(ws)['incomplete_runs'][0]['run_id']==run['run_id']
    o=Orchestrator(ws)
    with pytest.raises(ValueError,match='PARENT_INCOMPLETE'):o.execute([],{},run['run_id'])
    with exclusive_lock(ws/'runtime/operator.lock'):reconcile(ws,run['run_id'],'process exited 17; synthetic crash')
    retried=o.execute([{'name':'retry','handler':lambda p,out,r:('SUCCEEDED',{})}],{},run['run_id']);o.close()
    assert reader.run(retried['run_id'])['parent_run_id']==run['run_id']
    assert reader.run(run['run_id'])['stages'][0]['status']=='FAILED'
    assert reader.run(run['run_id'])['quality_checks'][0]['check_name']=='R2_OPERATOR_RECOVERY'
    assert partial.read_bytes()==before and diagnostics(ws)['incomplete_runs']==[]
    with pytest.raises(ValueError,match='RUN_NOT_INCOMPLETE'):reconcile(ws,run['run_id'],'again')

@pytest.mark.parametrize('fault',['missing','tamper'])
def test_artifact_integrity_diagnostic_and_api(ws,fault):
    p=ws/'input';p.write_bytes(b'fixture');aid=register_import(ws,p,'RAW');o=Orchestrator(ws);q=checked_path(o.f,aid);o.close()
    if fault=='missing':q.unlink()
    else:q.chmod(0o644);q.write_bytes(b'tamper')
    d=diagnostics(ws);assert len(d['artifact_failures'])==1
    client=TestClient(create_app(ws));r=client.get('/api/artifacts/'+aid)
    assert r.status_code==200 and r.json()['hash_verified'] is False
    assert client.get('/api/artifacts/'+aid+'/content').status_code in {409,503}

def test_missing_registry_explicit_503(tmp_path):
    client=TestClient(create_app(tmp_path));assert client.get('/api/health').status_code==503
    assert client.get('/api/runs').status_code==503
    assert client.get('/api/diagnostics').json()['registry']['status']=='UNAVAILABLE'

def test_readonly_routes_and_diagnostics_do_not_mutate(populated):
    client=TestClient(create_app(populated));p=populated/'runtime/pipeline_registry.sqlite';before=hashlib.sha256(p.read_bytes()).hexdigest()
    assert client.get('/api/diagnostics').status_code==200
    assert hashlib.sha256(p.read_bytes()).hexdigest()==before
    assert all(not (getattr(r,'methods',set()) & {'POST','PUT','PATCH','DELETE'}) for r in client.app.routes)
    for route in ['budibase','releases','runs','diagnostics']:assert client.post('/api/'+route).status_code==405

def test_launcher_occupied_port(monkeypatch,tmp_path):
    monkeypatch.delenv('V6_WORKSPACE',raising=False)
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind(('127.0.0.1',8000));s.listen() # real listener; never swallow a fixture bind failure
        with pytest.raises(RuntimeError,match='PORT_OCCUPIED'):launcher.preflight(tmp_path)

def test_launcher_invalid_config(monkeypatch,tmp_path):
    monkeypatch.setenv('V6_WORKSPACE','/invalid/workspace')
    with pytest.raises(ValueError,match='INVALID_CONFIG'):launcher.preflight(tmp_path)

@pytest.mark.parametrize('name',['backend','frontend'])
def test_launcher_child_failure_not_hidden(name):
    class Dead:
        returncode=7
        def poll(self):return 7
    with pytest.raises(RuntimeError,match=name.upper()+'_EXITED'):launcher.wait_ready([(name,Dead())],.1)

def test_launcher_readiness_timeout(monkeypatch):
    def fail(*a,**k):raise OSError('unavailable')
    monkeypatch.setattr(launcher.urllib.request,'urlopen',fail)
    with pytest.raises(RuntimeError,match='READINESS_TIMEOUT'):launcher.wait_ready([],.01)

def test_review_propagation_and_error_trace(ws):
    o=Orchestrator(ws)
    r=o.execute([{'name':'review','handler':lambda p,out,r:('SUCCEEDED_WITH_REVIEW',{})},{'name':'ok','dependencies':['review'],'handler':lambda p,out,r:('SUCCEEDED',{})}],{})
    assert r['status']=='SUCCEEDED_WITH_REVIEW'
    def fail(*a):raise RuntimeError('meaningful failure cause')
    r=o.execute([{'name':'fail','handler':fail}],{})
    assert r['status']=='FAILED'
    assert 'meaningful failure cause' in next((ws/'runtime/runs'/r['run_id']).rglob('failure.txt')).read_text()
    o.close()

def test_launcher_readonly_registry(monkeypatch,tmp_path):
    monkeypatch.delenv('V6_WORKSPACE',raising=False)
    class Socket:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def settimeout(self,*a):pass
        def connect_ex(self,*a):return 111
    monkeypatch.setattr(launcher.socket,'socket',lambda:Socket())
    p=tmp_path/'runtime/pipeline_registry.sqlite';p.parent.mkdir();p.write_bytes(b'fixture');p.chmod(0o444)
    with pytest.raises(RuntimeError,match='REGISTRY_READ_ONLY'):launcher.preflight(tmp_path)

def test_synthetic_e2e_registered_snapshot_provenance(ws):
    from esg_pipeline.operational_exercise import exercise
    r=exercise(ws);reader=Reader(ws)
    assert r['synthetic_stages']==15 and r['external_network_attempts']==0
    assert r['deterministic_historical_bundles'] and r['historical_companies']==445
    company=reader.company('0274051582',r['authorization_run_id'])
    assert 'dimensions' in company['snapshot']['revenue']
    assert company['description_authorization'] is not None
    assert company['provenance'] and company['artifact']['artifact_type']=='SNAPSHOT_SNAPSHOT'
    assert reader.run(r['authorization_run_id'])['parent_run_id']==r['synthetic_run_id']
    assert reader.query('SELECT * FROM releases')==[]
    assert all(reader.artifact(a['artifact_id'])['hash_verified'] for a in reader.artifacts())
