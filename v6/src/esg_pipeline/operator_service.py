"""Local operator adapters over native V6 stages; no publication or live sources."""
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
import csv, hashlib, json, re, socket, sys, tempfile, traceback
from .foundation import Foundation
from .productization import initialize, register_import, checked_path, canonical, Orchestrator, description_input_handler
from .control_read import Reader
from .util import file_sha256

HEADER='Sector Industry Subindustry CompanyName CompanyNameOfficial INN RegionRegistration RegionHeadOffice RegionOperation Description URL Source'.split()
SUCCESS={'SUCCEEDED','SUCCEEDED_WITH_REVIEW'}

@contextmanager
def offline():
    attempts=[]
    def deny(*a,**k):
        attempts.append(True)
        raise RuntimeError('OPERATOR_NETWORK_FORBIDDEN')
    with patch.object(socket.socket,'connect',deny),patch.object(socket.socket,'connect_ex',deny),patch('socket.create_connection',deny):
        yield
        if attempts:raise RuntimeError('OPERATOR_NETWORK_ATTEMPT_BLOCKED')

def foundation(root):return Foundation(Path(root)/'runtime',Path(root)/'v6/database/registry.sql')
def require_shadow(shadow):
    if not shadow:raise ValueError('SHADOW_REQUIRED; target is a label, never a write destination')

def register_future(root,source,reference='user supplied local file'):
    initialize(root);aid=register_import(root,Path(source),'FUTURE_OPERATOR_INPUT')
    a=Reader(root).artifact(aid)
    return dict(status='REGISTERED_ONLY',artifact_id=aid,filename=Path(source).name,sha256=a['sha256'],size_bytes=a['size_bytes'],path=a['path'],source_reference=reference,semantic_processing=False)

def cohort_rows(path,expected=None,allow_duplicate=False):
    with Path(path).open(encoding='utf-8-sig',newline='') as h:
        reader=csv.DictReader(h);fields=reader.fieldnames;rows=list(reader)
    for row in rows:
        inn=(row.get('INN') or row.get('inn') or '').strip()
        if not re.fullmatch(r'(?:[0-9]{10}|[0-9]{12})',inn):raise ValueError('INVALID_INN_NO_PADDING: '+inn)
        row['INN']=inn
    inns=[r['INN'] for r in rows]
    if not rows:raise ValueError('EMPTY_COHORT')
    if not allow_duplicate and len(set(inns))!=len(inns):raise ValueError('DUPLICATE_COHORT_INN')
    if expected is not None and len(set(inns))!=expected:raise ValueError('COHORT_COUNT_MISMATCH')
    return rows,fields

def _json(out,name,value):
    p=out/(name+'.json');p.write_bytes(canonical(value));return p

