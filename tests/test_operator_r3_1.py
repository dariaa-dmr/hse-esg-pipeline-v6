import importlib.util
from pathlib import Path
from unittest.mock import Mock
import pytest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('start_r31',ROOT/'scripts/start.py');launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)

def test_readiness_identifies_proxy_failure(monkeypatch):
    def open_(url,timeout):
        if url.endswith('5173/api/health'):raise OSError('proxy unavailable')
        r=Mock();r.__enter__=Mock(return_value=r);r.__exit__=Mock(return_value=False);r.status=200
        return r
    monkeypatch.setattr(launcher.urllib.request,'urlopen',open_)
    monkeypatch.setattr(launcher.urllib.request,'build_opener',lambda *a:Mock(open=open_))
    with pytest.raises(RuntimeError,match='PROXY_CHECK_FAILED'):
        launcher.wait_ready([],timeout=.01)

def test_missing_node_readable(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil,'which',lambda name:None)
    with pytest.raises(RuntimeError,match='NODE_MISSING'):launcher.dependencies()

@pytest.mark.parametrize('name',['backend','frontend','proxy'])
def test_readiness_reports_only_failed_check(monkeypatch,name):
    def open_(url,timeout):
        kind='proxy' if '5173/api' in url else 'frontend' if '5173' in url else 'backend'
        if kind==name:raise OSError('fixture failure')
        r=Mock();r.__enter__=Mock(return_value=r);r.__exit__=Mock(return_value=False);r.status=200;return r
    monkeypatch.setattr(launcher.urllib.request,'build_opener',lambda *a:Mock(open=open_))
    with pytest.raises(RuntimeError) as exc:launcher.wait_ready([],timeout=.01)
    assert name.upper()+'_CHECK_FAILED' in str(exc.value)
    for other in {'backend','frontend','proxy'}-{name}:assert other.upper()+'_CHECK_FAILED' not in str(exc.value)

def test_loopback_disables_environment_proxy(monkeypatch):
    captured=[]
    real=launcher.urllib.request.ProxyHandler
    monkeypatch.setattr(launcher.urllib.request,'ProxyHandler',lambda config:captured.append(config) or real(config))
    r=Mock();r.__enter__=Mock(return_value=r);r.__exit__=Mock(return_value=False);r.status=200
    monkeypatch.setattr(launcher.urllib.request,'build_opener',lambda *a:Mock(open=lambda *a,**k:r))
    launcher.wait_ready([],timeout=.1);assert captured==[{}]

def test_missing_npm_and_windows_cmd(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil,'which',lambda name:'/node' if name=='node' else None)
    with pytest.raises(RuntimeError,match='NPM_MISSING'):launcher.dependencies()
    asked=[]
    with monkeypatch.context() as m:
        m.setattr(launcher.os,'name','nt');m.setattr(shutil,'which',lambda name:asked.append(name) or name);m.setattr(launcher.subprocess,'check_output',lambda *a,**k:'v22.22.3')
        assert launcher.dependencies()==('node','npm.cmd')
    assert asked==['node','npm.cmd']

@pytest.mark.parametrize('port',[8000,5173])
def test_active_listener_precise_error(port,tmp_path,monkeypatch):
    import socket
    monkeypatch.delenv('V6_WORKSPACE',raising=False)
    with socket.socket() as s:
        s.bind(('127.0.0.1',port));s.listen()
        with pytest.raises(RuntimeError,match='PORT_OCCUPIED: '+str(port)):launcher.preflight(tmp_path)

def test_time_wait_is_not_listener(tmp_path,monkeypatch):
    import socket
    monkeypatch.delenv('V6_WORKSPACE',raising=False)
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);server.bind(('127.0.0.1',5173));server.listen()
        with socket.create_connection(('127.0.0.1',5173)) as client:
            peer,_=server.accept();peer.close();client.recv(1)
    launcher.preflight(tmp_path)

