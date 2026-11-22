"""Verify launcher and both local HTTP surfaces in one process namespace."""
from pathlib import Path
import subprocess,sys,time,urllib.request,json,os,signal
root=Path(__file__).resolve().parents[1]
log=(root/'reports/launcher_runtime.log').open('w', encoding='utf-8')
p=subprocess.Popen([sys.executable,str(root/'scripts/start.py')],cwd=root,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
result={}
try:
    for url in ['http://127.0.0.1:8000/api/health','http://127.0.0.1:5173/','http://127.0.0.1:5173/api/dashboard']:
        deadline=time.monotonic()+30
        while True:
            try:
                with urllib.request.urlopen(url,timeout=3) as r:
                    data=r.read();result[url]={'status':r.status,'bytes':len(data)}
                    if url.endswith('health'):result[url]['payload']=json.loads(data)
                    break
            except Exception:
                if p.poll() is not None or time.monotonic()>deadline:raise
                time.sleep(.2)
    (root/'reports/http_startup_verification.json').write_text(json.dumps(result,indent=2)+'\n', encoding='utf-8');print(json.dumps(result))
finally:
    os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=10);log.close()