def preflight(root,mode,input_file,cohort=None,*,shadow=False,target='PROD',expected_count=None,parent=None,sources=None,target_year=2025):
    require_shadow(shadow)
    if mode not in {'geo-enrichment','cohort-shadow'}:raise ValueError('UNSUPPORTED_MODE')
    if target not in {'PROD','DEV'}:raise ValueError('INVALID_TARGET_LABEL')
    if mode=='geo-enrichment' and not cohort:raise ValueError('AUTHORITATIVE_COHORT_REQUIRED')
    if mode=='cohort-shadow' and cohort:raise ValueError('COHORT_SHADOW_USES_INPUT_CSV')
    root=Path(root).resolve();initialize(root);sources=sources or {}
    if mode=='geo-enrichment' and sources.get('spark_geo'):raise ValueError('RAW_GEO_OWNS_LEGAL_ADDRESS_ADAPTER')
    refs={'input':register_import(root,Path(input_file),'OPERATOR_INPUT')}
    if cohort:refs['cohort']=register_import(root,Path(cohort),'OPERATOR_COHORT')
    for key,path in sources.items():
        if path:refs[key]=register_import(root,Path(path),'OPERATOR_SOURCE_'+key.upper())
    # Pin every local catalog partition. A retry never depends on mutable incoming paths.
    if sources.get('rfsd_catalog'):
        cat=json.loads(Path(sources['rfsd_catalog']).read_text(encoding='utf-8'));entries=cat.get('partitions',[])
        if not entries:raise ValueError('RFSD_LOCAL_NONEMPTY_CATALOG_REQUIRED')
        for entry in entries:
            if entry.get('url') or not entry.get('path'):raise ValueError('RFSD_REMOTE_SOURCE_FORBIDDEN')
            src=(Path(sources['rfsd_catalog']).resolve().parent/entry['path']).resolve()
            if file_sha256(src)!=entry['sha256']:raise ValueError('RFSD_PARTITION_HASH_MISMATCH')
            aid=register_import(root,src,'RFSD_OPERATOR_PARTITION')
            a=Reader(root).artifact(aid);entry['path']='../'+a['sha256']+'/'+Path(a['path']).name
        with tempfile.TemporaryDirectory() as t:
            p=_json(Path(t),'pinned_catalog',cat);refs['rfsd_catalog']=register_import(root,p,'OPERATOR_RFSD_CATALOG')
    request=dict(mode=mode,refs=refs,target=target,expected_count=expected_count,target_year=target_year,shadow=True)
    def check(paths,out,ids):
        request_path=_json(out,'operator_request',request)
        rows,fields=cohort_rows(paths.get('cohort',paths['input']),expected_count,mode=='cohort-shadow')
        if mode=='cohort-shadow':
            if fields!=HEADER:raise ValueError('EXPECTED_V6_12_COLUMN_HEADER')
            result=dict(status='PASS',companies=len({r['INN'] for r in rows}),source_rows=len(rows))
        else:
            p=out/'normalized_cohort.csv'
            with p.open('w',newline='',encoding='utf-8') as h:
                w=csv.writer(h);w.writerow(['inn']);w.writerows([[r['INN']] for r in rows])
            from .bulk_intake import audit
            result=audit(paths['input'],p,out/'audit',len(rows))
        _json(out,'preflight',dict(result,shadow=True,target_label=target,publication='NOT_AUTHORIZED'))
        return ('SUCCEEDED' if result['status']=='PASS' else 'FAILED'),{('operator_request' if p==request_path else p.relative_to(out).as_posix().replace('/','_')):p for p in out.rglob('*') if p.is_file()}
    o=Orchestrator(root)
    try:return o.execute([dict(name='operator_preflight',handler=check)],refs,parent)
    finally:o.close()

