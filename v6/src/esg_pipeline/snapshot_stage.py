"""Assemble registered upstream artifacts into an immutable, unpublished snapshot."""
import csv
import json
from pathlib import Path
from .foundation import Foundation
from .rfsd import digest
from .util import file_sha256, atomic_write_text
from .company_snapshot import assemble, CONTRACT


def partition_source_links(companies, links):
    """Preserve explicitly unresolved Phase05 records, reject accidental orphans."""
    ids={r['company_candidate_id'] for r in companies}
    bound=[];unresolved=[]
    for row in links:
        if row.get('company_candidate_id') in ids:
            bound.append(row)
        elif not row.get('company_candidate_id') and row.get('verification_status')=='INVALID_IDENTIFIER' and row.get('resolution_outcome_shadow')=='FAIL' and row.get('source_record_id'):
            unresolved.append(dict(row, snapshot_disposition='PRESERVED_IDENTITY_REVIEW'))
        else:
            raise ValueError('orphan links record')
    return bound,unresolved


def append_snapshot(run_id,runtime,ddl_path,*,target_year,employees_path=None):
    runtime=Path(runtime).resolve();f=Foundation(runtime,ddl_path);stage=None
    try:
        run=f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,))
        if not run or run['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:raise ValueError('successful run required')
        artifacts=[]
        def load(stage_name,role,required=False):
            latest=f.registry.query_one('SELECT * FROM stage_runs WHERE run_id=? AND stage_name=? ORDER BY attempt DESC LIMIT 1',(run_id,stage_name))
            if not latest:
                if required:raise ValueError('missing '+stage_name)
                return []
            if latest['status'] not in {'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}:raise ValueError('upstream stage not successful: '+stage_name)
            art=f.registry.query_one('SELECT a.* FROM artifacts a JOIN stage_outputs so ON a.artifact_id=so.artifact_id WHERE so.stage_run_id=? AND so.output_role=?',(latest['stage_run_id'],role))
            if not art:
                if required:raise ValueError('missing output '+role)
                return []
            path=Path(art['path']);path=path if path.is_absolute() else runtime/path
            if file_sha256(path)!=art['sha256']:raise ValueError('upstream artifact integrity failure')
            artifacts.append(dict(art))
            if path.suffix=='.csv':
                with path.open(encoding='utf-8-sig',newline='') as h:return list(csv.DictReader(h))
            if path.suffix=='.json':return [json.loads(path.read_text(encoding='utf-8'))]
            return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s.strip()]
        companies=load('05_company_resolution_shadow','candidates',True)
        links=load('05_company_resolution_shadow','source_links')
        geo=load('11_geo_approval_shadow','approved_fact_snapshot')
        native_geo=[];native_spark=[];native_p09=[];native_evidence=[]
        if any(g.get('source_registry_version')=='GEO_SOURCE_REGISTRY_V2' for g in geo):
            native_geo=load('10_verified_geo_evidence_completion_shadow','verified_candidate_snapshot',True)
            native_spark=load('10_verified_geo_evidence_completion_shadow','spark_geo_evidence',True)
            native_p09=load('09_geo_candidate_gate_adjudication_shadow','candidate_snapshot',True)
            native_evidence=load('06_geo_evidence_shadow','evidence',True)
        finance=load('rfsd_repeatable_collection','financial_projection')
        finance_summary=load('rfsd_repeatable_collection','summary')
        finance=[dict(row, verified_snapshot_supplied=finance_summary[0].get('verified_snapshot_supplied') if finance_summary else None, search_scope='DECLARED_RFSD_CATALOG_AND_SUPPLIED_SPARK_SNAPSHOT') for row in finance]
        policy_exists=f.registry.query_one('SELECT 1 FROM stage_runs WHERE run_id=? AND stage_name=?',(run_id,'evidence_policy_v1_1_shadow'))
        policy_rows=load('evidence_policy_v1_1_shadow','policy_snapshot',bool(policy_exists))
        policy_bundle=load('evidence_policy_v1_1_shadow','input_bundle',bool(policy_rows))
        if policy_rows and (policy_rows[0].get('run_id')!=run_id or policy_bundle[0].get('run_id')!=run_id):raise ValueError('policy run mismatch')
        if policy_rows:
            policy_inputs=load('evidence_policy_v1_1_shadow','provenance',True)
            # Provenance JSON is a list wrapped by the loader. Reject stale upstreams.
            used={a['artifact_id']:a['sha256'] for a in policy_inputs[0]}
            for a in artifacts:
                if a['artifact_type'] in {'EVIDENCE_POLICY_POLICY_SNAPSHOT','EVIDENCE_POLICY_INPUT_BUNDLE','EVIDENCE_POLICY_PROVENANCE'}:continue
                if a['artifact_id'] in used and used[a['artifact_id']]!=a['sha256']:raise ValueError('policy upstream mismatch')
            latest_candidates=f.registry.query_one("SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o ON o.artifact_id=a.artifact_id JOIN stage_runs s ON s.stage_run_id=o.stage_run_id WHERE s.run_id=? AND s.stage_name='05_company_resolution_shadow' AND o.output_role='candidates' ORDER BY s.attempt DESC LIMIT 1",(run_id,))
            if latest_candidates['artifact_id'] not in used:raise ValueError('stale policy company inputs')
            latest_summary=f.registry.query_one("SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o ON o.artifact_id=a.artifact_id JOIN stage_runs s ON s.stage_run_id=o.stage_run_id WHERE s.run_id=? AND s.stage_name='rfsd_repeatable_collection' AND o.output_role='summary' ORDER BY s.attempt DESC LIMIT 1",(run_id,))
            if latest_summary and latest_summary['artifact_id'] not in used:raise ValueError('stale policy financial inputs')
        policy_artifact=next((dict(artifact_id=a['artifact_id'],sha256=a['sha256']) for a in artifacts if a['artifact_type']=='EVIDENCE_POLICY_POLICY_SNAPSHOT'),None)
        employee_bytes=Path(employees_path).read_bytes() if employees_path else b''
        employees=[json.loads(s) for s in employee_bytes.decode().splitlines() if s.strip()]
        import hashlib
        config=dict(target_year=target_year,input_hashes=sorted(a['sha256'] for a in artifacts),
                    employees_sha256=hashlib.sha256(employee_bytes).hexdigest() if employees_path else None,contract='COMPANY_SNAPSHOT_CANDIDATE_V2' if policy_rows else CONTRACT,implementation_sha256=file_sha256(Path(__file__)),assembly_code_hashes={n:file_sha256(Path(__file__).with_name(n)) for n in ['company_snapshot.py','snapshot_policy.py','evidence_policy.py','snapshot_geo_bridge.py']})
        stage=f.start_stage(run_id,'company_snapshot_candidate',code_version='snapshot-policy-integration-3',config_hash=digest(config),policy_version=config['contract'])
        directory=f.stage_dir(stage)
        for a in artifacts:f.attach_input(stage,a['artifact_id'],'upstream')
        if employees_path:
            d=directory/'inputs';d.mkdir();path=d/'employees.jsonl';path.write_bytes(employee_bytes)
            aid=f.register_existing_artifact(path,'EMPLOYEE_OBSERVATIONS_INPUT',stage_run_id=stage)
            f.attach_input(stage,aid,'employees');artifacts.append(dict(artifact_id=aid,artifact_type='EMPLOYEE_OBSERVATIONS_INPUT',sha256=file_sha256(path),path=str(path)))
        provenance=sorted([dict(artifact_id=a['artifact_id'],artifact_type=a['artifact_type'],sha256=a['sha256']) for a in artifacts],key=lambda a:a['artifact_id'])
        bound_links,unresolved_links=partition_source_links(companies,links)
        rows=assemble(companies,bound_links,geo,finance,employees,target_year,provenance)
        if native_geo:
            from .snapshot_geo_bridge import bridge
            refs={}
            for role,stage_name,output_role in [('spark_evidence','10_verified_geo_evidence_completion_shadow','spark_geo_evidence'),('geo_evidence','06_geo_evidence_shadow','evidence')]:
                match=f.registry.query_one('SELECT a.* FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name=? AND o.output_role=? ORDER BY s.attempt DESC LIMIT 1',(run_id,stage_name,output_role))
                if match:refs[role]=dict(artifact_id=match['artifact_id'],sha256=match['sha256'])
            rows=bridge(rows,native_geo,native_spark,native_p09,native_evidence,refs)
            from .description_authorization import snapshot_digest
            for row in rows:row['snapshot_row_id']=snapshot_digest(row)
        if policy_rows:
            from .snapshot_policy import integrate
            rows=integrate(rows,policy_rows[0],policy_bundle[0],policy_artifact)
        from .contracts import validate
        for row in rows:validate('company_snapshot_candidate_v2' if policy_rows else 'company_snapshot_candidate_v1',row)
        checks=dict(ALL_COMPANIES_ACCOUNTED=len(rows)==len(companies),
                    ALL_SOURCE_RECORDS_ACCOUNTED=sum(sum(s.get('record_kind')!='NATIVE_GEO_SUPPORT' for s in r['source_records']) for r in rows)+len(unresolved_links)==len(links),
                    NO_GEO_ROLE_FALLBACK=all(r['geography'][role]['status']=='UNKNOWN' for r in rows for role in r['geography'] if not r['geography'][role]['facts']),
                    UPSTREAM_IMMUTABLE=all(file_sha256(Path(a['path']) if Path(a['path']).is_absolute() else runtime/a['path'])==a['sha256'] for a in artifacts))
        for name,ok in checks.items():f.add_quality_check('STAGE_RUN',stage,name,'PASS' if ok else 'FAIL',{})
        if not all(checks.values()):raise ValueError('snapshot quality gate failed')
        coverage=[dict(company_candidate_id=r['company_candidate_id'],inn=r['identity'].get('identifier_value'),
            revenue_outcome=r['revenue'].get('outcome','POLICY_DIMENSION_VIEWS' if 'dimensions' in r['revenue'] else 'NOT_COLLECTED'),employees_status=r['employees'].get('latest_available',{}).get('status','POLICY_DIMENSION_VIEWS'),
            geo_roles={k:v['status'] for k,v in r['geography'].items()},blockers=r['blockers']) for r in rows]
        payload=[dict(company_candidate_id=r['company_candidate_id'],snapshot_row_id=r['snapshot_row_id'],status='POLICY_PENDING',
            authorized_facts=[],available_components=['identity','taxonomy','geography','revenue','employees']) for r in rows]
        output={}
        for role,data in [('snapshot',rows),('coverage',coverage),('description_handoff',payload),('unresolved_source_records',unresolved_links)]:
            path=directory/'outputs'/(role+'.jsonl');atomic_write_text(path,''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in data))
            aid=f.register_existing_artifact(path,'SNAPSHOT_'+role.upper(),stage_run_id=stage,row_count=len(data),schema_name='company_snapshot_candidate' if role=='snapshot' else None,schema_version=('2' if policy_rows else '1') if role=='snapshot' else None)
            f.attach_output(stage,aid,role);output[role]=str(path)
        summary=dict(contract=config['contract'],companies=len(rows),source_records=len(links),unresolved_source_records=len(unresolved_links),checks=checks,snapshot_sha256=file_sha256(output['snapshot']),
            release_readiness='BLOCKED_POLICY_PENDING',budibase_writes=0,release_created=False)
        path=directory/'outputs/summary.json';atomic_write_text(path,json.dumps(summary,ensure_ascii=False,indent=2))
        aid=f.register_existing_artifact(path,'SNAPSHOT_SUMMARY',stage_run_id=stage);f.attach_output(stage,aid,'summary');output['summary']=str(path)
        atomic_write_text(directory/'stage_manifest.json',json.dumps(dict(inputs=provenance,outputs=output,config=config),ensure_ascii=False,indent=2))
        f.finish_stage(stage,'SUCCEEDED_WITH_REVIEW');f.set_run_status(run_id,'SUCCEEDED_WITH_REVIEW')
        return dict(stage_run_id=stage,stage_status='SUCCEEDED_WITH_REVIEW',outputs=output,summary=summary)
    except Exception as exc:
        if stage:
            f.fail_stage(stage,str(exc));f.set_run_status(run_id,'FAILED')
            atomic_write_text(f.stage_dir(stage)/'reports/error.json',json.dumps(dict(error=str(exc))))
        raise
    finally:f.registry.close()
