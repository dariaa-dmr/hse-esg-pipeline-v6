"""Offline portability: impose cp1251 at actual file I/O boundary."""
import ast,io,json,subprocess,sys
from pathlib import Path
from unittest.mock import patch
import pytest
from test_productization_r1 import ws
ROOT=Path(__file__).resolve().parents[1]
def locale_open(original):
    def read(file,mode='r',buffering=-1,encoding=None,*a,**k):
        return original(file,mode,buffering,'cp1251' if encoding is None and 'b' not in mode else encoding,*a,**k)
    return read

def test_reproduction_implicit_decode_fails(tmp_path):
    p=tmp_path/'artifact.json';p.write_bytes('{"text":"Москва 😀"}'.encode('utf-8'))
    with patch('io.text_encoding',lambda encoding,stacklevel=2: encoding or 'cp1251'),patch('io.open',locale_open(io.open)):
        with pytest.raises(UnicodeDecodeError):p.read_text()
        assert json.loads(p.read_text(encoding='utf-8'))['text']=='Москва 😀'

def test_cp1251_native_flow_cache_retry_candidate(ws,monkeypatch):
    from test_live_sources import stable_fixture,cohort,store,fake
    from esg_pipeline import live_workflow as live
    from esg_pipeline.control_read import Reader
    import socket
    def deny(*a,**k):raise AssertionError('NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket.socket,'connect',deny)
    stable_fixture(ws);input_path=cohort(ws)
    def transport(p,payload,headers):
        status,raw=fake(p,payload,headers)
        return status,raw.replace(b'Fixture','Москва 😀'.encode())
    with patch('io.text_encoding',lambda encoding,stacklevel=2: encoding or 'cp1251'),patch('io.open',locale_open(io.open)),patch('builtins.open',locale_open(io.open)):
        first=store(ws,transport);result=live.run(ws,input_path,shadow=True,store=first)
        assert result['release_candidate']['status']=='CANDIDATE'
        second=store(ws,transport);retry=live.retry(ws,result['run_id'],shadow=True,store=second)
        assert retry['release_candidate']['status']=='CANDIDATE'
        assert sum(c['requested'] for c in second.counts.values())==0
        assert first.counts['yandexgpt']['requested']==1  # authorized fake transport only
        assert not Reader(ws).query("SELECT * FROM releases WHERE status='APPROVED'")

def test_no_implicit_text_file_calls():
    for p in [*(ROOT/'v6/src').rglob('*.py'),*(ROOT/'scripts').rglob('*.py')]:
        text=p.read_text(encoding='utf-8')
        for n in ast.walk(ast.parse(text)):
            if not isinstance(n,ast.Call):continue
            name=n.func.attr if isinstance(n.func,ast.Attribute) else n.func.id if isinstance(n.func,ast.Name) else ''
            if name not in {'read_text','write_text','open'}:continue
            expr=ast.get_source_segment(text,n)
            if 'opener.open(' in expr:continue
            if name=='open' and any(isinstance(a,ast.Constant) and isinstance(a.value,str) and 'b' in a.value and set(a.value)<=set('rwaxbt+') for a in n.args):continue
            assert any(k.arg=='encoding' for k in n.keywords),(p,n.lineno,expr)

@pytest.mark.parametrize('returncode',[0,7])
def test_interpreter_handoff_waits_and_propagates(returncode,monkeypatch):
    source=(ROOT/'scripts/control.py').read_text(encoding='utf-8').split('sys.path.insert')[0]
    monkeypatch.setattr(Path,'is_file',lambda _:True)
    seen=[]
    def child(args):seen.append(args);return returncode
    monkeypatch.setattr(subprocess,'call',child)
    monkeypatch.setattr(sys,'prefix','/not-the-project-venv')
    with pytest.raises(SystemExit) as exc:exec(compile(source,'control.py','exec'),{'__file__':str(ROOT/'scripts/control.py')})
    assert exc.value.code==returncode and len(seen)==1

@pytest.mark.parametrize('fatal',[False,True])
def test_real_cohort_cli_exit_code(ws,fatal):
    script=str(ROOT/'scripts/control.py')
    bootstrap=f'''import runpy,sys
from pathlib import Path
from esg_pipeline import live_workflow
import esg_pipeline.operations as operations
from contextlib import nullcontext
operations.exclusive_lock=lambda *a: nullcontext()
def run(*a,**k):
    if {fatal!r}: raise RuntimeError('SYNTHETIC_FATAL_COHORT')
    return {{'status':'PASS'}}
live_workflow.run=run
sys.prefix=str(Path({script!r}).resolve().parents[1]/'.venv')
sys.argv=[{script!r},'cohort-run','--input','synthetic.csv','--shadow','--offline']
runpy.run_path({script!r},run_name='__main__')
'''
    result=subprocess.run([sys.executable,'-c',bootstrap],capture_output=True,text=True,encoding='utf-8')
    assert (result.returncode!=0)==fatal
    if fatal:assert 'Traceback' in result.stderr and 'SYNTHETIC_FATAL_COHORT' in result.stderr
    else:assert 'PASS' in result.stdout
