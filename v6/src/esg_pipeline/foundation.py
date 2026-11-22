from __future__ import annotations
from pathlib import Path
import csv
import json
import shutil

from .registry import Registry
from .util import atomic_write_text, file_sha256, new_id, utc_now

RUN_STATUSES = {'PENDING','RUNNING','WAITING_INPUT','SUCCEEDED','SUCCEEDED_WITH_REVIEW','FAILED','CANCELLED'}
STAGE_STATUSES = {'PENDING','RUNNING','WAITING_INPUT','SUCCEEDED','SUCCEEDED_WITH_REVIEW','FAILED','SKIPPED','CANCELLED'}
RELEASE_STATUSES = {'CANDIDATE','APPROVED','REJECTED','RETIRED'}


class Foundation:
    def __init__(self, runtime: Path, ddl_path: Path):
        self.runtime = Path(runtime)
        self.runtime.mkdir(parents=True, exist_ok=True)
        for d in ('runs','releases','inbox','cache'):
            (self.runtime / d).mkdir(exist_ok=True)
        self.registry = Registry(self.runtime/'pipeline_registry.sqlite', ddl_path)

    def create_run(self, *, code_version: str, config_hash: str, parent_run_id: str|None=None, notes: str|None=None) -> str:
        run_id = 'RUN_' + utc_now().replace(':','').replace('-','').replace('+','_').replace('.','_')
        if self.registry.query_one('SELECT 1 FROM pipeline_runs WHERE run_id=?', (run_id,)):
            run_id += '_' + new_id('X')[-8:]
        self.registry.execute(
            'INSERT INTO pipeline_runs(run_id,parent_run_id,created_at,status,code_version,config_hash,notes) VALUES(?,?,?,?,?,?,?)',
            (run_id,parent_run_id,utc_now(),'PENDING',code_version,config_hash,notes),
        )
        (self.runtime/'runs'/run_id).mkdir(parents=True)
        return run_id

    def set_run_status(self, run_id: str, status: str):
        if status not in RUN_STATUSES:
            raise ValueError(status)
        self.registry.execute('UPDATE pipeline_runs SET status=? WHERE run_id=?', (status,run_id))

    def start_stage(self, run_id: str, stage_name: str, *, code_version: str, config_hash: str, policy_version: str|None=None) -> str:
        row = self.registry.query_one('SELECT COALESCE(MAX(attempt),0) AS m FROM stage_runs WHERE run_id=? AND stage_name=?',(run_id,stage_name))
        attempt = int(row['m']) + 1
        stage_run_id = new_id('STAGE')
        self.registry.execute(
            'INSERT INTO stage_runs(stage_run_id,run_id,stage_name,attempt,status,started_at,code_version,config_hash,policy_version) VALUES(?,?,?,?,?,?,?,?,?)',
            (stage_run_id,run_id,stage_name,attempt,'RUNNING',utc_now(),code_version,config_hash,policy_version),
        )
        self.set_run_status(run_id, 'RUNNING')
        attempt_dir = self.runtime/'runs'/run_id/stage_name/f'attempt_{attempt:03d}'
        (attempt_dir/'outputs').mkdir(parents=True, exist_ok=False)
        (attempt_dir/'reports').mkdir()
        return stage_run_id

    def _stage_row(self, stage_run_id: str):
        row = self.registry.query_one('SELECT * FROM stage_runs WHERE stage_run_id=?',(stage_run_id,))
        if not row:
            raise KeyError(stage_run_id)
        return row

    def stage_dir(self, stage_run_id: str) -> Path:
        r = self._stage_row(stage_run_id)
        return self.runtime/'runs'/r['run_id']/r['stage_name']/f"attempt_{int(r['attempt']):03d}"

    def register_existing_artifact(self, path: Path, artifact_type: str, *, stage_run_id: str|None=None, row_count: int|None=None, schema_name: str|None=None, schema_version: str|None=None) -> str:
        path = Path(path).resolve()
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(path)
        rel = str(path.relative_to(self.runtime.resolve())) if self.runtime.resolve() in path.parents else str(path)
        if self.registry.query_one('SELECT 1 FROM artifacts WHERE path=?',(rel,)):
            raise ValueError(f'artifact path already registered: {rel}')
        artifact_id = new_id('ART')
        self.registry.execute(
            'INSERT INTO artifacts(artifact_id,artifact_type,path,sha256,size_bytes,row_count,schema_name,schema_version,created_at,created_by_stage_run_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
            (artifact_id,artifact_type,rel,file_sha256(path),path.stat().st_size,row_count,schema_name,schema_version,utc_now(),stage_run_id),
        )
        return artifact_id

    def ingest_file(self, run_id: str, source: Path, *, artifact_type: str='RAW_INPUT') -> str:
        source = Path(source)
        dst_dir = self.runtime/'runs'/run_id/'00_intake'/'attempt_001'/'outputs'
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir/source.name
        if dst.exists():
            raise FileExistsError(dst)
        shutil.copy2(source,dst)
        return self.register_existing_artifact(dst, artifact_type)

    def attach_input(self, stage_run_id: str, artifact_id: str, role: str):
        self.registry.execute('INSERT INTO stage_inputs(stage_run_id,artifact_id,input_role) VALUES(?,?,?)',(stage_run_id,artifact_id,role))

    def attach_output(self, stage_run_id: str, artifact_id: str, role: str):
        self.registry.execute('INSERT INTO stage_outputs(stage_run_id,artifact_id,output_role) VALUES(?,?,?)',(stage_run_id,artifact_id,role))

    def finish_stage(self, stage_run_id: str, status: str='SUCCEEDED', error_summary: str|None=None):
        if status not in STAGE_STATUSES:
            raise ValueError(status)
        self.registry.execute('UPDATE stage_runs SET status=?,finished_at=?,error_summary=? WHERE stage_run_id=?',(status,utc_now(),error_summary,stage_run_id))

    def fail_stage(self, stage_run_id: str, error_summary: str):
        self.finish_stage(stage_run_id,'FAILED',error_summary)

    def add_quality_check(self, scope_type: str, scope_id: str, check_name: str, status: str, details: dict|None=None) -> str:
        check_id = new_id('QG')
        self.registry.execute(
            'INSERT INTO quality_checks(check_id,scope_type,scope_id,check_name,status,details_json,created_at) VALUES(?,?,?,?,?,?,?)',
            (check_id,scope_type,scope_id,check_name,status,json.dumps(details or {},ensure_ascii=False),utc_now()),
        )
        return check_id

    def create_release(self, run_id: str, *, quality_gate_status: str, manifest_path: Path, notes: str|None=None) -> str:
        if quality_gate_status not in {'PASS','FAIL','REVIEW'}:
            raise ValueError(quality_gate_status)
        release_id = 'REL_' + new_id('R')[-12:]
        self.registry.execute(
            'INSERT INTO releases(release_id,run_id,status,created_at,quality_gate_status,manifest_path,notes) VALUES(?,?,?,?,?,?,?)',
            (release_id,run_id,'CANDIDATE',utc_now(),quality_gate_status,str(manifest_path),notes),
        )
        return release_id

    def approve_release(self, release_id: str):
        rel = self.registry.query_one('SELECT * FROM releases WHERE release_id=?',(release_id,))
        if not rel:
            raise KeyError(release_id)
        if rel['quality_gate_status'] != 'PASS':
            raise ValueError('cannot approve release without QG PASS')
        now = utc_now()
        current = self.registry.query_one("SELECT value FROM registry_state WHERE key='CURRENT_RELEASE'")
        if current and current['value'] != release_id:
            self.registry.execute("UPDATE releases SET status='RETIRED' WHERE release_id=? AND status='APPROVED'",(current['value'],))
        self.registry.execute("UPDATE releases SET status='APPROVED',approved_at=? WHERE release_id=?",(now,release_id))
        self.registry.execute("INSERT INTO registry_state(key,value,updated_at) VALUES('CURRENT_RELEASE',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",(release_id,now))
        atomic_write_text(self.runtime/'CURRENT_RELEASE.txt', release_id+'\n')

    def rollback_to_release(self, release_id: str):
        rel = self.registry.query_one('SELECT * FROM releases WHERE release_id=?',(release_id,))
        if not rel or rel['quality_gate_status'] != 'PASS':
            raise ValueError('rollback target must exist and have QG PASS')
        self.approve_release(release_id)

    @staticmethod
    def count_csv_rows(path: Path) -> int:
        with Path(path).open('r',encoding='utf-8-sig',newline='') as f:
            return max(sum(1 for _ in csv.reader(f))-1,0)
