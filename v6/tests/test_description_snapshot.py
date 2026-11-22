import json
from copy import deepcopy
from types import SimpleNamespace
from pathlib import Path
import pytest
from test_evidence_policy import observation, reported, bundle, D, E
from test_snapshot_policy_integration import cards
from esg_pipeline.evidence_policy import build_snapshot
from esg_pipeline.snapshot_policy import integrate
from esg_pipeline.description_builder import DescriptionInputBuilder, snapshot_digest
from esg_pipeline.description_generator import generate_description, prompts, validate_description
from esg_pipeline.description_stage import append_descriptions
from esg_pipeline.rfsd import digest
from esg_pipeline.foundation import Foundation
from esg_pipeline.util import file_sha256

REF = dict(artifact_id='POLICY', sha256='a'*64)
SREF = dict(artifact_id='SNAPSHOT', sha256='b'*64)
BASE = Path(__file__).resolve().parents[1]


def fixture(b=None):
    b = bundle([observation()]) if b is None else b
    p = build_snapshot(b); rows = cards()
    rows[0]['input_artifacts'] = [dict(REF, artifact_type='EVIDENCE_POLICY_POLICY_SNAPSHOT')]
    rows = integrate(rows, p, b, REF)
    return rows[0], DescriptionInputBuilder(p, b, SREF, REF), p, b


class Backend:
    cfg = SimpleNamespace(model_uri='gpt://fixture/yandexgpt-lite/test', temperature=0.2, max_tokens=900)
    def __init__(self): self.calls = []
    def complete(self, system, user):
        self.calls.append((system, user)); facts = json.loads(user)['facts']; sentences = []
        for f in facts:
            text = (f"Выручка за {f['reference_period']} год составила {f['value']} рублей." if f['metric']=='revenue' else
                    f"Средняя численность за {f['reference_period']} год составила {f['value']} человек.")
            sentences.append(dict(text=text, fact_ids=[f['fact_id']]))
        return json.dumps(dict(sentences=sentences), ensure_ascii=False)


def test_deterministic_whitelist_and_no_mutation():
    row, builder, p, b = fixture(bundle([observation(), reported()]))
    row['description']['text'] = 'SECRET_OLD_DESCRIPTION';row['identity']['name'] = 'SECRET_NAME'
    row['snapshot_row_id'] = snapshot_digest(row)
    before = deepcopy(row); a = builder.build(row); c = builder.build(row)
    assert a == c and row == before
    assert len(a['facts']) == 1
    system, user = prompts(a)
    assert 'SECRET' not in user and 'SOURCE_REPORTED' not in user and '120' not in user
    assert a['facts'][0]['provenance']['observation_ids'] == ['S1']
    a['facts'][0]['fact']['value'] = '999'
    assert builder.build(row) == c
    with pytest.raises(ValueError): prompts(a)


@pytest.mark.parametrize('b', [bundle([]), bundle([reported()]), bundle([observation(quality_status='REVIEW')]),
    bundle([observation()], description_fields=[]), bundle([observation(),observation('S2',value='999')])])
def test_fail_closed_no_network(b):
    row, builder, _, _ = fixture(b); inp = builder.build(row); backend = Backend()
    result = generate_description(inp, backend)
    assert not inp['facts'] and result['status']=='BLOCKED_NO_AUTHORIZED_FACTS' and not backend.calls


def test_independent_periods_zero_and_historical():
    e = observation('E',metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],evidence_type='SPARK_EMPLOYEE_OBSERVATION',reference_year=2023,value='0')
    row, builder, _, _ = fixture(bundle([observation(reference_year=2024),reported(),e], metrics=[D,E], description_fields=[D,E]))
    inp = builder.build(row)
    assert [(x['fact']['metric'],x['fact']['value'],x['fact']['reference_period']) for x in inp['facts']] == [('revenue','100',2024),('employees','0',2023)]
    result = generate_description(inp, Backend())
    assert result['status']=='NEEDS_REVIEW' and not result['approved']
    assert result['description_artifact_id']=='DESC_'+digest({k:v for k,v in result.items() if k!='description_artifact_id'})
    assert result['input_bundle_id']==inp['input_bundle_id']


@pytest.mark.parametrize('mutation', ['row_hash','permission','decision','assessment','canonical'])
def test_tamper_refused(mutation):
    row, builder, _, _ = fixture(); m = row['revenue']['dimensions'][0]
    if mutation=='row_hash': row['target_year']=2000
    if mutation=='permission': m['description']['authorized']=False
    if mutation=='decision': m['decisions'][0]['result']['value']='999'
    if mutation=='assessment': m['assessments'][0]['assessment']['value']='999'
    if mutation=='canonical': m['canonical_fact']['value']='999'
    if mutation!='row_hash':row['snapshot_row_id']=snapshot_digest(row)
    with pytest.raises(ValueError): builder.build(row)


def test_policy_reproduction_and_scope():
    row, builder, p, b=fixture(); p['companies'][0]['metrics'][0]['description']['authorized']=False
    with pytest.raises(ValueError): DescriptionInputBuilder(p,b,SREF,REF)
    row['company_candidate_id']='outsider';row['snapshot_row_id']=snapshot_digest(row)
    with pytest.raises(ValueError): builder.build(row)


