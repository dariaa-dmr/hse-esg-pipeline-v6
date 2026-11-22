"""Reproducible same-namespace localhost operational checks (Linux)."""
from pathlib import Path
import subprocess,sys,time,urllib.request,json,signal,socket,sqlite3,hashlib
root=Path(__file__).resolve().parents[1];reports=root/'reports/r2';reports.mkdir(exist_ok=True)

def fetch(url):
    with urllib.request.urlopen('http://127.0.0.1:'+url,timeout=2) as r:return r.status

def run_cycle(label,setup=False):
    log=(reports/(label+'.log')).open('w', encoding='utf-8');p=subprocess.Popen([sys.executable,str(root/'scripts/start.py')]+(['--setup'] if setup else []),stdout=log,stderr=subprocess.STDOUT,cwd=root)
    try:
        deadline=time.monotonic()+(180 if setup else 30)
        while True:
            try:
                codes=[fetch(x) for x in ['8000/api/health','5173/','5173/api/dashboard']]
                if 'READY:' in (reports/(label+'.log')).read_text(encoding='utf-8'):break
            except OSError:pass
            if p.poll() is not None or time.monotonic()>deadline:raise RuntimeError(label+' startup failed; see log')
            time.sleep(.25)
        repeated=subprocess.run([sys.executable,str(root/'scripts/start.py')],cwd=root,capture_output=True,text=True,timeout=10)
        assert repeated.returncode!=0 and 'OPERATOR_BUSY' in repeated.stderr
        assert fetch('8000/api/health')==200
        return {'http_codes':codes,'repeated_start':'REJECTED_WITHOUT_DISRUPTING_OWNER'}
    finally:
        p.send_signal(signal.SIGTERM);p.wait(timeout=15);log.close()
        assert p.returncode==0
        for port in [8000,5173]:
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('127.0.0.1',port))

def registry_state():
    with sqlite3.connect(root/'runtime/pipeline_registry.sqlite') as db:
        return {t:db.execute('SELECT * FROM '+t+' ORDER BY 1').fetchall() for t in ['pipeline_runs','stage_runs','artifacts','stage_inputs','stage_outputs','quality_checks','releases']}
before=registry_state();result={}
result['startup']=run_cycle('startup_setup' if '--setup' in sys.argv else 'startup', '--setup' in sys.argv)
result['restart']=run_cycle('restart')
result['history_unchanged']=before==registry_state();assert result['history_unchanged']
result['graceful_shutdown']='PASS';result['ports_released']='PASS'
(reports/'operational_checks.json').write_text(json.dumps(result,indent=2), encoding='utf-8');print(json.dumps(result))
