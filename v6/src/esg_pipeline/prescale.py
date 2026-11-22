"""Offline acceptance orchestration, never a new production pipeline."""
from pathlib import Path
from contextlib import redirect_stdout,redirect_stderr
from unittest.mock import patch
import hashlib,json,socket,sys,xml.etree.ElementTree as ET
from .productization import canonical,verify_baseline

CATEGORIES=('Identity','Taxonomy','GEO','Revenue','Employees','Description','Provenance')

def fingerprint(root):
    root=Path(root);paths=[]
    for directory in ['v6/src','v6/policies','v6/references','v6/tests','tests','scripts','app/backend','app/frontend/src','validation']:
        paths.extend(p for p in (root/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix in {'.py','.json','.csv','.jsonl','.xml','.ts','.tsx'})
    paths += [root/'CURRENT_BASELINE.json',root/'v6/R3_IMPLEMENTATION_DELTA.json']
    return hashlib.sha256(canonical({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths) if p.exists()})).hexdigest()

def runtime_fingerprint(root):
    from .control_read import Reader
    r=Reader(root)
    return hashlib.sha256(canonical({'artifacts':r.query('SELECT artifact_id,sha256 FROM artifacts ORDER BY artifact_id'),'stages':r.query('SELECT stage_run_id,status FROM stage_runs ORDER BY stage_run_id'),'runs':r.query('SELECT run_id,status FROM pipeline_runs ORDER BY run_id')})).hexdigest()

def readiness_surface(root):
    p=Path(root)/'reports/R3_PRESCALE_READINESS.json'
    if not p.exists():return {'status':'NOT_RUN','categories':{k:{'status':'BLOCKED','reason':'Run scripts/control.py prescale'} for k in CATEGORIES}}
    data=json.loads(p.read_text(encoding='utf-8'))
    if data.get('implementation_fingerprint')!=fingerprint(root) or data.get('runtime_fingerprint')!=runtime_fingerprint(root):return {'status':'STALE','categories':{k:{'status':'BLOCKED','reason':'Inputs/code changed; rerun prescale'} for k in CATEGORIES}}
    return {k:data[k] for k in ['status','categories','semantic_digest','browser_qa','provenance_summary']}

