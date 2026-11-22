"""R1 control primitives, using the existing V6 registry. No network/generation."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import shutil
import stat
import zipfile
from .foundation import Foundation
from .util import file_sha256

VERSION = 'PRODUCTIZATION_R3'

# Exact SHA-pinned, reviewed code-only overlay from 2026-11-21 RC.
# Preserve the original CURRENT_BASELINE.json and historical V2/R3/encoding pins.
# No policy, schema or evidentiary promotion is permitted by this allowlist.
RC_VERIFIED_SOURCE_DELTAS = {
    'v6/src/esg_pipeline/dadata_evidence.py': ('e31e864e5d27661c1a73fafe80a2fada28b7bf38ab145a8d27d757a66c2c89c5', 'd4882e7e3ebb8944e7285d1fb505ae57f05816e0644eec138a16781eb89c8a6a'),
    'v6/src/esg_pipeline/evidence_policy_stage.py': ('b4c12fa26ebdb9dfd41d2421a243c2f42e0dbd76c13c066a7f4050b4e16b32fc', '595893fea44c75536014ca9f9f731114b194934224bbed4c9b2c85763fda8799'),
    'v6/src/esg_pipeline/snapshot_stage.py': ('29439db82e7de1c28c2366d477e335e489dbeff43887315ce8ca6a29ec50c7fd', 'f005b344440a99842e2523d578af4c57d9a5e01bfccb9da76a0f253c10efe325'),
    'v6/src/esg_pipeline/spark_geo_completion.py': ('0fce36039a548a5ea777b49785aa7d7c69e9d148f7c81b7cdb854fe7a6d7357a', '28d71f325e8219c240f2bd12727017fdb237a064d8d3fd322687084bfeaceaed'),
}

def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n').encode()

def verify_baseline(root):
    root=Path(root); baseline=json.loads((root/'CURRENT_BASELINE.json').read_text(encoding='utf-8'))
    archive=root/'data/immutable/checkpoints'/baseline['baseline_package']
    if file_sha256(archive)!=baseline['sha256']: raise ValueError('BASELINE_ARCHIVE_HASH_MISMATCH')
    delta_path=root/'v6/R3_IMPLEMENTATION_DELTA.json'
    delta=json.loads(delta_path.read_text(encoding='utf-8')) if delta_path.exists() else {'files':{}}
    if delta_path.exists() and delta.get('baseline_sha256')!=baseline['sha256']:raise ValueError('DELTA_BASELINE_HASH_MISMATCH')
    permitted={'v6/src/esg_pipeline/snapshot_stage.py','v6/src/esg_pipeline/evidence_policy_stage.py'}
    if not set(delta['files'])<=permitted:raise ValueError('UNAPPROVED_BASELINE_DELTA')
    encoding_delta=json.loads((root/'v6/WIN_HOTFIX02_ENCODING_DELTA.json').read_text(encoding='utf-8'))['files']
    encoding_permitted={'v6/src/esg_pipeline/evidence_policy_stage.py', 'v6/src/esg_pipeline/rfsd_discover.py', 'v6/src/esg_pipeline/snapshot_stage.py', 'v6/src/esg_pipeline/rfsd_collect_stage.py', 'v6/src/esg_pipeline/rfsd_collect.py', 'v6/src/esg_pipeline/evidence_policy.py', 'v6/src/esg_pipeline/contracts.py'}
    if set(encoding_delta)!=encoding_permitted:raise ValueError('UNAPPROVED_ENCODING_DELTA')
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read('V2_SHA256SUMS.json'))
        for name,sha in manifest.items():
            if hashlib.sha256(z.read(name)).hexdigest()!=sha: raise ValueError('BASELINE_MANIFEST_MISMATCH:'+name)
            # R1 adds modules; original core/policies/schema/tests remain frozen.
            if name.startswith('v6/'):
                patch=delta['files'].get(name)
                if patch and patch['before_sha256']!=sha:raise ValueError('DELTA_BASELINE_MISMATCH:'+name)
                expected=patch['after_sha256'] if patch else sha
                encoding_patch=encoding_delta.get(name)
                if encoding_patch:
                    if encoding_patch['before_sha256']!=expected:raise ValueError('ENCODING_DELTA_BASELINE_MISMATCH:'+name)
                    expected=encoding_patch['after_sha256']
                # Accept only an exact, pre-reviewed code delta layered AFTER the
                # historical R3 and encoding deltas. Fail closed on any other byte.
                if name in RC_VERIFIED_SOURCE_DELTAS:
                    previous_sha, approved_sha = RC_VERIFIED_SOURCE_DELTAS[name]
                    if expected != previous_sha:
                        raise ValueError('RC_DELTA_BASELINE_MISMATCH:'+name)
                    expected = approved_sha
                if file_sha256(root/name)!=expected:raise ValueError('FROZEN_CORE_CHANGED:'+name)
    return {'status':'PASS','files_verified':len(manifest),'sha256':baseline['sha256']}

def initialize(root):
    root=Path(root).resolve(); result=verify_baseline(root)
    for name in ['data/incoming','data/immutable','runtime/registry','runtime/artifacts','runtime/snapshots','runtime/projections','docs','reports']:
        (root/name).mkdir(parents=True,exist_ok=True)
    f=Foundation(root/'runtime',root/'v6/database/registry.sql'); f.registry.close()
    return result

def checked_path(f, artifact_id):
    row=f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(artifact_id,))
    if row is None: raise ValueError('ARTIFACT_NOT_REGISTERED:'+artifact_id)
    p=Path(row['path']);p=p if p.is_absolute() else f.runtime/p
    if not p.is_file() or file_sha256(p)!=row['sha256']: raise ValueError('ARTIFACT_HASH_MISMATCH:'+artifact_id)
    return p

def freeze_file(source, destination):
    """Exclusive copy; never rewrite a registered path, even for equal bytes."""
    source=Path(source);destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    before=file_sha256(source)
    with source.open('rb') as inp,destination.open('xb') as out: shutil.copyfileobj(inp,out)
    if before!=file_sha256(destination) or before!=file_sha256(source): raise ValueError('INPUT_CHANGED_DURING_COPY')
    destination.chmod(0o444)
    return destination

class Orchestrator:
    """Each invocation creates a new run; parent links retain retry history.
    Handlers consume checked artifact refs and return (status, output paths).
    Review/unknown company states do not become stage failures.
    """
    def __init__(self,root):
        self.root=Path(root).resolve(); self.f=Foundation(self.root/'runtime',self.root/'v6/database/registry.sql')
    def execute(self, steps, inputs, parent_run_id=None):
        names=[s['name'] for s in steps]
        if len(set(names))!=len(names): raise ValueError('DUPLICATE_STAGE')
        seen=set()
        for s in steps:
            if not set(s.get('dependencies',[]))<=seen: raise ValueError('INVALID_DEPENDENCY_ORDER')
            seen.add(s['name'])
        if parent_run_id:
            parent=self.f.registry.query_one('SELECT status FROM pipeline_runs WHERE run_id=?',(parent_run_id,))
            if not parent:raise ValueError('UNKNOWN_PARENT')
            if parent['status'] in {'RUNNING','PENDING'}:raise ValueError('PARENT_INCOMPLETE_RECONCILE_FIRST')
        for aid in inputs.values():checked_path(self.f,aid)
        run=self.f.create_run(code_version=VERSION,config_hash=hashlib.sha256(canonical(names)).hexdigest(),parent_run_id=parent_run_id)
        states={};refs=dict(inputs)
        for spec in steps:
            name=spec['name']
            sid=self.f.start_stage(run,name,code_version=VERSION,config_hash=hashlib.sha256(canonical(refs)).hexdigest())
            if any(states[d] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'} for d in spec.get('dependencies',[])):
                self.f.finish_stage(sid,'SKIPPED','FAILED_OR_WAITING_DEPENDENCY');states[name]='SKIPPED';continue
            try:
                selected={key:refs[key] for key in spec.get('inputs',list(refs))}
                paths={key:checked_path(self.f,aid) for key,aid in selected.items()}
                for key,aid in selected.items():self.f.attach_input(sid,aid,key)
                status,outputs=spec['handler'](paths,self.f.stage_dir(sid)/'outputs',selected)
                if status not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW','FAILED','WAITING_INPUT'}:raise ValueError('INVALID_HANDLER_STATUS')
                for role,path in outputs.items():
                    path=Path(path).resolve()
                    if not path.is_relative_to((self.f.stage_dir(sid)/'outputs').resolve()):raise ValueError('OUTPUT_OUTSIDE_ATTEMPT')
                    path.chmod(0o444)
                    aid=self.f.register_existing_artifact(path,role.upper(),stage_run_id=sid)
                    self.f.attach_output(sid,aid,role);refs[role]=aid
                for aid in selected.values():checked_path(self.f,aid)
                self.f.add_quality_check('STAGE_RUN',sid,'R1_STAGE_COMPLETION','FAIL' if status=='FAILED' else 'REVIEW' if status in {'WAITING_INPUT','SUCCEEDED_WITH_REVIEW'} else 'PASS',{'status':status})
                self.f.finish_stage(sid,status);states[name]=status
            except Exception as exc:
                self.f.add_quality_check('STAGE_RUN',sid,'R1_STAGE_COMPLETION','FAIL',{'error':str(exc)})
                import traceback
                (self.f.stage_dir(sid)/'reports'/'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
                self.f.fail_stage(sid,str(exc));states[name]='FAILED'
        status='FAILED' if 'FAILED' in states.values() else 'WAITING_INPUT' if 'WAITING_INPUT' in states.values() else 'SUCCEEDED_WITH_REVIEW' if 'SUCCEEDED_WITH_REVIEW' in states.values() else 'SUCCEEDED'
        self.f.set_run_status(run,status)
        return {'run_id':run,'status':status,'stages':states,'artifacts':refs}
    def close(self):self.f.registry.close()

def register_import(root, source, artifact_type):
    """Reuse or adopt only the exact content-addressed regular immutable file.

    A crash after exclusive freeze but before registry commit leaves a valid
    orphan. Never remove/overwrite it. Path lookup accepts Windows separators
    in portable checkpoint registries; existing rows/IDs are retained.
    """
    from .operations import exclusive_lock
    root=Path(root).resolve();source=Path(source)
    f=Foundation(root/'runtime',root/'v6/database/registry.sql')
    try:
        sha=file_sha256(source);dest=f.runtime/'artifacts'/sha/source.name
        def validate_path():
            for path in (f.runtime/'artifacts',dest.parent,dest):
                try:info=path.lstat()
                except FileNotFoundError:continue
                if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
                    raise ValueError('IMMUTABLE_PATH_LINK_FORBIDDEN')
                if path==dest and not stat.S_ISREG(info.st_mode):raise ValueError('IMMUTABLE_DESTINATION_NOT_REGULAR')
            if dest.resolve()!=dest or dest.parent.name!=sha:raise ValueError('IMMUTABLE_PATH_MISMATCH')
        validate_path()
        with exclusive_lock(f.runtime/'import_locks'/(sha+'.lock')):
            validate_path()
            rel=dest.relative_to(f.runtime).as_posix()
            found=f.registry.query_all("SELECT artifact_id,sha256 FROM artifacts WHERE replace(path,char(92),'/')=?",(rel,))
            if len(found)>1:raise ValueError('AMBIGUOUS_ARTIFACT_PATH')
            if found:
                row=found[0]
                if row['sha256']!=sha:raise ValueError('ARTIFACT_CONTENT_ADDRESS_MISMATCH')
                checked_path(f,row['artifact_id'])
                return row['artifact_id']
            if not dest.exists():freeze_file(source,dest)
            validate_path()
            if file_sha256(dest)!=sha or file_sha256(source)!=sha:
                raise ValueError('ORPHAN_ARTIFACT_HASH_MISMATCH')
            # Also completes a freeze interrupted before its final chmod.
            dest.chmod(0o444)
            aid=f.register_existing_artifact(dest,artifact_type)
            checked_path(f,aid)
            return aid
    finally:f.registry.close()

def description_input_handler(paths,out,refs):
    from .description_builder import DescriptionInputBuilder
    seed=json.loads(paths['reference'].read_text(encoding='utf-8').splitlines()[0]) if 'reference' in paths else {'snapshot_artifact':{'artifact_id':refs['snapshot'],'sha256':file_sha256(paths['snapshot'])},'policy_artifact':{'artifact_id':refs['policy'],'sha256':file_sha256(paths['policy'])}}
    snapshot_sha=file_sha256(paths['snapshot'])
    if seed['snapshot_artifact']['sha256']!=snapshot_sha:raise ValueError('SNAPSHOT_REFERENCE_MISMATCH')
    builder=DescriptionInputBuilder(json.loads(paths['policy'].read_text(encoding='utf-8')),json.loads(paths['bundle'].read_text(encoding='utf-8')),seed['snapshot_artifact'],seed['policy_artifact'])
    rows=[json.loads(s) for s in paths['snapshot'].read_text(encoding='utf-8').splitlines()]
    values=[builder.build(r) for r in sorted(rows,key=lambda r:r['company_candidate_id'])]
    a=b''.join(canonical(v) for v in values)
    b=b''.join(canonical(builder.build(r)) for r in sorted(rows,key=lambda r:r['company_candidate_id']))
    if a!=b:raise ValueError('NONDETERMINISTIC_INPUT')
    (out/'input_bundles.jsonl').write_bytes(a)
    summary={'companies':len(values),'authorized_companies':sum(bool(v['facts']) for v in values),'blocked_companies':sum(not v['facts'] for v in values),'byte_identical_repeat':True,'generation':'NOT_AUTHORIZED','yandex_calls':0,'input_sha256':hashlib.sha256(a).hexdigest()}
    (out/'summary.json').write_bytes(canonical(summary))
    return 'SUCCEEDED_WITH_REVIEW' if summary['blocked_companies'] else 'SUCCEEDED',{'description_inputs':out/'input_bundles.jsonl','description_summary':out/'summary.json'}

def replay(root,parent=None):
    root=Path(root);initialize(root)
    paths={'snapshot':root/'validation/immutable_inputs/v2_snapshot.jsonl','policy':root/'validation/immutable_inputs/policy_policy_snapshot.json','bundle':root/'validation/immutable_inputs/policy_input_bundle.json','reference':root/'validation/first/input_bundles.jsonl'}
    refs={k:register_import(root,v,'IMPORTED_'+k.upper()) for k,v in paths.items()}
    o=Orchestrator(root)
    try:return o.execute([{'name':'description_authorization_input_only','handler':description_input_handler}],refs,parent)
    finally:o.close()

def run_existing_shadow(root,input_file,parent=None):
    """Offline CSV chain through existing Phase11. No bulk XML apply or enrichment.
    Existing append functions own business rules, dependency refs and QGs.
    """
    from .phase01 import run_phase01
    from .phase02 import append_phase02_shadow
    from .phase03 import append_phase03_shadow
    from .phase04 import append_phase04_shadow
    from .phase05 import append_phase05_shadow
    from .phase06 import append_phase06_shadow
    from .phase07 import append_phase07_shadow
    from .phase08 import append_phase08_shadow
    from .phase09 import append_phase09_shadow
    from .phase10 import append_phase10_shadow
    from .geo_approval import append_phase11_shadow
    root=Path(root).resolve();initialize(root);runtime=root/'runtime';ddl=root/'v6/database/registry.sql'
    result=run_phase01(Path(input_file),runtime,ddl,parent_run_id=parent,notes='R1 offline CSV shadow; no new source evidence')
    f=Foundation(runtime,ddl)
    try:
        run=result['run_id']
        for append in [append_phase02_shadow,append_phase03_shadow,append_phase04_shadow,append_phase05_shadow,append_phase06_shadow,append_phase07_shadow,append_phase08_shadow,append_phase09_shadow,append_phase10_shadow,append_phase11_shadow]:
            if f.registry.query_one('SELECT status FROM pipeline_runs WHERE run_id=?',(run,))['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:break
            for a in f.registry.query_all('SELECT a.artifact_id FROM artifacts a JOIN stage_runs s ON a.created_by_stage_run_id=s.stage_run_id WHERE s.run_id=?',(run,)):checked_path(f,a['artifact_id']).chmod(0o444)
            append(run,runtime,ddl)
        for a in f.registry.query_all('SELECT a.artifact_id FROM artifacts a JOIN stage_runs s ON a.created_by_stage_run_id=s.stage_run_id WHERE s.run_id=?',(run,)):checked_path(f,a['artifact_id']).chmod(0o444)
        return dict(f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run,)))
    finally:f.registry.close()
