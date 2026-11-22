import json,csv,hashlib,socket,zipfile
import pytest
from fastapi.testclient import TestClient
from test_productization_r1 import ws
from esg_pipeline import operator_service as op
from esg_pipeline.control_read import Reader
from esg_pipeline.operations import reconcile,exclusive_lock
from esg_pipeline.util import file_sha256
from app.backend.main import create_app

def test_training_geo_release_and_retry(ws):
    result=op.training(ws,shadow=True);rid=result['run_id'];r=Reader(ws)
    assert result['status']=='SUCCEEDED_WITH_REVIEW'
    rows={x['identity']['identifier_value']:x for x in r.snapshots(rid)}
    assert len(rows)==4 and '0123456789' in rows
    assert all(x['geography']['HEADQUARTERS']['status']=='UNKNOWN' for x in rows.values())
    assert len(rows['1234567890']['geography']['OPERATION']['facts'])==2
    assert rows['2345678901']['geography']['REGISTRATION']['status']=='UNKNOWN'
    assert rows['3456789012']['geography']['OPERATION']['status']=='UNKNOWN'
    assert any(x.get('review_source')=='NATIVE_GEO' for x in r.review(run_id=rid))
    assert op.quality(ws,rid)['status']=='REVIEW'
    hashes={a['artifact_id']:a['sha256'] for a in r.artifacts()}
    c=op.candidate(ws,rid,shadow=True);p=op.projection(ws,c['release_id'],shadow=True)
    assert c['sha256']==r.artifact(c['artifact_id'])['sha256']
    payload=json.loads(r.content(p['artifacts']['projection_inspection']))
    assert payload['planned_writes']==[] and payload['status']=='BLOCKED_NOT_AUTHORIZED'
    again=op.retry(ws,rid,shadow=True)
    assert r.run(again['run_id'])['parent_run_id']==rid
    def sha(run,role):return r.query('SELECT a.sha256 FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name=? AND o.output_role=?',(run,'10_verified_geo_evidence_completion_shadow',role))[0]['sha256']
    for role in ['completion_gate','completion_queue','verified_candidate_snapshot','spark_geo_evidence']:assert sha(rid,role)==sha(again['run_id'],role)
    assert all(r.artifact(a)['hash_verified'] and r.artifact(a)['sha256']==s for a,s in hashes.items())
    assert not r.query("SELECT * FROM registry_state WHERE key='CURRENT_RELEASE'")
    assert not (ws/'runtime/CURRENT_RELEASE.txt').exists()
    assert r.releases()[0]['status']=='CANDIDATE'

def test_failure_retry_uses_pinned_inputs(ws):
    with pytest.raises(RuntimeError,match='CONTROLLED_TRAINING_FAILURE'):op.training(ws,shadow=True,simulate_failure=True)
    r=Reader(ws);rid=r.runs()[0]['run_id'];old=r.run(rid)
    assert old['status']=='FAILED' and (ws/'runtime/runs'/rid/'operator_failure.txt').exists()
    (ws/'validation/operator_training/spark_training.zip').write_bytes(b'changed incoming')
    assert op.retry(ws,rid,shadow=True)['status']=='SUCCEEDED_WITH_REVIEW'
    after=r.run(rid);after.pop('children');old.pop('children');assert after==old

def test_wrong_identity_blocks_semantics(ws):
    d=ws/'validation/operator_training';bad=ws/'bad.zip'
    with zipfile.ZipFile(d/'spark_training.zip') as src,zipfile.ZipFile(bad,'w') as dst:
        for name in src.namelist():dst.writestr(name.replace('0123456789','9999999999'),src.read(name))
    result=op.run(ws,'geo-enrichment',bad,d/'cohort.csv',shadow=True,expected_count=4)
    assert result['status']=='FAILED' and set(result['stages'])=={'operator_preflight'}
    assert any('identity_mismatches' in role for role in result['artifacts'])

def test_shadow_and_identity_required(ws):
    with pytest.raises(ValueError,match='SHADOW_REQUIRED'):op.run(ws,'cohort-shadow',ws/'absent')
    p=ws/'bad.csv';p.write_text('inn\n123456789\n')
    with pytest.raises(ValueError,match='INVALID_INN_NO_PADDING'):op.cohort_rows(p)
    p.write_text('inn\n0123456789\n0123456789\n')
    with pytest.raises(ValueError,match='DUPLICATE'):op.cohort_rows(p)
    assert len(op.cohort_rows(p,1,True)[0])==2

