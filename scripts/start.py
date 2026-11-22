#!/usr/bin/env python3
"""Single local launcher: pinned setup, preflight, readiness, bounded shutdown."""
import argparse,os,subprocess,sys,time,venv,socket,signal,urllib.request,shutil,threading,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'v6/src'))
from esg_pipeline.operations import exclusive_lock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from windows_job import WindowsJob
SHUTDOWN=threading.Event()

def preflight(root=ROOT):
    if sys.version_info<(3,11):raise RuntimeError('Python 3.11+ required')
    configured=os.environ.get('V6_WORKSPACE')
    if configured and Path(configured).resolve()!=root.resolve():raise ValueError('INVALID_CONFIG: V6_WORKSPACE differs from launcher workspace')
    for port in (8000,5173):
        # Probe active listeners, not bind/TIME_WAIT reservations.
        with socket.socket() as sock:
            sock.settimeout(.25)
            if sock.connect_ex(('127.0.0.1',port))==0:
                raise RuntimeError(f'PORT_OCCUPIED: {port}; another listener is active. Stop it yourself; no external process will be killed.')
    db=root/'runtime/pipeline_registry.sqlite'
    if db.exists() and not db.stat().st_mode&0o222:raise RuntimeError('REGISTRY_READ_ONLY: restore write access for local operations')

def validate_bootstrap_sources(root=ROOT):
    """Fail before pip/npm network/setup when this is only a partial source draft.

    Existing baselines are never repaired or synthesized by this check.
    """
    import json
    from pathlib import PureWindowsPath
    root = Path(root)
    required = [
        'app/frontend/index.html',
        'app/frontend/vite.config.ts',
        'CURRENT_BASELINE.json',
        'v6/WIN_HOTFIX02_ENCODING_DELTA.json',
        'v6/database/registry.sql',
        'requirements.lock.txt',
    ]
    missing = [name for name in required if not (root / name).is_file()]
    src = root / 'app/frontend/src'
    if not src.is_dir() or not any(x.is_file() and x.suffix in {'.ts', '.tsx', '.js', '.jsx'} for x in src.rglob('*')):
        missing.append('app/frontend/src/*.[jt]s[x]')
    baseline = root / 'CURRENT_BASELINE.json'
    if baseline.is_file():
        try:
            config = json.loads(baseline.read_text(encoding='utf-8'))
            archive_name = config['baseline_package']
            if (not isinstance(archive_name, str) or not archive_name or
                Path(archive_name).name != archive_name or PureWindowsPath(archive_name).name != archive_name):
                raise ValueError('BASELINE_PACKAGE_NAME_INVALID')
            if not (root / 'data/immutable/checkpoints' / archive_name).is_file():
                missing.append('data/immutable/checkpoints/' + archive_name)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise RuntimeError('SOURCE_PACKAGE_BASELINE_INVALID: ' + type(exc).__name__) from exc
    if missing:
        raise RuntimeError('SOURCE_PACKAGE_INCOMPLETE: ' + ', '.join(sorted(missing)))


def dependencies():
    node=shutil.which('node')
    npm=shutil.which('npm.cmd' if os.name=='nt' else 'npm')
    if not node:raise RuntimeError('NODE_MISSING: install Node 22 LTS, reopen PowerShell, then retry.')
    if not npm:raise RuntimeError('NPM_MISSING: npm.cmd is required on Windows; repair Node installation and reopen your terminal.')
    version=subprocess.check_output([node,'--version'],text=True).strip().lstrip('v')
    if tuple(map(int,version.split('.')[:2]))<(20,19):raise RuntimeError('NODE_VERSION: Node 20.19+ required; Node 22 LTS recommended.')
    return node,npm

