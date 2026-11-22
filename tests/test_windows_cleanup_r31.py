"""Owned-tree orchestration; Windows kernel/console cases never count as Linux PASS."""
import importlib.util,os,signal,subprocess,sys,time,socket
from pathlib import Path
from unittest.mock import Mock
import pytest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('cleanup_launcher',ROOT/'scripts/start.py');start=importlib.util.module_from_spec(spec);spec.loader.exec_module(start)

class Job:
    def __init__(self,pids):self.members=pids;self.calls=[]
    def pids(self):return self.members
    def kill(self):self.calls.append('kill');self.members=[]
    def close(self):self.calls.append('close')

@pytest.mark.parametrize('graceful',[True,False])
def test_entire_job_waited_and_escalated_only_if_needed(monkeypatch,graceful):
    job=Job([11,12,13]);c=Mock(pid=11,poll=lambda:None,owned_job=job)
    c.send_signal=lambda sig:(job.calls.append('terminate'),setattr(job,'members',[]) if graceful else None)
    monkeypatch.setattr(signal,'CTRL_BREAK_EVENT',1,raising=False)
    start.stop_windows_tree('frontend',c,grace=0)
    assert job.calls==(['terminate','close'] if graceful else ['terminate','kill','close'])
    c.wait.assert_called_once_with(timeout=5)

def test_dead_parent_does_not_hide_live_grandchildren(monkeypatch):
    job=Job([12,13]);c=Mock(pid=11,poll=lambda:0,owned_job=job)
    start.stop_windows_tree('backend',c,grace=0)
    c.send_signal.assert_not_called();assert job.calls==['kill','close']

def test_windows_spawn_assigns_handle_before_releasing_gate(monkeypatch):
    calls=[];job=Job([]);job.assign=lambda c:calls.append('assign');c=Mock(pid=11);c.stdin.closed=False;c.stdin.write=lambda b:calls.append(('gate',b));c.stdin.flush=lambda:None;c.stdin.close=lambda:calls.append('close_pipe')
    with monkeypatch.context() as m:
        m.setattr(start.os,'name','nt');m.setattr(start,'WindowsJob',lambda:job);m.setattr(subprocess,'CREATE_NEW_PROCESS_GROUP',512,raising=False)
        m.setattr(start.subprocess,'Popen',lambda cmd,**kwargs:calls.append('spawn_gated') or c)
        assert start.spawn(['node','fixture']) is c
    assert calls==['spawn_gated','assign',('gate',b'START\n'),'close_pipe']

def test_assignment_failure_never_releases_command(monkeypatch):
    job=Job([]);c=Mock(pid=11,poll=lambda:None);c.stdin.closed=False
    def fail(c):raise OSError('job unavailable')
    job.assign=fail
    with monkeypatch.context() as m:
        m.setattr(start.os,'name','nt');m.setattr(start,'WindowsJob',lambda:job);m.setattr(subprocess,'CREATE_NEW_PROCESS_GROUP',512,raising=False);m.setattr(start.subprocess,'Popen',lambda *a,**k:c)
        with pytest.raises(OSError,match='job unavailable'):start.spawn(['node'])
    c.stdin.write.assert_not_called();c.terminate.assert_called_once();c.wait.assert_called_once();assert job.calls==['close']

@pytest.mark.parametrize('exit_kind',['ctrl_c','timeout','exception','normal'])
def test_all_exit_paths_cleanup_in_finally(monkeypatch,exit_kind):
    calls=[];c=Mock(pid=11,poll=lambda:None)
    monkeypatch.setattr(start,'spawn',lambda *a,**k:c)
    def ready(children):
        if exit_kind=='ctrl_c':signal.raise_signal(signal.SIGINT)
        elif exit_kind=='timeout':raise RuntimeError('READINESS_TIMEOUT fixture')
        elif exit_kind=='exception':raise ValueError('launcher exception fixture')
        else:start.SHUTDOWN.set()
    monkeypatch.setattr(start,'wait_ready',ready)
    monkeypatch.setattr(start,'stop',lambda children:calls.append(('stop',children)))
    monkeypatch.setattr(start,'verify_ports_closed',lambda:calls.append('ports_checked'))
    if exit_kind in ['timeout','exception']:
        with pytest.raises((RuntimeError,ValueError)):start.serve([('backend',['python'],{})])
    else:start.serve([('backend',['python'],{})])
    assert calls==[('stop',[('backend',c)]),'ports_checked']