def test_windows_supervisor_assigns_job_before_child(monkeypatch):
    import sys
    spec=importlib.util.spec_from_file_location('win_child_test',ROOT/'scripts/windows_child.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    calls=[]
    with monkeypatch.context() as patch:
        patch.setattr(m.os,'name','nt');patch.setattr(m,'own_job',lambda:calls.append('job') or 123)
        patch.setattr(m.subprocess,'Popen',lambda args:calls.append('spawn') or Mock(wait=lambda:7))
        assert m.main()==7
    assert calls==['job','spawn']

@pytest.mark.skipif(__import__('os').name!='nt',reason='REAL WINDOWS ONLY: job tree cleanup requires Windows kernel')
def test_windows_owned_tree_termination_and_external_survival(tmp_path):
    import socket,subprocess,sys,time
    portfile=tmp_path/'port.txt'
    code="import socket,time,pathlib; s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); pathlib.Path("+repr(str(portfile))+").write_text(str(s.getsockname()[1])); time.sleep(60)"
    with socket.socket() as unrelated:
        unrelated.bind(('127.0.0.1',0));unrelated.listen();external=unrelated.getsockname()[1]
        p=subprocess.Popen([sys.executable,str(ROOT/'scripts/windows_child.py'),sys.executable,'-c',code])
        try:
            end=time.monotonic()+10
            while not portfile.exists() and time.monotonic()<end:time.sleep(.05)
            assert portfile.exists();port=int(portfile.read_text());p.terminate();p.wait(timeout=5)
            end=time.monotonic()+5
            while time.monotonic()<end:
                with socket.socket() as s:
                    if s.connect_ex(('127.0.0.1',port))!=0:break
                time.sleep(.05)
            else:pytest.fail('owned child survived supervisor')
            with socket.socket() as s:assert s.connect_ex(('127.0.0.1',external))==0
        finally:
            if p.poll() is None:p.kill();p.wait()

@pytest.mark.skipif(__import__('os').name=='nt',reason='Linux subprocess evidence only; Windows requires separate real retest')
def test_real_launcher_failed_start_ctrl_c_and_immediate_restart(tmp_path):
    import os,shutil,subprocess,sys,socket,time,signal
    from esg_pipeline.productization import initialize
    root=tmp_path/'workspace with spaces';root.mkdir()
    for directory in ['v6','scripts','app/backend']:
        shutil.copytree(ROOT/directory,root/directory,ignore=shutil.ignore_patterns('__pycache__'))
    for name in ['CURRENT_BASELINE.json','V2_SHA256SUMS.json']:shutil.copy2(ROOT/name,root/name)
    (root/'data/immutable/checkpoints').mkdir(parents=True)
    shutil.copy2(ROOT/'data/immutable/checkpoints/Description_Authorization_Policy_v2.zip',root/'data/immutable/checkpoints')
    (root/'.venv').symlink_to(ROOT/'.venv',target_is_directory=True)
    frontend=root/'app/frontend';frontend.mkdir()
    for name in ['package.json','vite.config.ts']:shutil.copy2(ROOT/'app/frontend'/name,frontend/name)
    shutil.copytree(ROOT/'app/frontend/dist',frontend/'dist')
    (frontend/'node_modules').symlink_to(ROOT/'app/frontend/node_modules',target_is_directory=True)
    initialize(root)
    def free():
        for port in [8000,5173]:
            with socket.socket() as s:assert s.connect_ex(('127.0.0.1',port))!=0
    external=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
    try:
        free()
        inject="import importlib.util,sys; s=importlib.util.spec_from_file_location('local_start',sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); original=m.wait_ready\ndef fail(children):\n original(children); raise RuntimeError('PROXY_CHECK_FAILED_INJECTED')\nm.wait_ready=fail; sys.argv=['start.py']; m.main()"
        failed=subprocess.run([sys.executable,'-c',inject,str(root/'scripts/start.py')],capture_output=True,text=True,timeout=40)
        assert failed.returncode!=0 and 'PROXY_CHECK_FAILED_INJECTED' in failed.stderr
        free();assert external.poll() is None
        for cycle in range(2):
            logpath=tmp_path/f'cycle{cycle}.log'
            with logpath.open('w') as log:
                process=subprocess.Popen([sys.executable,str(root/'scripts/start.py')],stdout=log,stderr=subprocess.STDOUT)
                try:
                    end=time.monotonic()+35
                    while time.monotonic()<end:
                        if 'READY:' in logpath.read_text():break
                        assert process.poll() is None,logpath.read_text()
                        time.sleep(.1)
                    else:pytest.fail(logpath.read_text())
                    process.send_signal(signal.SIGINT);process.wait(timeout=15);assert process.returncode==0,logpath.read_text()
                finally:
                    if process.poll() is None:process.terminate();process.wait(timeout=15)
            free();assert external.poll() is None
    finally:external.terminate();external.wait(timeout=5)