def test_reconcile_retry_and_lock(ws):
    with pytest.raises(RuntimeError):op.training(ws,shadow=True,simulate_failure=True)
    r=Reader(ws);rid=r.runs()[0]['run_id'];f=op.foundation(ws)
    try:f.set_run_status(rid,'RUNNING')
    finally:f.registry.close()
    with pytest.raises(ValueError,match='RECONCILE'):op.retry(ws,rid,shadow=True)
    with exclusive_lock(ws/'runtime/operator.lock'):
        with pytest.raises(RuntimeError,match='OPERATOR_BUSY'):
            with exclusive_lock(ws/'runtime/operator.lock'):pass
        reconcile(ws,rid,'Synthetic abandoned-run exercise')
    assert op.retry(ws,rid,shadow=True)['status']=='SUCCEEDED_WITH_REVIEW'
    assert r.run(rid)['quality_checks'][-1]['check_name']=='R2_OPERATOR_RECOVERY'

def test_corruption_blocks_projection(ws):
    rid=op.training(ws,shadow=True)['run_id'];c=op.candidate(ws,rid,shadow=True);r=Reader(ws)
    p=r.path(r.snapshot_ref(rid));p.chmod(0o644);p.write_bytes(b'corrupt')
    assert op.quality(ws,rid)['status']=='FAIL'
    with pytest.raises(ValueError,match='QG_FAILED'):op.candidate(ws,rid,shadow=True)
    with pytest.raises(ValueError,match='QG_FAILED'):op.projection(ws,c['release_id'],shadow=True)

def test_general_csv_local_catalog_retry(ws):
    raw=ws/'v6/examples/rfsd/synthetic.csv';meta=json.loads((ws/'v6/examples/rfsd/synthetic_metadata.json').read_text())
    cat=ws/'catalog.json';cat.write_text(json.dumps(dict(contract='RFSD_CATALOG_V1',partitions=[dict(path=str(raw),format='csv',sha256=file_sha256(raw),metadata=meta)])))
    result=op.run(ws,'cohort-shadow',ws/'validation/operator_training/cohort.csv',shadow=True,expected_count=4,sources={'rfsd_catalog':cat})
    assert result['status']=='SUCCEEDED_WITH_REVIEW'
    cat.write_text('{}');assert op.retry(ws,result['run_id'],shadow=True)['status']=='SUCCEEDED_WITH_REVIEW'

def test_future_import_opaque(ws):
    p=ws/'future.zip';p.write_bytes(b'not a zip; do not parse');before=Reader(ws).runs();a=op.register_future(ws,p,'synthetic test')
    assert a['sha256']==hashlib.sha256(p.read_bytes()).hexdigest()
    assert Reader(ws).runs()==before and not a['semantic_processing']

def test_readonly_api(ws):
    rid=op.training(ws,shadow=True)['run_id'];c=op.candidate(ws,rid,shadow=True);op.projection(ws,c['release_id'],shadow=True)
    client=TestClient(create_app(ws))
    assert client.get('/api/companies',params={'run_id':rid}).json()['total']==4
    assert client.get('/api/review',params={'run_id':rid}).json()['total']>0
    assert client.get('/api/releases').json()['items'][0]['artifacts'][0]['hash_verified']
    assert client.get('/api/budibase').json()['inspection_packages'][0]['payload']['planned_writes']==[]
    assert client.post('/api/releases').status_code==405
    assert client.get('/api/dashboard').json()['operator_runs'][0]['run_id']==rid

def test_wrapper_preserves_failed_status(ws):
    f=op.foundation(ws)
    try:
        rid=f.create_run(code_version='fixture',config_hash='x');f.set_run_status(rid,'FAILED')
        op.stage(f,rid,'fixture',{},lambda p,out,i:('SUCCEEDED',{'test':op._json(out,'test',{})}))
        assert Reader(ws).run(rid)['status']=='FAILED'
    finally:f.registry.close()

def test_swallowed_network_attempt_fails():
    with pytest.raises(RuntimeError,match='NETWORK_ATTEMPT'):
        with op.offline():
            try:socket.create_connection(('never-contact.example',443))
            except RuntimeError:pass

def test_duplicate_source_rows_preserved(ws):
    source=ws/'validation/operator_training/cohort.csv';rows=list(csv.DictReader(source.open()));p=ws/'multi.csv'
    with p.open('w',newline='') as h:
        w=csv.DictWriter(h,fieldnames=op.HEADER);w.writeheader();w.writerows(rows+[rows[0]])
    assert op.preflight(ws,'cohort-shadow',p,shadow=True,expected_count=4)['status']=='SUCCEEDED'
