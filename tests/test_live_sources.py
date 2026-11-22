"""Offline contracts: fake transport only, networking forbidden."""
import csv,json,socket,zipfile
from pathlib import Path
import pytest
from test_productization_r1 import ws
from esg_pipeline.live_providers import ProviderStore,ProviderError,CachedYandex,KEYS
from esg_pipeline import live_workflow as live
from esg_pipeline.control_read import Reader
from esg_pipeline.util import file_sha256
from hse_v6_secrets.vault import SecretVault,ENV_MASTER
from hse_v6_secrets.errors import SecretVaultError
VALUES={k:'TEST_SECRET_'+k for keys in KEYS.values() for k in keys}
@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*a,**kw):raise AssertionError('NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket.socket,'connect',deny)
def fake(provider,payload,headers):
    if provider=='dadata':value=dict(suggestions=[dict(value='Fixture',data=dict(inn=payload['query'],name=dict(short_with_opf='Fixture',full_with_opf='Fixture'),state=dict(status='ACTIVE')))])
    else:
        facts=json.loads(payload['messages'][1]['text'])['facts'];response=dict(sentences=[dict(text=f['realization_options'][0],fact_ids=[f['fact_id']]) for f in facts]);value=dict(result=dict(alternatives=[dict(message=dict(text=json.dumps(response,ensure_ascii=False)))]))
    return 200,json.dumps(value,ensure_ascii=False).encode()
def store(ws,transport=fake,**kw):return ProviderStore(ws,VALUES,transport=transport,sleep=lambda _:None,**kw)
def cohort(ws):p=ws/'inn.csv';p.write_text('INN\n0123456789\n');return p

def test_vault_encrypted_wrong_missing_master(ws,monkeypatch):
    path=ws/'runtime/secrets_vault.enc';vault=SecretVault(path)
    with pytest.raises(SecretVaultError,match='not found'):vault.get('dadata.api_key')
    monkeypatch.setenv(ENV_MASTER,'fixture-master');SecretVault.init(path);vault.set('dadata.api_key',VALUES['dadata.api_key']);assert vault.get('dadata.api_key')==VALUES['dadata.api_key'];assert VALUES['dadata.api_key'] not in path.read_text()
    monkeypatch.setenv(ENV_MASTER,'wrong')
    with pytest.raises(SecretVaultError) as e:vault.get('dadata.api_key')
    assert e.value.code=='SECRET_VAULT_DECRYPT_FAILED'
    monkeypatch.delenv(ENV_MASTER)
    with pytest.raises(SecretVaultError) as e:vault.get('dadata.api_key')
    assert e.value.code=='SECRET_MASTER_KEY_MISSING'

def test_dadata_contract_raw_and_cache(ws):
    calls=[]
    def transport(p,data,headers):
        calls.append(data);assert headers['Authorization']=='Token '+VALUES['dadata.api_key'];return fake(p,data,headers)
    s=store(ws,transport);a=s.dadata('0123456789');assert s.dadata('0123456789')==a
    assert calls==[dict(query='0123456789',branch_type='MAIN',count=1)];assert s.counts['dadata']['cached']==1
    raw=[Reader(ws).content(a) for a in s.refs];assert fake('dadata',calls[0],{})[1] in raw
    assert not any(secret.encode() in data for secret in VALUES.values() for data in raw)
@pytest.mark.parametrize('status,count',[(401,1),(429,3),(500,3),(302,1)])
def test_http_fail_closed_bounded(ws,status,count):
    s=store(ws,lambda *a:(status,b'error'))
    with pytest.raises(ProviderError):s.dadata('0123456789')
    assert s.counts['dadata']['requested']==count and s.counts['dadata']['failed']==1
@pytest.mark.parametrize('raw',[b'{',b'{}',b'{"suggestions":[{"data":{"inn":"9999999999","name":{},"state":{}}}]}'])
def test_malformed_response_preserved_not_cached(ws,raw):
    s=store(ws,lambda *a:(200,raw))
    with pytest.raises(ProviderError,match='MALFORMED_RESPONSE'):s.dadata('0123456789')
    assert raw in [Reader(ws).content(a) for a in s.refs];assert not list((ws/'runtime/provider_cache').rglob('success.json'))
def test_timeout_ambiguous_yandex_not_repeated(ws):
    def timeout(*a):raise ProviderError('TIMEOUT',True)
    s=store(ws,timeout)
    with pytest.raises(ProviderError):s.dadata('0123456789')
    assert s.counts['dadata']['requested']==3
    with pytest.raises(ProviderError):s.request('yandexgpt',{'x':1},lambda _:None)
    with pytest.raises(ProviderError,match='UNKNOWN_PREVIOUS_REQUEST_OUTCOME'):s.request('yandexgpt',{'x':1},lambda _:None)
    assert s.counts['yandexgpt']['requested']==1

def test_secret_echo_blocked(ws):
    raw=VALUES['dadata.api_key'].encode();s=store(ws,lambda *a:(200,raw))
    with pytest.raises(ProviderError,match='SECRET_ECHO_BLOCKED'):s.dadata('0123456789')
    assert all(raw not in Reader(ws).content(a) for a in s.refs)

def test_yandex_authorized_only_validator_cache(ws):
    from test_description_authorization import configured,build
    from esg_pipeline.description_generator import generate_description,prompts
    row,builder=configured();bundle=build(row,builder);seen=[]
    def transport(p,payload,headers):
        assert p=='yandexgpt';assert payload['completionOptions']['stream'] is False
        document=json.loads(payload['messages'][1]['text']);seen.extend(document['facts']);assert set(document)=={'facts'}
        return fake(p,payload,headers)
    s=store(ws,transport);first=generate_description(bundle,CachedYandex(s));second=generate_description(bundle,CachedYandex(s))
    assert first==second and first['status']=='NEEDS_REVIEW' and not first['approved'];assert s.counts['yandexgpt']['requested']==1 and s.counts['yandexgpt']['cached']==1
    assert [{k:v for k,v in f.items() if k!='fact_id'} for f in seen]==[{k:v for k,v in f.items() if k!='fact_id'} for f in json.loads(prompts(bundle)[1])['facts']]
    bad=store(ws,lambda *a:(200,json.dumps({'result':{'alternatives':[{'message':{'text':'{"sentences":[]}'}}]}}).encode()),revision='bad')
    assert generate_description(bundle,CachedYandex(bad))['status']=='REJECTED'

def test_full_inn_flow_candidate_retry_no_paid_repeat(ws):
    s=store(ws);result=live.run(ws,cohort(ws),shadow=True,store=s,stable=False);assert result['qg']['status']!='FAIL';assert result['release_candidate']['status']=='CANDIDATE'
    r=Reader(ws);derived=r.descriptions(result['run_id']);assert len(derived)==1 and not derived[0]['approved'];assert derived[0]['publication']=='UNPUBLISHED'
    s2=store(ws);again=live.retry(ws,result['run_id'],shadow=True,store=s2);assert again['qg']['status']!='FAIL';assert sum(c['requested'] for c in s2.counts.values())==0
    assert r.run(again['run_id'])['parent_run_id']==result['run_id'];assert not r.query("SELECT * FROM releases WHERE status='APPROVED'")

def test_empty_authorization_zero_yandex_calls(ws):
    s=ProviderStore(ws);result=live.run(ws,cohort(ws),shadow=True,store=s,stable=False)
    assert s.counts['yandexgpt']['requested']==0 and s.counts['yandexgpt']['skipped_by_authorization']==1
    assert Reader(ws).descriptions(result['run_id'])[0]['status']=='BLOCKED_BY_AUTHORIZATION'

def test_spark_independent_missing_dadata_duplicate_delivery(ws):
    from esg_pipeline.provenance_audit import audit_workspace
    d=ws/'validation/operator_training';s=ProviderStore(ws);result=live.run(ws,d/'cohort.csv',sparks=[d/'spark_training.zip']*2,shadow=True,store=s,stable=False)
    assert result['qg']['status']!='FAIL';rows=Reader(ws).snapshots(result['run_id'])
    assert any(len(r['geography']['OPERATION']['facts'])==2 for r in rows);assert all(r['geography']['HEADQUARTERS']['status']=='UNKNOWN' for r in rows)
    assert audit_workspace(ws)['status']=='PASS'

def test_distinct_deliveries_partial_dadata_failure(ws):
    d=ws/'validation/operator_training';second=ws/'second.zip'
    with zipfile.ZipFile(d/'spark_training.zip') as src,zipfile.ZipFile(second,'w') as dst:
        for name in src.namelist():dst.writestr(name,src.read(name).replace(b'2026-10-15',b'2026-10-16'))
        dst.writestr('delivery-note.txt','independent delivery')
    def transport(p,payload,h):
        if p=='dadata' and payload['query']=='0123456789':return 401,b'error'
        return fake(p,payload,h)
    s=store(ws,transport);result=live.run(ws,d/'cohort.csv',sparks=[d/'spark_training.zip',second],shadow=True,store=s,stable=False)
    assert result['qg']['status']!='FAIL';assert s.counts['dadata']['failed']==1 and s.counts['dadata']['succeeded']==3
    assert len(Reader(ws).query("SELECT * FROM artifacts WHERE artifact_type='SPARK_RAW_DELIVERY'"))==2

def stable_fixture(ws):
    import shutil
    d=ws/'data/stable';d.mkdir(parents=True);raw=d/'source.csv';shutil.copyfile(ws/'v6/examples/rfsd/synthetic.csv',raw)
    meta=json.loads((ws/'v6/examples/rfsd/synthetic_metadata.json').read_text());cat=d/'rfsd_catalog.json';cat.write_text(json.dumps(dict(contract='RFSD_CATALOG_V1',revision='fixture',partitions=[dict(path='source.csv',format='csv',sha256=file_sha256(raw),metadata=meta)])))
    return raw,cat

def test_stable_hash_revision_tamper(ws):
    raw,cat=stable_fixture(ws);status,path=live.stable_status(ws);assert status['status']=='AVAILABLE_READ_ONLY' and status['revision']=='fixture'
    raw.write_text('tampered');assert live.stable_status(ws)[0]['status']=='BLOCKED_HASH_OR_CATALOG'

def test_stable_pinned_retry_and_bad_optional_spark(ws):
    raw,cat=stable_fixture(ws);bad=ws/'bad.zip';bad.write_bytes(b'not zip');s=store(ws);result=live.run(ws,cohort(ws),sparks=[bad],shadow=True,store=s)
    assert result['qg']['status']!='FAIL';assert result['source_status']['spark'][0]['status']=='BLOCKED_XML_AUDIT'
    raw.unlink();cat.unlink();s2=store(ws);again=live.retry(ws,result['run_id'],shadow=True,store=s2);assert again['qg']['status']!='FAIL';assert s2.counts['dadata']['requested']==0

def test_cache_index_swap_is_rejected(ws):
    s=store(ws);s.dadata('0123456789');s.dadata('1234567890')
    # Select by registered request, never filesystem enumeration order.
    paths={json.loads(Reader(ws).content(json.loads(p.read_text())['request']))['payload']['query']:p for p in (ws/'runtime/provider_cache/dadata').glob('*/success.json')}
    paths['0123456789'].write_bytes(paths['1234567890'].read_bytes())
    with pytest.raises(ProviderError,match='CACHE_CONTRACT_MISMATCH'):s.dadata('0123456789')
