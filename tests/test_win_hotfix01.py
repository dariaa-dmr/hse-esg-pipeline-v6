import json,sys,types,socket
from pathlib import Path
import pytest
from test_productization_r1 import ws
from esg_pipeline import productization as product
from esg_pipeline import live_providers as providers
from esg_pipeline.util import file_sha256

def orphan(ws,data=b'synthetic evidence'):
    source=ws/'source.csv';source.write_bytes(data);dest=ws/'runtime/artifacts'/file_sha256(source)/source.name
    product.freeze_file(source,dest);return source,dest

def test_identical_orphan_adopted_then_reused(ws):
    source,dest=orphan(ws);before=dest.stat();aid=product.register_import(ws,source,'FIXTURE');assert product.register_import(ws,source,'FIXTURE')==aid
    after=dest.stat();assert before.st_ino==after.st_ino and before.st_mtime_ns==after.st_mtime_ns;assert dest.read_bytes()==source.read_bytes()

def test_windows_hidden_bypasses_getpass(monkeypatch):
    monkeypatch.setattr(sys,'platform','win32');monkeypatch.setattr(sys.stdin,'isatty',lambda:True)
    def forbidden(*a):raise AssertionError('GETPASS_WINDOWS_REGRESSION')
    monkeypatch.setattr(providers.getpass,'getpass',forbidden)
    monkeypatch.setitem(sys.modules,'esg_pipeline.windows_secret_input',types.SimpleNamespace(read_secret=lambda prompt:'synthetic-secret'))
    assert providers.hidden('Fixture: ')=='synthetic-secret'

