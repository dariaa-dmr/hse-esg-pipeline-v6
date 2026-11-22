import json
from pathlib import Path
import pytest
from test_description_snapshot import fixture, registered, Backend, BASE
from esg_pipeline.description_stage import append_descriptions
from esg_pipeline.foundation import Foundation


def test_builder_owns_policy_index():
    row,builder,policy,bundle=fixture()
    expected=builder.build(row)
    policy['companies'][0]['metrics'][0]['description']['authorized']=False
    policy['companies'][0]['metrics'][0]['latest_verified']['value']='999999'
    bundle['observations'].clear()
    assert builder.build(row)==expected


def test_builder_does_not_read_files_or_sources(monkeypatch):
    row,builder,_,_=fixture()
    def denied(*args,**kwargs):raise AssertionError('input builder must not perform IO')
    monkeypatch.setattr('builtins.open',denied)
    monkeypatch.setattr(Path,'open',denied)
    monkeypatch.setattr('socket.socket',denied)
    assert builder.build(row)['status']=='READY'


def pin_info(runtime):
    f=Foundation(runtime,BASE/'database/registry.sql')
    art=f.registry.query_one("SELECT a.* FROM artifacts a WHERE a.artifact_type='SNAPSHOT_SNAPSHOT'")
    return f,dict(art)


def test_pin_preserves_snapshot_when_new_attempt_exists(tmp_path):
    runtime,run,path=registered(tmp_path); f,art=pin_info(runtime)
    new=f.start_stage(run,'company_snapshot_candidate',code_version='test',config_hash='new')
    f.fail_stage(new,'fixture newer failed attempt'); f.set_run_status(run,'SUCCEEDED_WITH_REVIEW');f.registry.close()
    # An unpinned call fails closed, rather than silently using an older snapshot.
    with pytest.raises(ValueError,match='selected snapshot'):
        append_descriptions(run,runtime,BASE/'database/registry.sql',client=Backend())
    result=append_descriptions(run,runtime,BASE/'database/registry.sql',client=Backend(),snapshot_artifact_id=art['artifact_id'])
    inp=json.loads(Path(result['outputs']['input_bundles']).read_text())
    out=json.loads(Path(result['outputs']['artifacts']).read_text())
    assert inp['snapshot_artifact']==out['snapshot_artifact']==dict(artifact_id=art['artifact_id'],sha256=art['sha256'])
    f=Foundation(runtime,BASE/'database/registry.sql')
    assert f.registry.query_one('SELECT 1 FROM stage_inputs WHERE stage_run_id=? AND artifact_id=?',(result['stage_run_id'],art['artifact_id']))
    f.registry.close()


@pytest.mark.parametrize('kind',['missing','wrong_role','wrong_run','failed','tampered'])
def test_invalid_pin_never_falls_back_or_calls_model(tmp_path,kind):
    runtime,run,path=registered(tmp_path);f,art=pin_info(runtime);aid=art['artifact_id']
    if kind=='missing':aid='ART_MISSING'
    if kind=='wrong_role':aid=f.registry.query_one("SELECT artifact_id FROM artifacts WHERE artifact_type='EVIDENCE_POLICY_POLICY_SNAPSHOT'")['artifact_id']
    if kind=='wrong_run':
        run=f.create_run(code_version='other',config_hash='x');f.set_run_status(run,'SUCCEEDED')
    if kind=='failed':f.fail_stage(art['created_by_stage_run_id'],'fixture failure')
    if kind=='tampered':path.write_text(path.read_text()+' ')
    f.registry.close();backend=Backend()
    with pytest.raises(ValueError):append_descriptions(run,runtime,BASE/'database/registry.sql',client=backend,snapshot_artifact_id=aid)
    assert not backend.calls