def stage(f,rid,name,refs,handler,types=None):
    previous=f.registry.query_one('SELECT status FROM pipeline_runs WHERE run_id=?',(rid,))['status']
    sid=f.start_stage(rid,name,code_version='OPERATOR_HANDOFF_1',config_hash=hashlib.sha256(canonical(refs)).hexdigest())
    try:
        paths={k:checked_path(f,v) for k,v in refs.items()}
        for k,v in refs.items():f.attach_input(sid,v,k)
        status,outputs=handler(paths,f.stage_dir(sid)/'outputs',refs);registered={}
        for role,p in outputs.items():
            p=Path(p)
            if not p.resolve().is_relative_to((f.stage_dir(sid)/'outputs').resolve()):raise ValueError('OUTPUT_OUTSIDE_ATTEMPT')
            p.chmod(0o444);aid=f.register_existing_artifact(p,(types or {}).get(role,role.upper()),stage_run_id=sid);f.attach_output(sid,aid,role);registered[role]=aid
        for aid in refs.values():checked_path(f,aid)
        f.finish_stage(sid,status);f.add_quality_check('STAGE_RUN',sid,'OPERATOR_COMPLETION','FAIL' if status=='FAILED' else 'REVIEW' if status=='SUCCEEDED_WITH_REVIEW' else 'PASS',{})
        f.set_run_status(rid,'FAILED' if previous=='FAILED' or status=='FAILED' else 'SUCCEEDED_WITH_REVIEW' if previous=='SUCCEEDED_WITH_REVIEW' or status=='SUCCEEDED_WITH_REVIEW' else status)
        return registered
    except BaseException as exc:
        (f.stage_dir(sid)/'reports/failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
        f.fail_stage(sid,str(exc));f.set_run_status(rid,'FAILED');raise

def output_ref(f,rid,stage_name,role):
    row=f.registry.query_one('SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name=? AND o.output_role=? ORDER BY s.attempt DESC LIMIT 1',(rid,stage_name,role))
    if not row:raise ValueError('MISSING_OUTPUT: '+stage_name+'/'+role)
    checked_path(f,row['artifact_id']);return row['artifact_id']

def run(root,mode,input_file,cohort=None,*,shadow=False,target='PROD',expected_count=None,parent=None,sources=None,target_year=2025,simulate_failure=False,geo_adapter=None,request_hook=None):
    require_shadow(shadow);root=Path(root).resolve()
    with offline():
        pre=preflight(root,mode,input_file,cohort,shadow=True,target=target,expected_count=expected_count,parent=parent,sources=sources,target_year=target_year)
        if pre['status'] not in SUCCESS:return pre
        f=foundation(root);rid=None
        try:
            request_id=pre['artifacts']['operator_request'];request=json.loads(checked_path(f,request_id).read_text(encoding='utf-8'));refs=request['refs'];paths={k:checked_path(f,v) for k,v in refs.items()}
            # Generated CSV carries identity only. No taxonomy, GEO, HQ or website inference.
            if mode=='geo-enrichment':
                def identity(paths,out,ids):
                    rows,_=cohort_rows(paths['cohort']);p=out/'identity.csv'
                    with p.open('w',encoding='utf-8',newline='') as h:
                        w=csv.DictWriter(h,fieldnames=HEADER);w.writeheader()
                        for row in rows:w.writerow(dict(INN=row['INN'],CompanyName=row.get('CompanyName') or row.get('name') or '',Source='COHORT_IDENTITY_ONLY_NOT_VERIFIED'))
                    return 'SUCCEEDED',{'identity_csv':p}
                # A preparation run is explicit lineage, not a hidden second engine.
                o=Orchestrator(root)
                try:prepared=o.execute([dict(name='operator_identity_input',handler=identity)],{'cohort':refs['cohort']},pre['run_id'])
                finally:o.close()
                inp=checked_path(f,prepared['artifacts']['identity_csv'])
            else:inp=paths['input']
            from .phase01 import run_phase01
            result=run_phase01(inp,root/'runtime',root/'v6/database/registry.sql',parent_run_id=parent or pre['run_id'],notes='OPERATOR_SHADOW '+mode+'; target label '+target+'; no publication')
            rid=result['run_id']
            stage(f,rid,'operator_run_request',{'operator_request':request_id,**refs},lambda p,o,i:('SUCCEEDED',{'operator_request':_json(o,'request',request)}))
            if request_hook:request_hook(f,rid)
            if simulate_failure:raise RuntimeError('CONTROLLED_TRAINING_FAILURE')
            from .phase02 import append_phase02_shadow
            from .phase03 import append_phase03_shadow
            from .phase04 import append_phase04_shadow
            from .phase05 import append_phase05_shadow
            from .phase06 import append_phase06_shadow
            from .phase07 import append_phase07_shadow
            from .phase08 import append_phase08_shadow
            from .phase09 import append_phase09_shadow
            from .phase10 import append_phase10_shadow,append_phase10_shadow_v2
            from .geo_approval import append_phase11_shadow
            def native(fn,**kw):
                if f.registry.query_one('SELECT status FROM pipeline_runs WHERE run_id=?',(rid,))['status'] not in SUCCESS:raise RuntimeError('UPSTREAM_FAILED')
                print(rid+' '+fn.__name__,file=sys.stderr,flush=True)
                fn(rid,root/'runtime',root/'v6/database/registry.sql',**kw)
            for fn in [append_phase02_shadow,append_phase03_shadow,append_phase04_shadow,append_phase05_shadow,append_phase06_shadow,append_phase07_shadow,append_phase08_shadow,append_phase09_shadow]:
                native(fn,**({'response_bundle_path':paths.get('dadata_bundle')} if fn==append_phase04_shadow else {}))
            if geo_adapter:
                geo_adapter(rid)
                native(append_phase11_shadow,policy_path=root/'v6/policies/geo_approval_policy_v2.json',source_registry_path=root/'v6/policies/geo_source_registry_v2.json')
            elif mode=='geo-enrichment':
                def legal(p,out,ids):
                    from .spark_structure import parse_structure_bundle
                    parsed=parse_structure_bundle(p['input'])
                    errors=[str(d) for d in parsed.diagnostics if d.severity=='ERROR']
                    if errors:raise ValueError('SPARK_STRUCTURE_ERRORS: '+str(errors[:5]))
                    fields=['INN','SparkID','SparkSourceFile','SparkReportActualDate','SparkExtractionStatus','SparkExtractionConfidence','SparkAddress']
                    dest=out/'legal.csv'
                    with dest.open('w',encoding='utf-8',newline='') as h:
                        w=csv.DictWriter(h,fieldnames=fields);w.writeheader()
                        for a in parsed.legal_addresses:w.writerow(dict(INN=a.parent_inn,SparkID=a.parent_spark_id,SparkSourceFile=a.raw_artifact_ref+'#sha256='+a.raw_artifact_sha256,SparkReportActualDate=a.source_actual_date or '',SparkExtractionStatus='ok',SparkExtractionConfidence='high',SparkAddress=a.address_raw or ''))
                    return 'SUCCEEDED',{'legal_address_input':dest}
                converted=stage(f,rid,'operator_legal_address_adapter',{'input':refs['input']},legal)
                native(append_phase10_shadow_v2,spark_geo_bundle_path=checked_path(f,converted['legal_address_input']),spark_structure_bundle_path=paths['input'])
                native(append_phase11_shadow,policy_path=root/'v6/policies/geo_approval_policy_v2.json',source_registry_path=root/'v6/policies/geo_source_registry_v2.json')
            else:
                native(append_phase10_shadow,spark_geo_bundle_path=paths.get('spark_geo'));native(append_phase11_shadow)
            if paths.get('rfsd_catalog'):
                from .rfsd_collect_stage import append_collection
                from .evidence_policy_stage import append_policy_shadow
                native(append_collection,catalog_path=paths['rfsd_catalog'],target_year=target_year,cache=root/'runtime/cache/operator_rfsd')
                native(append_policy_shadow,employees_policy_path=paths.get('employees_policy'))
            else:
                # Native policy engine represents missing acquisition, never a successful empty search.
                cid=output_ref(f,rid,'05_company_resolution_shadow','candidates')
                def missing_policy(p,out,ids):
                    from .evidence_adapters import financial_bundle
                    from .evidence_policy import build_snapshot
                    with p['candidates'].open(encoding='utf-8-sig',newline='') as h:companies=list(csv.DictReader(h))
                    bundle=financial_bundle(companies,dict(observations=[],acquisition_complete=False,target_year=target_year),[],run_id=rid,as_of_date=f.registry.query_one('SELECT created_at FROM pipeline_runs WHERE run_id=?',(rid,))['created_at'])
                    bundle['source_scope']='NO_RFSD_SOURCE_SUPPLIED_NO_SEARCH_PERFORMED'
                    if 'employees_policy' in p:
                        employee=json.loads(p['employees_policy'].read_text(encoding='utf-8'))
                        if set(employee)!={'metrics','observations','search'} or any(d[0]!='employees' for d in employee['metrics']) or any(o['metric']!='employees' for o in employee['observations']):raise ValueError('EMPLOYEES_ONLY_POLICY_INPUT_REQUIRED')
                        for k in employee:bundle[k].extend(employee[k])
                    provenance=[dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(a,))) for a in ids.values()]
                    return 'SUCCEEDED_WITH_REVIEW',{k:_json(out,k,v) for k,v in [('policy_snapshot',build_snapshot(bundle)),('input_bundle',bundle),('provenance',provenance)]}
                stage(f,rid,'evidence_policy_v1_1_shadow',{'candidates':cid,**({ 'employees_policy':refs['employees_policy']} if 'employees_policy' in refs else {})},missing_policy,{k:'EVIDENCE_POLICY_'+k.upper() for k in ['policy_snapshot','input_bundle','provenance']})
            from .snapshot_stage import append_snapshot
            native(append_snapshot,target_year=target_year)
            authrefs={k:output_ref(f,rid,s,role) for k,s,role in [('snapshot','company_snapshot_candidate','snapshot'),('policy','evidence_policy_v1_1_shadow','policy_snapshot'),('bundle','evidence_policy_v1_1_shadow','input_bundle')]}
            stage(f,rid,'description_authorization_input_only',authrefs,description_input_handler,{'description_inputs':'DESCRIPTION_INPUTS'})
            return dict(run_id=rid,status=Reader(root).run(rid)['status'],preflight_run_id=pre['run_id'],qg=quality(root,rid),external_calls=0,llm_calls=0,budibase_writes=0,dev_writes=0,prod_writes=0)
        except BaseException:
            if rid:
                f.set_run_status(rid,'FAILED');(root/'runtime/runs'/rid/'operator_failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
            raise
        finally:
            if rid:
                for a in f.registry.query_all('SELECT a.artifact_id FROM artifacts a JOIN stage_runs s ON s.stage_run_id=a.created_by_stage_run_id WHERE s.run_id=?',(rid,)):checked_path(f,a['artifact_id']).chmod(0o444)
            f.registry.close()

def retry(root,rid,*,shadow=False):
    require_shadow(shadow);r=Reader(root).run(rid)
    if r['status'] in {'RUNNING','PENDING','WAITING_INPUT'}:raise ValueError('RECONCILE_INCOMPLETE_RUN_FIRST')
    if any(s['stage_name']=='live_operator_request' for s in r['stages']):
        from .live_workflow import retry as live_retry
        return live_retry(root,rid,shadow=True)
    f=foundation(root)
    try:
        aid=output_ref(f,rid,'operator_run_request','operator_request');request=json.loads(checked_path(f,aid).read_text(encoding='utf-8'));paths={k:checked_path(f,v) for k,v in request['refs'].items()}
        return run(root,request['mode'],paths['input'],paths.get('cohort'),shadow=True,target=request['target'],expected_count=request['expected_count'],target_year=request['target_year'],parent=rid,sources={k:v for k,v in paths.items() if k not in {'input','cohort'}})
    finally:f.registry.close()

def quality(root,rid):
    reader=Reader(root);r=reader.run(rid);fail=[]
    if r['status'] not in SUCCESS:fail.append('RUN_NOT_SUCCESSFUL')
    if any(q['status']=='FAIL' for q in r['quality_checks']):fail.append('RUN_QG_FAIL')
    ids=set()
    for s in r['stages']:
        if s['status'] not in SUCCESS:fail.append('STAGE_NOT_SUCCESSFUL:'+s['stage_name'])
        if any(q['status']=='FAIL' for q in s['quality_checks']):fail.append('STAGE_QG_FAIL:'+s['stage_name'])
        ids.update(a['artifact_id'] for a in s['inputs']+s['outputs'])
    for aid in sorted(ids):
        if not reader.artifact(aid)['hash_verified']:fail.append('ARTIFACT_INTEGRITY:'+aid)
    if not reader.snapshot_ref(rid):fail.append('SNAPSHOT_REQUIRED')
    status='FAIL' if fail else 'REVIEW' if r['status']=='SUCCEEDED_WITH_REVIEW' else 'PASS'
    return dict(run_id=rid,status=status,failures=fail,artifacts_checked=len(ids),publication='NOT_AUTHORIZED')

def candidate(root,rid,*,shadow=False):
    require_shadow(shadow);q=quality(root,rid)
    if q['status']=='FAIL':raise ValueError('QG_FAILED: '+str(q['failures']))
    reader=Reader(root);r=reader.run(rid);ids=sorted({a['artifact_id'] for s in r['stages'] for a in s['inputs']+s['outputs']})
    refs={str(i):aid for i,aid in enumerate(ids)}
    manifest=dict(contract='OPERATOR_RELEASE_CANDIDATE_V1',source_run_id=rid,qg=q,publication='NOT_AUTHORIZED',artifacts=[{k:reader.artifact(a)[k] for k in ['artifact_id','sha256','path','artifact_type']} for a in ids])
    o=Orchestrator(root)
    try:
        result=o.execute([dict(name='operator_release_candidate',handler=lambda p,out,i:('SUCCEEDED',{'release_manifest':_json(out,'manifest',manifest)}))],refs,rid)
        if result['status'] not in SUCCESS:raise ValueError('CANDIDATE_PACKAGING_FAILED')
        aid=result['artifacts']['release_manifest'];path=checked_path(o.f,aid)
        release=o.f.create_release(rid,quality_gate_status=q['status'],manifest_path=Path(path.relative_to(o.f.runtime)),notes='LOCAL CANDIDATE ONLY; not approved')
        o.f.registry.execute('INSERT INTO release_artifacts VALUES(?,?,?)',(release,aid,'manifest'))
        return dict(status='CANDIDATE',release_id=release,artifact_id=aid,sha256=file_sha256(path),publication='NOT_AUTHORIZED')
    finally:o.close()

def projection(root,release_id,*,shadow=False):
    require_shadow(shadow);reader=Reader(root);items=reader.query("SELECT * FROM releases WHERE release_id=? AND status='CANDIDATE'",(release_id,))
    if not items:raise ValueError('CANDIDATE_REQUIRED')
    row=reader.query("SELECT artifact_id FROM release_artifacts WHERE release_id=? AND role='manifest'",(release_id,))[0]
    manifest=json.loads(reader.content(row['artifact_id']))
    if quality(root,manifest['source_run_id'])['status']=='FAIL':raise ValueError('QG_FAILED')
    for a in manifest['artifacts']:
        current=reader.artifact(a['artifact_id'])
        if not current['hash_verified'] or current['sha256']!=a['sha256']:raise ValueError('CANDIDATE_ARTIFACT_CHANGED')
    payload=dict(derived_descriptions=reader.descriptions(manifest['source_run_id']),contract='OPERATOR_PROJECTION_INSPECTION_V1',release_id=release_id,manifest_artifact_id=row['artifact_id'],manifest_sha256=reader.artifact(row['artifact_id'])['sha256'],status='BLOCKED_NOT_AUTHORIZED',target='NOT_BOUND',planned_writes=[],blockers=['Environment-local INN to Budibase _id mapping required','Field contract and explicit DEV approval required','Separate explicit PROD approval required'],scope='Inspection package only; no executable publication payload')
    o=Orchestrator(root)
    try:
        return o.execute([dict(name='operator_projection_inspection',handler=lambda p,out,i:('SUCCEEDED_WITH_REVIEW',{'projection_inspection':_json(out,'projection',payload)}))],{'manifest':row['artifact_id']},manifest['source_run_id'])
    finally:o.close()

def training(root,*,shadow=False,simulate_failure=False):
    require_shadow(shadow);d=Path(root)/'validation/operator_training'
    for name,sha in json.loads((d/'SHA256SUMS.json').read_text(encoding='utf-8')).items():
        if file_sha256(d/name)!=sha:raise ValueError('TRAINING_FIXTURE_CHANGED')
    return run(root,'geo-enrichment',d/'spark_training.zip',d/'cohort.csv',shadow=True,expected_count=4,simulate_failure=simulate_failure)