def wait_ready(children,timeout=30):
    end=time.monotonic()+timeout
    urls={'backend':'http://127.0.0.1:8000/api/health','frontend':'http://127.0.0.1:5173','proxy':'http://127.0.0.1:5173/api/health'}
    # Loopback must never use OS/environment HTTP proxies (including Windows registry proxies).
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    errors={}
    while time.monotonic()<end:
        if SHUTDOWN.is_set():raise KeyboardInterrupt
        for name,child in children:
            if child.poll() is not None:raise RuntimeError(f'{name.upper()}_EXITED: code {child.returncode}; inspect its log above')
        errors={}
        for name,url in urls.items():
            try:
                with opener.open(url,timeout=max(.01,min(1,end-time.monotonic()))) as response:
                    if response.status!=200:raise OSError(f'HTTP {response.status}')
            except OSError as exc:errors[name]=str(exc)
        if not errors:return
        time.sleep(min(.2,max(0,end-time.monotonic())))
    raise RuntimeError('READINESS_TIMEOUT: '+'; '.join(f'{name.upper()}_CHECK_FAILED ({urls[name]}): {error}' for name,error in errors.items()))

def wait_job_empty(job,timeout):
    end=time.monotonic()+timeout
    while True:
        if not job.pids():return True
        if time.monotonic()>=end:return False
        time.sleep(.05)

def stop_windows_tree(name,child,grace=5):
    job=child.owned_job
    try:
        pids=job.pids()
        print(f'CLEANUP_OWNED_TREE: {name} root_pid={child.pid} job_pids={pids}',flush=True)
        if pids and child.poll() is None and child.pid in pids:
            try:child.send_signal(signal.CTRL_BREAK_EVENT)
            except OSError as exc:print(f'CLEANUP_SIGNAL: {name}: {exc}',file=sys.stderr,flush=True)
        if not wait_job_empty(job,grace):
            print(f'CLEANUP_ESCALATE: {name}; terminating owned Job only',flush=True)
            job.kill()
            if not wait_job_empty(job,5):raise RuntimeError(f'OWNED_TREE_STILL_RUNNING: {name} {job.pids()}')
        child.wait(timeout=5)
        print(f'CLEANUP_TREE_STOPPED: {name}',flush=True)
    finally:job.close()

