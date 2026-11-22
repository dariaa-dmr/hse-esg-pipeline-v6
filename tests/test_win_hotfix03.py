"""No live calls: safe native Yandex auth diagnostics only."""
import json,socket
import pytest
from test_productization_r1 import ws
from test_live_sources import store,fake,VALUES
from esg_pipeline.live_providers import ProviderError,yandex_auth_diagnostics
from esg_pipeline.control_read import Reader
@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*a,**kw):raise AssertionError('NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket.socket,'connect',deny)

@pytest.mark.parametrize('status,code,classification',[(401,16,'UNAUTHENTICATED'),(403,7,'PERMISSION_DENIED')])
def test_auth_status_no_retry_no_secret(ws,status,code,classification):
    body=json.dumps({'code':code,'message':' '.join(VALUES.values()),'details':VALUES}).encode()
    sleeps=[];s=store(ws,lambda *a:(status,body));s.sleep=sleeps.append
    with pytest.raises(ProviderError,match='AUTH_FAILED') as exc:s.request('yandexgpt',{'synthetic':True},lambda _:None)
    assert exc.value.retryable is False and str(exc.value)=='AUTH_FAILED'
    assert s.counts['yandexgpt']['requested']==1 and s.counts['yandexgpt']['retried']==0 and not sleeps
    assert all(e['status']=='AUTH_FAILED' and e['http_status']==status and e['provider_error_class']==classification for e in s.events)
    assert not list((ws/'runtime/provider_cache').rglob('success.json'))
    assert not list((ws/'runtime/provider_cache').rglob('inflight.json'))
    assert not Reader(ws).query("SELECT * FROM artifacts WHERE artifact_type='LIVE_PROVIDER_RAW_RESPONSE'")
    diagnostic=json.dumps(s.events)+repr(exc.value)
    for value in VALUES.values():assert value not in diagnostic
    for p in (ws/'runtime').rglob('*'):
        if p.is_file():
            raw=p.read_bytes()
            for value in VALUES.values():assert value.encode() not in raw

@pytest.mark.parametrize('body',[b'not json',b'[]',b'{"code":"SECRET_UNKNOWN_CLASS"}',b'{"code":true}',b'{"code":{}}',b'{"code":16,"message":"secret"}'+b' '*65536])
def test_untrusted_body_not_retained(body):
    assert yandex_auth_diagnostics(403,body,VALUES)=={'http_status':403}

def test_allowlisted_class_secret_collision_suppressed():
    assert yandex_auth_diagnostics(401,b'{"error":{"code":"UNAUTHENTICATED"}}',{'key':'AUTHENTICATED'})=={'http_status':401}

def test_operator_distinguishes_codes():
    assert yandex_auth_diagnostics(401,b'{}',VALUES)!=yandex_auth_diagnostics(403,b'{}',VALUES)

def test_dadata_events_unchanged(ws):
    s=store(ws,lambda *a:(403,b'{"code":7}'))
    with pytest.raises(ProviderError,match='AUTH_FAILED'):s.dadata('0123456789')
    assert s.counts['dadata']['requested']==1 and s.counts['dadata']['retried']==0
    assert all('http_status' not in e and 'provider_error_class' not in e for e in s.events)

def test_description_retest_result_exposes_safe_events(ws,monkeypatch):
    from esg_pipeline import live_workflow as live
    from test_live_sources import cohort
    result=live.run(ws,cohort(ws),shadow=True,store=store(ws),stable=False)
    def auth_store(root,values,**kw):return store(root,lambda *a:(401,b'{"code":16}'),revision='synthetic-auth-test')
    monkeypatch.setattr(live,'ProviderStore',auth_store)
    monkeypatch.setattr(live,'credentials',lambda _: (VALUES,{}))
    result=live.description_test(ws,result['run_id'],shadow=True)
    assert any(e.get('http_status')==401 for e in result['provider_events'])
    assert all(v not in json.dumps(result) for v in VALUES.values())