@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def deny(*a,**k):raise AssertionError('HOTFIX_NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket.socket,'connect',deny)
    monkeypatch.setattr(socket,'create_connection',deny)

class Console:
    def __init__(self,value='тестовый synthetic secret',error=None):self.mode=0x207;self.original=self.mode;self.value=value;self.error=error;self.output=[];self.modes=[];self.closed=False
    def get_mode(self):return self.mode
    def set_mode(self,mode):self.mode=mode;self.modes.append(mode)
    def write(self,text):self.output.append(text)
    def read_line(self):
        assert not self.mode&4 and self.mode&2 and self.mode&1 and not self.mode&0x200
        if self.error:raise self.error
        return self.value
    def close(self):self.closed=True

def test_windows_console_no_echo_and_mode_restored():
    from esg_pipeline.windows_secret_input import read_secret
    c=Console();assert read_secret('Secret: ',console=c)==c.value
    assert c.output==['Secret: ','\r\n'] and c.mode==c.original and c.closed
    assert c.value not in ''.join(c.output)

@pytest.mark.parametrize('error',[KeyboardInterrupt(),EOFError(),OSError('synthetic input error')])
def test_windows_console_restores_after_cancel_or_error(error):
    from esg_pipeline.windows_secret_input import read_secret
    c=Console(error=error)
    with pytest.raises(type(error)):read_secret('Secret: ',console=c)
    assert c.mode==c.original and c.closed and c.value not in ''.join(c.output)

def test_windows_input_failure_no_plaintext_fallback(monkeypatch):
    import esg_pipeline.windows_secret_input as win
    monkeypatch.setattr(sys,'platform','win32')
    def fail(*a,**k):raise OSError('SYNTHETIC_PRIVATE_ERROR')
    monkeypatch.setattr(win,'read_secret',fail)
    monkeypatch.setattr(providers.getpass,'getpass',lambda *a:pytest.fail('INSECURE_FALLBACK'))
    with pytest.raises(providers.ProviderError) as exc:providers.hidden('Secret: ')
    assert str(exc.value)=='WINDOWS_SECURE_INPUT_UNAVAILABLE_OR_CANCELLED'

def test_windows_init_and_all_secret_names(ws,monkeypatch,capsys):
    from hse_v6_secrets.vault import ENV_MASTER,SecretVault
    import esg_pipeline.windows_secret_input as win
    monkeypatch.setattr(sys,'platform','win32');monkeypatch.delenv(ENV_MASTER,raising=False)
    answers=iter(['SYNTHETIC_MASTER']*2);prompts=[]
    def input_(prompt):prompts.append(prompt);return next(answers)
    monkeypatch.setattr(win,'read_secret',input_)
    assert providers.secrets(ws,'init')['status']=='INITIALIZED';assert ENV_MASTER not in providers.os.environ
    names=[k for keys in providers.KEYS.values() for k in keys]
    answers=iter(x for key in names for x in ['SYNTHETIC_MASTER','SYNTHETIC_VALUE_'+key])
    for key in names:assert providers.secrets(ws,'set',key)==dict(status='STORED',name=key)
    assert ENV_MASTER not in providers.os.environ
    monkeypatch.setenv(ENV_MASTER,'SYNTHETIC_MASTER');vault=SecretVault(ws/'runtime/secrets_vault.enc')
    for key in names:assert vault.get(key)=='SYNTHETIC_VALUE_'+key
    captured=capsys.readouterr();raw=(ws/'runtime/secrets_vault.enc').read_text()
    assert 'SYNTHETIC_MASTER' not in raw+captured.out+captured.err
    assert 'SYNTHETIC_VALUE_' not in raw+captured.out+captured.err
    assert not list(ws.rglob('*.tmp'))

def test_registered_import_reuses_same_id_and_validates(ws):
    source=ws/'input.txt';source.write_text('SYNTHETIC');aid=product.register_import(ws,source,'FIXTURE');assert product.register_import(ws,source,'OTHER_ROLE')==aid
    f=product.Foundation(ws/'runtime',ws/'v6/database/registry.sql')
    try:dest=product.checked_path(f,aid)
    finally:f.registry.close()
    dest.chmod(0o644);dest.write_text('tampered')
    with pytest.raises(ValueError,match='ARTIFACT_HASH_MISMATCH'):product.register_import(ws,source,'FIXTURE')
    assert dest.read_text()=='tampered'

def test_orphan_mismatch_fails_without_overwrite_or_registration(ws):
    source,dest=orphan(ws);dest.chmod(0o644);dest.write_bytes(b'different');before=dest.stat().st_mtime_ns
    with pytest.raises(ValueError,match='ORPHAN_ARTIFACT_HASH_MISMATCH'):product.register_import(ws,source,'FIXTURE')
    assert dest.read_bytes()==b'different' and dest.stat().st_mtime_ns==before
    f=product.Foundation(ws/'runtime',ws/'v6/database/registry.sql')
    try:assert not f.registry.query_all('SELECT * FROM artifacts')
    finally:f.registry.close()

@pytest.mark.parametrize('kind',['directory','symlink','parent_symlink'])
def test_nonregular_or_redirected_destination_rejected(ws,kind):
    source=ws/'input.txt';source.write_text('SYNTHETIC');dest=ws/'runtime/artifacts'/file_sha256(source)/source.name
    if kind=='directory':dest.mkdir(parents=True)
    elif kind=='symlink':
        dest.parent.mkdir();dest.symlink_to(source)
    else:
        outside=ws/'outside';outside.mkdir();dest.parent.symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError,match='IMMUTABLE_'):product.register_import(ws,source,'FIXTURE')
    assert source.read_text()=='SYNTHETIC'

def test_orphan_source_is_destination_supported(ws):
    source,dest=orphan(ws);aid=product.register_import(ws,dest,'RFSD_OPERATOR_PARTITION');assert product.register_import(ws,dest,'RFSD_OPERATOR_PARTITION')==aid

