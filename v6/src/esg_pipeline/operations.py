"""Local R2 operational controls; never collect, generate or publish."""
from pathlib import Path
from contextlib import contextmanager
import os, json, sqlite3, uuid
from .util import utc_now

@contextmanager
def exclusive_lock(path):
    """Kernel-owned lock; a crashed owner releases it without deleting history."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    f=path.open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            if path.stat().st_size==0:f.write(b'0');f.flush()
            f.seek(0)
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as e:raise RuntimeError('OPERATOR_BUSY: '+path.name) from e
        else:
            import fcntl
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as e:raise RuntimeError('OPERATOR_BUSY: '+path.name) from e
        yield
    finally:f.close()

def reconcile(root,run_id,reason):
    """Caller holds operator.lock. Explicit local action, never resumes outputs.
    A single SQLite transaction records pre-state and terminalizes incomplete rows.
    """
    if not reason.strip():raise ValueError('RECOVERY_REASON_REQUIRED')
    root=Path(root)
    with sqlite3.connect(root/'runtime/pipeline_registry.sqlite') as db:
        db.row_factory=sqlite3.Row;db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,)).fetchone()
        if row is None:raise KeyError(run_id)
        stages=[dict(s) for s in db.execute("SELECT * FROM stage_runs WHERE run_id=? AND status IN ('RUNNING','PENDING')",(run_id,))]
        if row['status'] not in {'RUNNING','PENDING'} and not stages:raise ValueError('RUN_NOT_INCOMPLETE')
        now=utc_now();details={'reason':reason,'before':dict(row),'incomplete_stages':stages,'action':'MARK_FAILED_NO_RESUME','retry':'new run with parent_run_id; original outputs retained'}
        db.execute('INSERT INTO quality_checks VALUES(?,?,?,?,?,?,?)',('QG_'+uuid.uuid4().hex,'RUN',run_id,'R2_OPERATOR_RECOVERY','FAIL',json.dumps(details,ensure_ascii=False),now))
        db.execute("UPDATE stage_runs SET status='FAILED',finished_at=?,error_summary=? WHERE run_id=? AND status IN ('RUNNING','PENDING')",(now,'OPERATOR_RECOVERY: '+reason,run_id))
        db.execute("UPDATE pipeline_runs SET status='FAILED' WHERE run_id=?",(run_id,))
    return {'run_id':run_id,'status':'FAILED','recovery':'RECORDED','outputs_modified':0}

def diagnostics(root):
    from .control_read import Reader
    from .productization import verify_baseline
    from importlib.metadata import version,PackageNotFoundError
    root=Path(root);reader=Reader(root);errors=[]
    try:base=verify_baseline(root)
    except Exception as e:base={'status':'FAIL','error':str(e)};errors.append(str(e))
    registry={'path':str(root/'runtime/pipeline_registry.sqlite'),'status':'UNAVAILABLE'}
    runs=[];artifacts=[];qg=[]
    try:
        registry['integrity']=reader.query('PRAGMA quick_check')[0]['quick_check']
        registry['status']='READABLE' if registry['integrity']=='ok' else 'CORRUPT'
        registry['writable_mode']=bool((root/'runtime/pipeline_registry.sqlite').stat().st_mode & 0o222)
        runs=reader.runs();artifacts=[reader.artifact(a['artifact_id']) for a in reader.artifacts()]
        qg=reader.query('SELECT * FROM quality_checks ORDER BY created_at DESC')
    except Exception as e:errors.append(type(e).__name__+': '+str(e))
    deps={}
    for n in ['fastapi','uvicorn','httpx','requests','chardet','jsonschema','pyarrow','pytest']:
        try:deps[n]=version(n)
        except PackageNotFoundError:deps[n]='MISSING'
    failures=[{'artifact_id':a['artifact_id'],'path':a['path'],'status':a['integrity_status']} for a in artifacts if not a['hash_verified']]
    incomplete=[r for r in runs if r['status'] in {'RUNNING','PENDING'} or any(s['status'] in {'RUNNING','PENDING'} for s in reader.run(r['run_id'])['stages'])]
    from .prescale import readiness_surface
    return {'prescale':readiness_surface(root),'version':'PRODUCTIZATION_R3','baseline':base,'registry':registry,'artifact_root':str(root/'runtime'),'artifacts_checked':len(artifacts),'artifact_failures':failures,'backend':'RESPONDING','frontend':'CLIENT_MUST_VERIFY','dependencies':deps,'latest_run':runs[0] if runs else None,'incomplete_runs':incomplete,'recovery':'Stop active operator, inspect run, then control.py reconcile --run-id ID --reason TEXT. Never auto-resume.','quality_checks':qg,'configuration_problems':errors,'publication':'NOT_AUTHORIZED','real_1628':'NOT_PERFORMED','live_generation':'NOT_AUTHORIZED'}