def stop(children):
    errors=[]
    for name,c in reversed(children):
        try:
            if os.name=='nt':stop_windows_tree(name,c)
            else:
                try:os.killpg(c.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:c.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(c.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    c.wait(timeout=5)
        except Exception as exc:
            traceback.print_exc();errors.append(f'{name}: {exc}')
    if errors:raise RuntimeError('CLEANUP_FAILED: '+'; '.join(errors))

def verify_ports_closed(ports=(8000,5173),timeout=5):
    end=time.monotonic()+timeout
    while True:
        remaining=[]
        for port in ports:
            with socket.socket() as sock:
                sock.settimeout(.15)
                if sock.connect_ex(('127.0.0.1',port))==0:remaining.append(port)
        if not remaining:
            print('CLEANUP_PORTS_FREE: '+','.join(map(str,ports)),flush=True);return
        if time.monotonic()>=end:raise RuntimeError(f'CLEANUP_PORT_STILL_LISTENING: {remaining}; no process killed by port; inspect ownership')
        time.sleep(.05)

def spawn(command,**kwargs):
    if os.name!='nt':return subprocess.Popen(command,start_new_session=True,**kwargs)
    job=WindowsJob();child=None
    try:
        child=subprocess.Popen([sys.executable,str(ROOT/'scripts/windows_child.py'),'--parent-job',*command],stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,**kwargs)
        child.owned_job=job
        job.assign(child) # process handle, never a rediscovered/reused PID
        child.stdin.write(b'START\n');child.stdin.flush();child.stdin.close()
        print(f'OWNED_PROCESS: root_pid={child.pid} job_pids={job.pids()}',flush=True)
        return child
    except BaseException:
        # START was not released on assignment failure; no command can escape.
        try:
            if child is not None:
                if child.stdin and not child.stdin.closed:child.stdin.close()
                if child.poll() is None:child.terminate()
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    job.kill();child.kill();child.wait(timeout=5)
        finally:job.close()
        raise

class ShutdownHandlers:
    def __enter__(self):
        SHUTDOWN.clear();self.previous={};self.callback=None
        def request(signum,frame):SHUTDOWN.set()
        for signum in dict.fromkeys([signal.SIGINT,signal.SIGTERM]+([signal.SIGBREAK] if os.name=='nt' else [])):
            self.previous[signum]=signal.signal(signum,request)
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes as W
            self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            self.callback_type=ctypes.WINFUNCTYPE(W.BOOL,W.DWORD)
            def console(event):
                if event in (0,1):SHUTDOWN.set();return True # CTRL_C / CTRL_BREAK
                return False
            self.callback=self.callback_type(console) # retain until teardown
            self.callback_ptr=ctypes.cast(self.callback,ctypes.c_void_p)
            self.kernel.SetConsoleCtrlHandler.argtypes=[ctypes.c_void_p,W.BOOL]
            self.kernel.SetConsoleCtrlHandler.restype=W.BOOL
            # Clear the inherited, process-local CTRL+C ignore flag before registering.
            if not self.kernel.SetConsoleCtrlHandler(None,False) or not self.kernel.SetConsoleCtrlHandler(self.callback_ptr,True):
                for sig,old in self.previous.items():signal.signal(sig,old)
                raise ctypes.WinError(ctypes.get_last_error())
        return self
    def __exit__(self,*args):
        if self.callback:self.kernel.SetConsoleCtrlHandler(self.callback_ptr,False)
        for sig,old in self.previous.items():signal.signal(sig,old)

def serve(commands):
    children=[]
    with ShutdownHandlers():
        try:
            for name,command,kwargs in commands:
                if SHUTDOWN.is_set():raise KeyboardInterrupt
                children.append((name,spawn(command,**kwargs)))
            wait_ready(children)
            print('READY: http://127.0.0.1:5173 | Ctrl+C to stop; history retained',flush=True)
            while not SHUTDOWN.wait(.2):
                for name,c in children:
                    if c.poll() is not None:raise RuntimeError(f'{name.upper()}_EXITED: {c.returncode}; see logs above')
        except KeyboardInterrupt:SHUTDOWN.set()
        finally:
            print('SHUTDOWN_REQUESTED: stopping owned trees',flush=True)
            try:stop(children)
            finally:
                if children:verify_ports_closed()

def run_owned(command,**kwargs):
    child=spawn(command,**kwargs)
    try:
        code=child.wait()
        if code:raise subprocess.CalledProcessError(code,command)
    finally:stop([('setup',child)])

def main():
    p=argparse.ArgumentParser();p.add_argument('--setup',action='store_true');p.add_argument('--setup-only',action='store_true');a=p.parse_args()
    python=ROOT/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if a.setup or a.setup_only:
        validate_bootstrap_sources(ROOT)  # Before any pip/npm install or network call.
    with exclusive_lock(ROOT/'runtime/launcher.lock'):
        preflight()
        _,npm=dependencies()
        if a.setup or a.setup_only:
            if not python.exists():venv.EnvBuilder(with_pip=True).create(ROOT/'.venv')
            run_owned([str(python),'-m','pip','install','-r',str(ROOT/'requirements.lock.txt')])
            run_owned([npm,'ci','--no-audit','--no-fund'],cwd=ROOT/'app/frontend')
            run_owned([npm,'run','build'],cwd=ROOT/'app/frontend')
        if a.setup_only:return
        if not python.exists() or not (ROOT/'app/frontend/dist/index.html').exists():raise RuntimeError('SETUP_REQUIRED: python scripts/start.py --setup')
        env=os.environ.copy();env['PYTHONPATH']=os.pathsep.join([str(ROOT/'v6/src'),str(ROOT)]);env['V6_WORKSPACE']=str(ROOT)
        run_owned([str(python),str(ROOT/'scripts/control.py'),'init'],cwd=ROOT,env=env)
        # Startup is inspection-only; both platforms use the same lifecycle.
        serve([
            ('backend',[str(python),'-m','uvicorn','app.backend.main:app','--host','127.0.0.1','--port','8000'],dict(cwd=ROOT,env=env)),
            ('frontend',[npm,'run','preview','--','--strictPort'],dict(cwd=ROOT/'app/frontend',env=env)),
        ])
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Stopped.',file=sys.stderr);sys.exit(130)
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
        if not str(exc).startswith(('NODE_MISSING','NPM_MISSING','NODE_VERSION','PORT_OCCUPIED','SETUP_REQUIRED','SOURCE_PACKAGE_INCOMPLETE','SOURCE_PACKAGE_BASELINE_INVALID')):traceback.print_exc()
        print('START_FAILED: '+str(exc),file=sys.stderr,flush=True);sys.exit(1)