def test_retry_after_freeze_before_registry_failure(ws,monkeypatch):
    source=ws/'input.txt';source.write_text('SYNTHETIC');original=product.Foundation.register_existing_artifact
    def crash(*a,**k):raise RuntimeError('SIMULATED_COMMIT_FAILURE')
    monkeypatch.setattr(product.Foundation,'register_existing_artifact',crash)
    with pytest.raises(RuntimeError,match='SIMULATED_COMMIT_FAILURE'):product.register_import(ws,source,'FIXTURE')
    dest=ws/'runtime/artifacts'/file_sha256(source)/source.name;before=dest.stat().st_mtime_ns
    monkeypatch.setattr(product.Foundation,'register_existing_artifact',original)
    aid=product.register_import(ws,source,'FIXTURE');assert product.register_import(ws,source,'FIXTURE')==aid and dest.stat().st_mtime_ns==before

def test_windows_separator_lookup_preserves_existing_id(ws,monkeypatch):
    source=ws/'input.txt';source.write_text('SYNTHETIC');aid=product.register_import(ws,source,'FIXTURE');f=product.Foundation(ws/'runtime',ws/'v6/database/registry.sql')
    try:f.registry.execute("UPDATE artifacts SET path=replace(path,'/',char(92)) WHERE artifact_id=?",(aid,))
    finally:f.registry.close()
    # Simulate Windows path resolution only; exercise the real SQL lookup on Linux.
    checked=product.checked_path;calls=[]
    def windows_checked(f,key):
        row=f.registry.query_one('SELECT path,sha256 FROM artifacts WHERE artifact_id=?',(key,));p=f.runtime/row['path'].replace('\\','/');assert file_sha256(p)==row['sha256'];calls.append(key);return p
    monkeypatch.setattr(product,'checked_path',windows_checked)
    assert product.register_import(ws,source,'FIXTURE')==aid and calls==[aid]

def test_rfsd_pin_repeated_after_orphan_and_downstream_failure_cache_reused(ws,monkeypatch):
    from esg_pipeline import live_workflow as live,operator_service as op
    from esg_pipeline.control_read import Reader
    from test_live_sources import stable_fixture,cohort,store,fake
    raw,catalog=stable_fixture(ws);destination=ws/'runtime/artifacts'/file_sha256(raw)/raw.name;product.freeze_file(raw,destination)
    original=op.register_import;calls=[];attempted=[]
    def fail_pin(root,source,kind):
        if kind=='RFSD_OPERATOR_PARTITION':attempted.append(True);raise RuntimeError('SYNTHETIC_DOWNSTREAM_FAILURE_AFTER_DADATA')
        return original(root,source,kind)
    def transport(provider,payload,headers):calls.append(provider);return fake(provider,payload,headers)
    inp=cohort(ws);s1=store(ws,transport);monkeypatch.setattr(op,'register_import',fail_pin)
    with pytest.raises(RuntimeError,match='SYNTHETIC_DOWNSTREAM_FAILURE_AFTER_DADATA'):live.run(ws,inp,shadow=True,store=s1)
    assert attempted and calls==['dadata'] and s1.counts['yandexgpt']['requested']==0
    monkeypatch.setattr(op,'register_import',original)
    s2=store(ws,transport);result=live.run(ws,inp,shadow=True,store=s2);assert result['qg']['status']!='FAIL'
    assert s2.counts['dadata']['requested']==0 and s2.counts['dadata']['cached']==1 and calls.count('dadata')==1
    # Yandex only becomes callable after authorization; assertions below bind actual artifact inputs.
    if s2.counts['yandexgpt']['requested']:
        bundles=Reader(ws).query("SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name='snapshot_descriptions' AND o.output_role='input_bundles'",(result['run_id'],))
        for line in Reader(ws).content(bundles[0]['artifact_id']).decode().splitlines():assert json.loads(line)['facts']
    s3=store(ws,transport);again=live.retry(ws,result['run_id'],shadow=True,store=s3);assert again['qg']['status']!='FAIL';assert sum(c['requested'] for c in s3.counts.values())==0
    aid=original(ws,raw,'RFSD_OPERATOR_PARTITION');assert original(ws,destination,'RFSD_OPERATOR_PARTITION')==aid
