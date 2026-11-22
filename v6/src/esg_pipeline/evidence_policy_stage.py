"""Registered opt-in financial policy projection over immutable v6 inputs."""
import csv,json
from pathlib import Path
from .foundation import Foundation
from .util import file_sha256,atomic_write_text
from .rfsd import digest
from .evidence_adapters import financial_bundle
from .evidence_policy import build_snapshot,CONTRACT,CAPABILITIES
from .spark_fin_staff_bridge import merge_raw_spark_bundle

def append_policy_shadow(run_id,runtime,ddl_path,*,employees_policy_path=None,description_scope_path=None,spark_raw_policy_input_path=None):
    runtime=Path(runtime).resolve();f=Foundation(runtime,ddl_path);stage=None
    try:
        run=f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,))
        if not run or run['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:raise ValueError('successful upstream run required')
        inputs=[]
        def read(stage_name,role,input_role=False,optional=False):
            latest=f.registry.query_one('SELECT * FROM stage_runs WHERE run_id=? AND stage_name=? ORDER BY attempt DESC LIMIT 1',(run_id,stage_name))
            if not latest or latest['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:raise ValueError('successful '+stage_name+' required')
            table='stage_inputs' if input_role else 'stage_outputs';column='input_role' if input_role else 'output_role'
            art=f.registry.query_one(f'SELECT a.* FROM artifacts a JOIN {table} t ON a.artifact_id=t.artifact_id WHERE t.stage_run_id=? AND t.{column}=?',(latest['stage_run_id'],role))
            if not art:
                if optional:return []
                raise ValueError('missing artifact '+role)
            p=Path(art['path']);p=p if p.is_absolute() else runtime/p
            if file_sha256(p)!=art['sha256']:raise ValueError('upstream integrity failure')
            inputs.append(dict(art))
            if p.suffix=='.csv':
                with p.open(encoding='utf-8-sig',newline='') as handle:return list(csv.DictReader(handle))
            if p.suffix=='.json':return json.loads(p.read_text(encoding='utf-8'))
            return [json.loads(s) for s in p.read_text(encoding='utf-8').splitlines() if s.strip()]
        companies=read('05_company_resolution_shadow','candidates')
        collection=read('rfsd_repeatable_collection','summary')
        collection['observations']=read('rfsd_repeatable_collection','observations')
        verified=read('rfsd_repeatable_collection','verified_revenue',True,True)
        bundle=financial_bundle(companies,collection,verified,run_id=run_id,as_of_date=run['created_at'])
        employee_bytes=Path(employees_policy_path).read_bytes() if employees_policy_path else None
        if employee_bytes is not None:
            employee_bundle=json.loads(employee_bytes)
            if set(employee_bundle)!={'metrics','observations','search'}:raise ValueError('employees policy input requires metrics, observations, search')
            if not employee_bundle['metrics'] or any(d[0]!='employees' for d in employee_bundle['metrics']):raise ValueError('employees-only policy input required')
            if any(o['metric']!='employees' for o in employee_bundle['observations']):raise ValueError('employees-only observations required')
            for key in ('metrics','observations','search'):bundle[key].extend(employee_bundle[key])
        spark_bytes=Path(spark_raw_policy_input_path).read_bytes() if spark_raw_policy_input_path else None
        if spark_bytes is not None:
            bundle=merge_raw_spark_bundle(bundle,json.loads(spark_bytes))
        scope_bytes=Path(description_scope_path).read_bytes() if description_scope_path else None
        if scope_bytes is not None:
            scope=json.loads(scope_bytes)
            if set(scope)!={'contract','description_fields'} or scope['contract']!='EXPLICIT_DESCRIPTION_SCOPE_V1':raise ValueError('invalid explicit description scope')
            permitted={tuple(c[2:6]) for c in CAPABILITIES if c[-1]=='VERIFIED'}
            fields=scope['description_fields']
            if not isinstance(fields,list) or any(not isinstance(d,list) or tuple(d) not in permitted or d not in bundle['metrics'] for d in fields):raise ValueError('unsupported description scope dimension')
            bundle['description_fields']=sorted({tuple(d) for d in fields})
            bundle['description_fields']=[list(d) for d in bundle['description_fields']]
        result=build_snapshot(bundle)
        config=dict(input_hashes=sorted(a['sha256'] for a in inputs),as_of_date=run['created_at'],cohort_digest=result['cohort_digest'],registry_digest=digest(CAPABILITIES),code_hashes={n:file_sha256(Path(__file__).with_name(n)) for n in ['evidence_policy.py','evidence_adapters.py','evidence_policy_stage.py','spark_fin_staff_bridge.py','spark_fin_staff_semantics.py']})
        import hashlib
        config['employees_input_sha256']=hashlib.sha256(employee_bytes).hexdigest() if employee_bytes is not None else None
        if scope_bytes is not None:config['description_scope_sha256']=hashlib.sha256(scope_bytes).hexdigest()
        if spark_bytes is not None:config['spark_raw_policy_input_sha256']=hashlib.sha256(spark_bytes).hexdigest()
        previous=f.registry.query_one('SELECT config_hash FROM stage_runs WHERE run_id=? AND stage_name=? ORDER BY attempt DESC LIMIT 1',(run_id,'evidence_policy_v1_1_shadow'))
        if previous and previous['config_hash']!=digest(config):raise ValueError('changed input/code/policy requires a new run')
        stage=f.start_stage(run_id,'evidence_policy_v1_1_shadow',code_version='policy-shadow-1.1',config_hash=digest(config),policy_version=CONTRACT)
        directory=f.stage_dir(stage)
        for a in inputs:f.attach_input(stage,a['artifact_id'],'upstream')
        if employee_bytes is not None:
            p=directory/'employees_policy_input.json';p.write_bytes(employee_bytes)
            aid=f.register_existing_artifact(p,'EMPLOYEES_POLICY_INPUT',stage_run_id=stage);f.attach_input(stage,aid,'employees')
            inputs.append(dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))))
        if spark_bytes is not None:
            p=directory/'spark_raw_policy_input.json';p.write_bytes(spark_bytes)
            aid=f.register_existing_artifact(p,'SPARK_RAW_QUARANTINE_INPUT',stage_run_id=stage);f.attach_input(stage,aid,'spark_raw')
            inputs.append(dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))))
        if scope_bytes is not None:
            p=directory/'description_scope.json';p.write_bytes(scope_bytes)
            aid=f.register_existing_artifact(p,'DESCRIPTION_SCOPE_INPUT',stage_run_id=stage);f.attach_input(stage,aid,'description_scope')
            inputs.append(dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))))
        output={}
        for role,value in [('input_bundle',bundle),('policy_snapshot',result),('provenance',inputs)]:
            p=directory/'outputs'/(role+'.json');atomic_write_text(p,json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n')
            aid=f.register_existing_artifact(p,'EVIDENCE_POLICY_'+role.upper(),stage_run_id=stage);f.attach_output(stage,aid,role);output[role]=str(p)
        checks=dict(COHORT_ACCOUNTED=result['cohort_count']==len(companies),NO_CANONICAL_WRITES=result['budibase_writes']==0,UPSTREAM_IMMUTABLE=all(file_sha256(Path(a['path']) if Path(a['path']).is_absolute() else runtime/a['path'])==a['sha256'] for a in inputs))
        for name,ok in checks.items():f.add_quality_check('STAGE_RUN',stage,name,'PASS' if ok else 'FAIL',{})
        if not all(checks.values()):raise ValueError('policy quality gate failed')
        atomic_write_text(directory/'stage_manifest.json',json.dumps(dict(config=config,outputs=output,checks=checks),indent=2))
        # Candidate publication remains blocked; this does not clear upstream REVIEW.
        f.finish_stage(stage,'SUCCEEDED_WITH_REVIEW');f.set_run_status(run_id,'SUCCEEDED_WITH_REVIEW')
        return dict(stage_run_id=stage,outputs=output,checks=checks,companies=result['cohort_count'],release_created=False)
    except Exception as e:
        if stage:f.fail_stage(stage,str(e));f.set_run_status(run_id,'FAILED')
        raise
    finally:f.registry.close()

def main():
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run-id','runtime','ddl']:p.add_argument('--'+key,required=True)
    p.add_argument('--employees-policy-input')
    p.add_argument('--spark-raw-policy-input')
    a=p.parse_args();print(json.dumps(append_policy_shadow(a.run_id,a.runtime,a.ddl,employees_policy_path=a.employees_policy_input,spark_raw_policy_input_path=a.spark_raw_policy_input),ensure_ascii=False))
if __name__=='__main__':main()