@pytest.mark.parametrize('kind',['number','period','unknown_fact','empty','invented_words','advertising','malformed'])
def test_validator_does_not_approve_untrusted_prose(kind):
    row,builder,_,_=fixture();inp=builder.build(row); backend=Backend();sys,user=prompts(inp)
    reply=backend.complete(sys,user)
    if kind=='number':reply=reply.replace('100 рублей','999 рублей')
    if kind=='period':reply=reply.replace('2025 год','2026 год')
    if kind=='unknown_fact':reply=reply.replace(inp['facts'][0]['fact']['fact_id'],'UNKNOWN')
    if kind=='empty':reply='{"sentences":[]}'
    if kind=='invented_words':reply=reply.replace('Выручка','Экспортная выручка')
    if kind=='advertising':reply=reply.replace('Выручка','Уникальный лидер: выручка')
    if kind=='malformed':reply='free text'
    v=validate_description(reply,inp)
    assert not v['approved']
    assert v['status']=='REJECTED'


def test_backend_missing_or_failed_no_fallback():
    row,builder,_,_=fixture();inp=builder.build(row)
    assert generate_description(inp)['status']=='BLOCKED_BACKEND_UNAVAILABLE'
    backend=Backend();backend.complete=lambda *_: ''
    assert generate_description(inp,backend)['status']=='GENERATION_FAILED'


def registered(tmp_path):
    runtime=tmp_path/'runtime'; f=Foundation(runtime,BASE/'database/registry.sql')
    run=f.create_run(code_version='test',config_hash='x');b=bundle([observation()],run_id=run);p=build_snapshot(b)
    ps=f.start_stage(run,'evidence_policy_v1_1_shadow',code_version='test',config_hash='x')
    refs={}
    for role,data in [('policy_snapshot',p),('input_bundle',b)]:
        path=f.stage_dir(ps)/'outputs'/(role+'.json');path.write_text(json.dumps(data))
        aid=f.register_existing_artifact(path,'EVIDENCE_POLICY_'+role.upper(),stage_run_id=ps);f.attach_output(ps,aid,role)
        refs[role]=dict(artifact_id=aid,sha256=file_sha256(path))
    f.finish_stage(ps,'SUCCEEDED');rows=cards();rows[0]['input_artifacts']=[dict(refs['policy_snapshot'],artifact_type='EVIDENCE_POLICY_POLICY_SNAPSHOT')]
    rows=integrate(rows,p,b,refs['policy_snapshot'])
    ss=f.start_stage(run,'company_snapshot_candidate',code_version='test',config_hash='x')
    f.attach_input(ss,refs['policy_snapshot']['artifact_id'],'upstream')
    path=f.stage_dir(ss)/'outputs/snapshot.jsonl';path.write_text(json.dumps(rows[0])+'\n')
    aid=f.register_existing_artifact(path,'SNAPSHOT_SNAPSHOT',stage_run_id=ss);f.attach_output(ss,aid,'snapshot')
    f.finish_stage(ss,'SUCCEEDED_WITH_REVIEW');f.set_run_status(run,'SUCCEEDED_WITH_REVIEW');f.registry.close()
    return runtime,run,path


def test_registered_stage_lineage_repeat_and_no_release(tmp_path):
    runtime,run,path=registered(tmp_path); before=path.read_bytes();backend=Backend()
    a=append_descriptions(run,runtime,BASE/'database/registry.sql',client=backend)
    b=append_descriptions(run,runtime,BASE/'database/registry.sql',client=backend)
    assert path.read_bytes()==before
    assert Path(a['outputs']['input_bundles']).read_bytes()==Path(b['outputs']['input_bundles']).read_bytes()
    assert Path(a['outputs']['artifacts']).read_bytes()==Path(b['outputs']['artifacts']).read_bytes()
    assert a['summary']['statuses']=={'NEEDS_REVIEW':1}
    f=Foundation(runtime,BASE/'database/registry.sql')
    assert f.registry.query_one('SELECT COUNT(*) n FROM releases')['n']==0
    assert f.registry.query_one('SELECT COUNT(*) n FROM stage_inputs WHERE stage_run_id=?',(a['stage_run_id'],))['n']==3
    links=json.loads(Path(a['outputs']['bundle_links']).read_text())
    assert f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(links['input_bundle_artifact']['artifact_id'],))
    f.registry.close()


def test_bad_registered_snapshot_blocks_before_network(tmp_path):
    runtime,run,path=registered(tmp_path);path.write_text(path.read_text()+' ');backend=Backend()
    with pytest.raises(ValueError,match='hash'):append_descriptions(run,runtime,BASE/'database/registry.sql',client=backend)
    assert not backend.calls


def test_existing_yandex_transport_used(monkeypatch):
    from esg_pipeline.legacy_description.yandexgpt_client import YandexGPTClient,YandexGPTConfig
    client=YandexGPTClient(YandexGPTConfig(token='fixture',folder_id='fixture',model_uri='gpt://fixture/yandexgpt-lite/test',retries=1,request_delay_sec=0,retry_delay_sec=0))
    row,builder,_,_=fixture();inp=builder.build(row);requests=[]
    def post(url,**kw):
        requests.append((url,kw));body=kw['json'];backend=Backend();answer=backend.complete(body['messages'][0]['text'],body['messages'][1]['text'])
        return SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:{'result':{'alternatives':[{'message':{'text':answer}}]}})
    monkeypatch.setattr(client.session,'post',post)
    result=generate_description(inp,client)
    assert result['model']['backend']=='YANDEX' and len(requests)==1 and result['status']=='NEEDS_REVIEW'
    assert requests[0][1]['json']['modelUri']==client.cfg.model_uri
    assert 'fixture' not in json.dumps(inp)
