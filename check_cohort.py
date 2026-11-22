from pathlib import Path
import sqlite3,json,hashlib
from esg_pipeline.description_stage import append_descriptions
B=Path(__file__).resolve().parent.parent;O=B/'description_integration';old=B/'d01_fix/runtime';runtime=O/'runtime_final'
runtime.mkdir(exist_ok=True)
sha=lambda p:hashlib.file_digest(Path(p).open('rb'),'sha256').hexdigest()
watch=[old/'pipeline_registry.sqlite',B/'d01_fix/results/v2_snapshot.jsonl',B/'d01_fix/results/policy_policy_snapshot.json',B/'d01_fix/results/policy_input_bundle.json']
before={str(p):sha(p) for p in watch}
with sqlite3.connect(f'file:{old}/pipeline_registry.sqlite?mode=ro',uri=True) as src,sqlite3.connect(runtime/'pipeline_registry.sqlite') as dst:src.backup(dst)
with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
 for aid,path in c.execute('select artifact_id,path from artifacts').fetchall():
  if not Path(path).is_absolute():c.execute('update artifacts set path=? where artifact_id=?',(str(old/path),aid))
 releases_before=c.execute('select * from releases').fetchall()
class NeverCalled:
 from types import SimpleNamespace
 cfg=SimpleNamespace(model_uri='NO_LIVE_CALL_EXPECTED',temperature=0,max_tokens=900)
 def complete(self,*args):raise AssertionError('Backend must not be called for blocked input')
run=json.loads((B/'d01_fix/results/run_manifest.json').read_text())['run_id']
a=append_descriptions(run,runtime,O/'v6/database/registry.sql',client=NeverCalled())
b=append_descriptions(run,runtime,O/'v6/database/registry.sql',client=NeverCalled())
checks={role:Path(a['outputs'][role]).read_bytes()==Path(b['outputs'][role]).read_bytes() for role in ['input_bundles','artifacts']}
with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:releases_after=c.execute('select * from releases').fetchall()
assert all(checks.values()) and all(sha(p)==h for p,h in before.items()) and releases_before==releases_after
assert a['summary']['statuses']=={'BLOCKED_NO_AUTHORIZED_FACTS':445}
result=dict(first=a,repeat=b,byte_identical=checks,upstream_unchanged=True,release_rows_unchanged=True,live_yandex_calls=0)
(O/'cohort_check.json').write_text(json.dumps(result,indent=2));print(json.dumps(dict(summary=a['summary'],checks=checks),indent=2))