def run(root,*,historical=True):
    import pytest
    from .operations import diagnostics
    from .operational_exercise import exercise
    from .provenance_audit import audit_workspace
    root=Path(root).resolve();out=root/'reports';out.mkdir(exist_ok=True);logs=out/'r3';logs.mkdir(exist_ok=True)
    attempts=[]
    native_connect = socket.socket.connect
    native_socketpair_code = getattr(socket.socketpair, '__code__', None)
    def deny(*args, **kwargs):
        # CPython on Windows implements socketpair() via an IPv4 loopback connection.
        # Permit ONLY that precise internal call; all other connections stay blocked.
        caller = sys._getframe(1)
        address = args[1] if len(args) == 2 else None
        if (sys.platform == 'win32'
                and native_socketpair_code is not None
                and caller.f_code is native_socketpair_code
                and len(args) == 2
                and isinstance(args[0], socket.socket)
                and isinstance(address, tuple)
                and len(address) == 2
                and address[0] == '127.0.0.1'
                and isinstance(address[1], int)):
            return native_connect(*args)
        attempts.append('denied')
        raise RuntimeError('PRESCALE_NETWORK_FORBIDDEN')
    from .control_read import Reader
    initial_releases=len(Reader(root).query('SELECT * FROM releases'))
    checks={};detail={}
    with patch.object(socket.socket,'connect',deny),patch('socket.create_connection',deny):
        try:
            checks['baseline']=verify_baseline(root)['status']=='PASS'
            d=diagnostics(root)
            checks['registry']=d['registry']['status']=='READABLE' and not d['incomplete_runs']
            checks['artifacts']=not d['artifact_failures'] and not d['configuration_problems']
            sys.path[:0]=[str(root),str(root/'tests'),str(root/'v6/tests')]
            suites=['tests/test_prescale_contracts.py','tests/test_provenance_r3.py','tests/test_prescale_surface.py','v6/tests/test_description_authorization.py','v6/tests/test_description_authorization_v2.py','v6/tests/test_spark_structure.py','v6/tests/test_phase10_spark_structure_v2.py','v6/tests/test_phase11.py','v6/tests/test_evidence_policy.py']
            with (logs/'prescale_contracts.log').open('w', encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
                code=pytest.main([str(root/p) for p in suites]+['-q','--junitxml='+str(logs/'prescale_contracts.xml')])
            checks['category_contracts_and_authorization']=code==0
            suite=ET.parse(logs/'prescale_contracts.xml').getroot();detail['contract_tests']={k:sum(int(s.get(k,0)) for s in suite.findall('testsuite')) for k in ['tests','failures','errors','skipped']}
            e=exercise(root,historical=historical);detail['execution_lineage']=e
            checks['synthetic_e2e']=e['authorization_status'] in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}
            if historical:
                checks['historical_445']=e['historical_companies']==445 and e['authorized_historical_companies']==0
                checks['determinism']=e['deterministic_historical_bundles']
            else:checks['no_real_cohort_execution']=e['real_445_processing']==0 and e['real_1628_processing']==0
            checks['no_release']=e['release_count']==initial_releases
            checks['no_publication']=not Reader(root).query("SELECT 1 FROM releases WHERE status='APPROVED' OR approved_at IS NOT NULL") and not Reader(root).query("SELECT 1 FROM registry_state WHERE key='CURRENT_RELEASE'") and not (root/'runtime/CURRENT_RELEASE.txt').exists()
            audit=audit_workspace(root);(out/'R3_PROVENANCE_AUDIT.json').write_bytes(canonical(audit))
            detail['provenance_summary']={k:v for k,v in audit.items() if k!='entries'}
            checks['provenance']=audit['status']=='PASS'
        except Exception as exc:
            checks['execution_completed']=False;detail['error']=type(exc).__name__+': '+str(exc)
    checks['no_network_attempts']=not attempts
    ready=all(checks.values()) and all(k in checks for k in ['baseline','registry','artifacts','category_contracts_and_authorization','synthetic_e2e','provenance']+(['historical_445','determinism'] if historical else ['no_real_cohort_execution']))
    categories={k:{'status':('READY' if k in {'Description','Provenance'} else 'EXTERNAL_INPUT_REQUIRED') if ready else 'BLOCKED','mechanism':'PASS' if ready else 'BLOCKED','reason':('Qualifying real-cohort evidence not supplied; tested offline fixtures only' if k not in {'Description','Provenance'} else 'Offline checks passed') if ready else 'Inspect failed checks'} for k in CATEGORIES}
    semantic={'checks':checks,'categories':categories,'historical':{'companies':445,'authorized':0,'blocked':445} if checks.get('historical_445') else None,'restrictions':{'external_calls':0,'llm_calls':0,'budibase_writes':0,'dev_writes':0,'prod_writes':0,'real_1628':'NOT_PERFORMED'}}
    result={'scope':'WITH_HISTORICAL_REPLAY' if historical else 'SYNTHETIC_ONLY_NO_445_REPLAY','status':'PASS' if ready else 'BLOCKED',**semantic,**detail,'implementation_fingerprint':fingerprint(root),'runtime_fingerprint':runtime_fingerprint(root),'semantic_digest':hashlib.sha256(canonical(semantic)).hexdigest(),'network_attempts':len(attempts),'browser_qa':'BLOCKED_EXTERNAL','determinism_scope':'Stable semantic checks/categories/historical verdict; append-only run IDs and artifact inventories intentionally vary'}
    (out/'R3_PRESCALE_READINESS.json').write_bytes(canonical(result));return result
