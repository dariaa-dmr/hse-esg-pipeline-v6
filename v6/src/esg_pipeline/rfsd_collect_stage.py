"""Registered V6 repeatable RFSD stage; explicit opt-in online discovery."""
import argparse
import csv
import json
from pathlib import Path
from .foundation import Foundation
from .rfsd import digest
from .rfsd_collect import collect, sha
from .rfsd_discover import discover
from .util import atomic_write_text


def append_collection(run_id, runtime, ddl_path, *, catalog_path=None, metadata_template=None,
                      verified_path=None, target_year, cache):
    if (catalog_path is None) == (metadata_template is None):
        raise ValueError('choose catalog or discovery metadata template')
    runtime=Path(runtime).resolve()
    f=Foundation(runtime, ddl_path)
    stage=None
    network_log=[]
    config=None
    previous=None
    try:
        run=f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,))
        if not run or run['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW','FAILED'}:
            raise ValueError('successful upstream run required')
        art=f.registry.query_one("""SELECT a.*, sr.status AS stage_status FROM artifacts a
          JOIN stage_outputs so ON a.artifact_id=so.artifact_id
          JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
          WHERE sr.run_id=? AND sr.stage_name='05_company_resolution_shadow'
          AND so.output_role='candidates' ORDER BY sr.attempt DESC LIMIT 1""",(run_id,))
        if not art or art['stage_status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('successful Phase05 candidates required')
        path=Path(art['path']);path=path if path.is_absolute() else runtime/path
        if sha(path)!=art['sha256']:
            raise ValueError('upstream integrity failure')
        with path.open(encoding='utf-8-sig',newline='') as h:
            companies=list(csv.DictReader(h))
        policy_path=Path(__file__).resolve().parents[2]/'policies/financial_projection_v1.json'
        from .financial_projection import POLICY
        if json.loads(policy_path.read_text(encoding='utf-8')) != POLICY:
            raise ValueError('financial policy does not match implemented version')
        code_hash=digest({name:sha(Path(__file__).with_name(name)) for name in ('rfsd.py','rfsd_collect.py','rfsd_collect_stage.py','rfsd_discover.py','financial_projection.py','rfsd_retry.py','contracts.py')})
        config=dict(financial_schema_sha256=sha(Path(__file__).resolve().parents[2]/'schemas/financial_projection_v1.schema.json'), code_hash=code_hash, upstream_sha256=art['sha256'], policy_sha256=sha(policy_path), target_year=target_year,mode='discovery' if metadata_template else 'catalog',
                    source_sha256=sha(metadata_template or catalog_path),
                    verified_sha256=sha(verified_path) if verified_path else None)
        if run['status']=='FAILED':
            latest=f.registry.query_all("""SELECT s.* FROM stage_runs s WHERE s.run_id=?
                AND s.attempt=(SELECT MAX(t.attempt) FROM stage_runs t WHERE t.run_id=s.run_id AND t.stage_name=s.stage_name)""",(run_id,))
            failed=[r for r in latest if r['status']=='FAILED']
            if len(failed)!=1 or failed[0]['stage_name']!='rfsd_repeatable_collection' or any(r['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW','FAILED','SKIPPED'} for r in latest):
                raise ValueError('retry requires RFSD-only technical failure')
            previous=failed[0]
            if previous['config_hash']!=digest(config):
                raise ValueError('changed input/code/policy requires a new run')
            old_dir=f.stage_dir(previous['stage_run_id'])
            summary_path=old_dir/'outputs/summary.json'
            failure=json.loads((summary_path if summary_path.exists() else old_dir/'reports/error.json').read_text(encoding='utf-8'))
            if not failure.get('retryable_failure'):
                raise ValueError('nontechnical failure requires correction and a new run')
            for item in f.registry.query_all("SELECT a.* FROM artifacts a JOIN stage_inputs si ON a.artifact_id=si.artifact_id WHERE si.stage_run_id=? AND si.input_role!='raw_partition'",(previous['stage_run_id'],)):
                input_path=Path(item['path']);input_path=input_path if input_path.is_absolute() else runtime/input_path
                if sha(input_path)!=item['sha256']:
                    raise ValueError('previous attempt input integrity failure')
        stage=f.start_stage(run_id,'rfsd_repeatable_collection',code_version='rfsd-collection-1-candidate',
                            config_hash=digest(config),policy_version='LATEST_AVAILABLE_V1')
        directory=f.stage_dir(stage)
        (directory/'inputs').mkdir()
        inputs=[art['artifact_id']];outputs=[]
        f.attach_input(stage,art['artifact_id'],'company_candidates')
        def snapshot(data,name,role):
            dest=directory/'inputs'/name
            dest.write_bytes(data)
            aid=f.register_existing_artifact(dest,'RFSD_COLLECTION_INPUT',stage_run_id=stage)
            f.attach_input(stage,aid,role);inputs.append(aid)
            return dest
        policy_bytes=policy_path.read_bytes()
        import hashlib
        if hashlib.sha256(policy_bytes).hexdigest()!=config['policy_sha256']:
            raise ValueError('financial policy changed during snapshot')
        snapshot(policy_bytes,'financial_projection_policy.json','financial_policy')
        raw=Path(metadata_template or catalog_path).read_bytes()
        import hashlib
        if hashlib.sha256(raw).hexdigest()!=config['source_sha256']:
            raise ValueError('configuration changed during snapshot')
        snapshot(raw,'discovery_template.json' if metadata_template else 'original_catalog.json','configuration')
        if previous and (f.stage_dir(previous['stage_run_id'])/'inputs/catalog.json').exists():
            catalog=json.loads((f.stage_dir(previous['stage_run_id'])/'inputs/catalog.json').read_text(encoding='utf-8'))
        elif metadata_template:
            catalog=discover(json.loads(raw), network_log)
        else:
            catalog=json.loads(raw)
            for entry in catalog['partitions']:
                if entry.get('path'):
                    entry['path']=str((Path(catalog_path).resolve().parent/entry['path']).resolve())
        pinned=snapshot(json.dumps(catalog,ensure_ascii=False,sort_keys=True).encode(),'catalog.json','pinned_catalog')
        verified=[]
        if verified_path:
            data=Path(verified_path).read_bytes()
            if hashlib.sha256(data).hexdigest()!=config['verified_sha256']:
                raise ValueError('verified snapshot changed')
            snapshot(data,'verified.jsonl','verified_revenue')
            verified=[json.loads(s) for s in data.decode().splitlines() if s.strip()]
        result=collect(pinned,companies,verified,cache,target_year,network_log)
        for record in result['acquisition_log']:
            if record['status']=='READ':
                entry=next(e for e in catalog['partitions'] if e['sha256']==record['sha256'])
                cached=Path(cache)/(entry['sha256']+'.'+entry['format'])
                if sha(cached)!=entry['sha256']:
                    raise ValueError('raw cache changed during collection')
                resolved=cached.resolve()
                registered_path=str(resolved.relative_to(runtime)) if runtime in resolved.parents else str(resolved)
                existing=f.registry.query_one('SELECT artifact_id,sha256 FROM artifacts WHERE path=?',(registered_path,))
                if existing and existing['sha256']!=entry['sha256']:
                    raise ValueError('registered cache hash mismatch')
                aid=existing['artifact_id'] if existing else f.register_existing_artifact(resolved,'RFSD_RAW_PARTITION',stage_run_id=stage)
                f.attach_input(stage,aid,'raw_partition');inputs.append(aid)
        checks=dict(UPSTREAM_IMMUTABLE=sha(path)==art['sha256'],
                    ACQUISITION_COMPLETE=result['acquisition_complete'],
                    COVERAGE_ACCOUNTED={r['inn'] for r in result['coverage']}=={c['identifier_value'] for c in companies if c.get('identifier_type')=='INN'},
                    FINANCIAL_PROJECTION_ACCOUNTED=len(result['financial_projection'])==len(result['coverage']))
        result['retryable_failure']=result['retryable_failure'] and all(ok for name,ok in checks.items() if name!='ACQUISITION_COMPLETE')
        for name,ok in checks.items():
            f.add_quality_check('STAGE_RUN',stage,name,'PASS' if ok else 'FAIL',{})
        status='FAILED' if not all(checks.values()) else ('SUCCEEDED_WITH_REVIEW' if any(
            r['status'] not in {'VERIFIED','SOURCE_REPORTED'} or r['historical_fallback'] for r in result['coverage']) or any(r['action']=='REVIEW' for r in result['comparisons']) else 'SUCCEEDED')
        paths={}
        for role in ('observations','comparisons','coverage','financial_projection','identity_exclusions','network_log','acquisition_log','diagnostics'):
            rows=result.pop(role)
            dest=directory/'outputs'/(role+'.jsonl')
            atomic_write_text(dest,''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows))
            aid=f.register_existing_artifact(dest,'RFSD_COLLECTION_'+role.upper(),stage_run_id=stage,row_count=len(rows),schema_name='financial_projection' if role=='financial_projection' else None,schema_version='1' if role=='financial_projection' else None)
            f.attach_output(stage,aid,role);outputs.append(aid);paths[role]=str(dest)
        result.update(retry_of_stage_run_id=previous['stage_run_id'] if previous else None, verified_snapshot_supplied=verified_path is not None, stage_run_id=stage,stage_status=status,quality_checks=checks)
        dest=directory/'outputs/summary.json';atomic_write_text(dest,json.dumps(result,ensure_ascii=False,indent=2))
        aid=f.register_existing_artifact(dest,'RFSD_COLLECTION_SUMMARY',stage_run_id=stage)
        f.attach_output(stage,aid,'summary');outputs.append(aid);paths['summary']=str(dest)
        atomic_write_text(directory/'stage_manifest.json',json.dumps(dict(inputs=inputs,outputs=outputs,config=config),indent=2))
        f.finish_stage(stage,status)
        upstream_review=f.registry.query_one("SELECT 1 FROM stage_runs s WHERE s.run_id=? AND s.status='SUCCEEDED_WITH_REVIEW' AND s.attempt=(SELECT MAX(t.attempt) FROM stage_runs t WHERE t.run_id=s.run_id AND t.stage_name=s.stage_name) LIMIT 1",(run_id,))
        f.set_run_status(run_id,'FAILED' if status=='FAILED' else 'SUCCEEDED_WITH_REVIEW' if upstream_review else 'SUCCEEDED')
        return dict(stage_run_id=stage,stage_status=status,outputs=paths,summary=result)
    except Exception as exc:
        if stage:
            from .rfsd_retry import retryable
            f.fail_stage(stage,str(exc));f.set_run_status(run_id,'FAILED')
            atomic_write_text(f.stage_dir(stage)/'reports/error.json',json.dumps(dict(error=str(exc), error_type=type(exc).__name__, retryable_failure=retryable(exc), config_hash=digest(config), acquisition_network_calls=len(network_log), network_log=network_log, downstream_side_effects=0)))
        raise
    finally:
        f.registry.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('run-id','runtime','ddl','cache'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--target-year',required=True,type=int)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--catalog');group.add_argument('--metadata-template')
    p.add_argument('--verified-revenue')
    a=p.parse_args()
    result=append_collection(a.run_id,a.runtime,a.ddl,catalog_path=a.catalog,metadata_template=a.metadata_template,
        verified_path=a.verified_revenue,target_year=a.target_year,cache=a.cache)
    print(json.dumps(result,ensure_ascii=False))
    if result['stage_status']=='FAILED':
        raise SystemExit(2)

if __name__=='__main__':
    main()
