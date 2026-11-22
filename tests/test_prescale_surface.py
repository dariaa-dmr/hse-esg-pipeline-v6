import json
from fastapi.testclient import TestClient
from app.backend.main import create_app
from test_productization_r1 import ws
from esg_pipeline.prescale import readiness_surface,fingerprint,runtime_fingerprint,CATEGORIES

def test_readiness_missing_and_stale_fail_closed(ws):
    assert readiness_surface(ws)['status']=='NOT_RUN'
    data={'status':'PASS','implementation_fingerprint':fingerprint(ws),'runtime_fingerprint':runtime_fingerprint(ws),'categories':{k:{'status':'READY'} for k in CATEGORIES},'semantic_digest':'fixture','browser_qa':'BLOCKED_EXTERNAL','provenance_summary':{}}
    (ws/'reports/R3_PRESCALE_READINESS.json').write_text(json.dumps(data))
    assert readiness_surface(ws)['status']=='PASS'
    p=ws/'v6/src/esg_pipeline/prescale.py';p.write_text(p.read_text()+'\n# test mutation\n')
    assert readiness_surface(ws)['status']=='STALE'
    assert all(c['status']=='BLOCKED' for c in readiness_surface(ws)['categories'].values())

def test_diagnostics_exposes_gate_without_write_routes(ws):
    app=create_app(ws);c=TestClient(app)
    assert c.get('/api/diagnostics').json()['prescale']['status']=='NOT_RUN'
    assert c.post('/api/diagnostics',json={}).status_code==405
    assert all(not ({'POST','PUT','PATCH','DELETE'} & (getattr(r,'methods',set()) or set())) for r in app.routes)