def test_unrelated_listener_is_reported_never_killed():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));s.listen();port=s.getsockname()[1]
        with pytest.raises(RuntimeError,match='CLEANUP_PORT_STILL_LISTENING'):start.verify_ports_closed([port],timeout=0)
        with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',port))==0

def test_sigint_is_explicit_even_if_previously_ignored():
    previous=signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        with start.ShutdownHandlers():
            signal.raise_signal(signal.SIGINT);assert start.SHUTDOWN.is_set()
        assert signal.getsignal(signal.SIGINT)==signal.SIG_IGN
    finally:signal.signal(signal.SIGINT,previous)

@pytest.mark.skipif(os.name!='nt',reason='Requires real Windows Job/console APIs; physical Ctrl+C still requires operator retest')
@pytest.mark.parametrize('exit_kind',['console_break','readiness_timeout','exception','normal'])
def test_windows_tree_ports_restart_and_unrelated_protection(tmp_path,exit_kind):
    script=tmp_path/'fixture_launcher.py'
    # Real backend-like process launches a grandchild; both hold the required ports.
    grand="import socket,time;s=socket.socket();s.bind(('127.0.0.1',5173));s.listen();time.sleep(90)"
    child="import socket,subprocess,sys,time;s=socket.socket();s.bind(('127.0.0.1',8000));s.listen();subprocess.Popen([sys.executable,'-c',"+repr(grand)+"]);time.sleep(90)"
    code="import sys,time,socket;sys.path.insert(0,"+repr(str(ROOT/'scripts'))+");import start\n"
    code+="def ready(children):\n end=time.monotonic()+15\n while time.monotonic()<end:\n  ok=True\n  for port in (8000,5173):\n   with socket.socket() as s:ok=ok and s.connect_ex(('127.0.0.1',port))==0\n  if ok:break\n  time.sleep(.05)\n else:raise RuntimeError('fixture did not listen')\n print('FIXTURE_READY',flush=True)\n"
    if exit_kind=='readiness_timeout':code+=" raise RuntimeError('READINESS_TIMEOUT injected')\n"
    elif exit_kind=='exception':code+=" raise ValueError('launcher exception injected')\n"
    elif exit_kind=='normal':code+=" start.SHUTDOWN.set()\n"
    code+="start.wait_ready=ready\nstart.serve([('backend',[sys.executable,'-c',"+repr(child)+"],{})])\n"
    script.write_text(code)
    with socket.socket() as unrelated:
        unrelated.bind(('127.0.0.1',0));unrelated.listen();external=unrelated.getsockname()[1]
        for cycle in range(2):
            logpath=tmp_path/f'{cycle}.log'
            with logpath.open('w') as log:
                p=subprocess.Popen([sys.executable,str(script)],stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
                try:
                    end=time.monotonic()+20
                    while 'FIXTURE_READY' not in logpath.read_text() and time.monotonic()<end:
                        assert p.poll() is None,logpath.read_text();time.sleep(.05)
                    assert 'FIXTURE_READY' in logpath.read_text()
                    if exit_kind=='console_break':p.send_signal(signal.CTRL_BREAK_EVENT)
                    p.wait(timeout=20)
                    assert 'CLEANUP_PORTS_FREE: 8000,5173' in logpath.read_text(),logpath.read_text()
                    start.verify_ports_closed(timeout=1)
                    with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',external))==0
                finally:
                    if p.poll() is None:p.kill();p.wait(timeout=5)


def test_windows_console_restores_inherited_ctrl_c_and_handles_both_events(monkeypatch):
    import ctypes
    calls=[]
    class Register:
        def __call__(self,handler,add):calls.append((handler,add));return 1
    kernel=Mock();kernel.SetConsoleCtrlHandler=Register()
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:kernel,raising=False)
    monkeypatch.setattr(ctypes,'WINFUNCTYPE',ctypes.CFUNCTYPE,raising=False)
    monkeypatch.setattr(signal,'SIGBREAK',getattr(signal,'SIGBREAK',signal.SIGTERM),raising=False)
    with monkeypatch.context() as m:
        m.setattr(start.os,'name','nt')
        with start.ShutdownHandlers() as handler:
            assert calls[0]==(None,False)
            assert calls[1][1] is True
            for event in (0,1):
                start.SHUTDOWN.clear();assert handler.callback(event);assert start.SHUTDOWN.is_set()
            start.SHUTDOWN.clear();assert not handler.callback(2);assert not start.SHUTDOWN.is_set()
        assert calls[-1][1] is False
