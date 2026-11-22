from __future__ import annotations
import csv, json, shutil
from pathlib import Path
from .foundation import Foundation
from .manifests import stage_manifest, write_json
from .phase02 import run_phase02
from .taxonomy import TaxonomyReference, assess_rows, load_policy, summarize, write_assessments, write_findings
from .util import file_sha256, stable_json_hash

PHASE03_CODE_VERSION="v6-phase03-1.0.0"; PHASE03_POLICY_VERSION="TAXONOMY_SHADOW_V1"

def _art(f,run,stage,role):
    r=f.registry.query_one('''SELECT a.* FROM artifacts a JOIN stage_outputs so ON so.artifact_id=a.artifact_id JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id WHERE sr.run_id=? AND sr.stage_name=? AND so.output_role=? ORDER BY sr.attempt DESC LIMIT 1''',(run,stage,role))
    if not r: raise RuntimeError((run,stage,role))
    return dict(r)
def _path(runtime,a):
    p=Path(a['path']); return p if p.is_absolute() else runtime/p
def _quality(f,s,name,ok,details):
    q=f.add_quality_check('STAGE_RUN',s,name,'PASS' if ok else 'FAIL',details); return {'check_id':q,'check_name':name,'status':'PASS' if ok else 'FAIL','details':details}
def _read(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))

def append_phase03_shadow(run_id: str, runtime: Path, ddl_path: Path, *, policy_path:Path|None=None, reference_path:Path|None=None, code_version:str=PHASE03_CODE_VERSION)->dict:
    runtime=Path(runtime).resolve(); ddl_path=Path(ddl_path).resolve()
    base=Path(__file__).resolve().parents[2]
    policy_path=Path(policy_path).resolve() if policy_path else base/'policies'/'taxonomy_policy_v1.json'
    reference_path=Path(reference_path).resolve() if reference_path else base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
    policy=load_policy(policy_path)
    if policy.get('mode')!='shadow' or policy.get('gating') is not False: raise ValueError('Phase03 requires shadow non-gating policy')
    ref=TaxonomyReference(reference_path); ri=ref.integrity()
    config_hash=stable_json_hash({'phase03':'taxonomy_validation','policy':policy,'reference_sha256':file_sha256(reference_path)})
    f=Foundation(runtime,ddl_path)
    try:
        rr=f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,));
        if not rr: raise KeyError(run_id)
        prior=rr['status'];
        if prior=='FAILED': raise RuntimeError('cannot append to failed run')
        upstream=_art(f,run_id,'02_structural_validation_shadow','assessment'); upath=_path(runtime,upstream); before=file_sha256(upath)
        stage=f.start_stage(run_id,'03_taxonomy_validation_shadow',code_version=code_version,config_hash=config_hash,policy_version=PHASE03_POLICY_VERSION)
        f.attach_input(stage,upstream['artifact_id'],'structural_assessment')
        sd=f.stage_dir(stage); inp=sd/'inputs'; inp.mkdir(exist_ok=True)
        refcopy=inp/'taxonomy_reference_v1.csv'; shutil.copy2(reference_path,refcopy)
        refaid=f.register_existing_artifact(refcopy,'TAXONOMY_REFERENCE_SNAPSHOT',stage_run_id=stage,row_count=len(ref.rows),schema_name='taxonomy_reference',schema_version='1'); f.attach_input(stage,refaid,'taxonomy_reference')
        rows=_read(upath); assessments=assess_rows(rows,ref,policy); out=sd/'outputs'
        ap=out/'taxonomy_shadow_assessment.csv'; fp=out/'taxonomy_findings.csv'; pp=out/'taxonomy_shadow_pass.csv'; rp=out/'taxonomy_shadow_review.csv'; xp=out/'taxonomy_shadow_fail.csv'; sp=out/'taxonomy_summary.json'
        write_assessments(ap,assessments); nfind=write_findings(fp,assessments)
        write_assessments(pp,[a for a in assessments if a.shadow_outcome=='PASS']); write_assessments(rp,[a for a in assessments if a.shadow_outcome=='REVIEW']); write_assessments(xp,[a for a in assessments if a.shadow_outcome=='FAIL'])
        summary=summarize(assessments,ref,policy); summary.update({'run_id':run_id,'stage_name':'03_taxonomy_validation_shadow','reference_path':str(reference_path),'reference_sha256':file_sha256(reference_path),'shadow_only':True,'routing_changed':False,'note':'Taxonomy findings are diagnostic only; no source labels are rewritten and no row membership changes.'}); write_json(sp,summary)
        specs=[(ap,'TAXONOMY_SHADOW_ASSESSMENT',len(assessments),'assessment'),(fp,'TAXONOMY_FINDINGS',nfind,'findings'),(pp,'TAXONOMY_SHADOW_PASS',summary['shadow_outcomes']['PASS'],'shadow_pass'),(rp,'TAXONOMY_SHADOW_REVIEW',summary['shadow_outcomes']['REVIEW'],'shadow_review'),(xp,'TAXONOMY_SHADOW_FAIL',summary['shadow_outcomes']['FAIL'],'shadow_fail'),(sp,'TAXONOMY_SUMMARY',None,'summary')]
        outs=[]
        for p,t,c,role in specs:
            aid=f.register_existing_artifact(p,t,stage_run_id=stage,row_count=c,schema_name='taxonomy_shadow',schema_version='1'); f.attach_output(stage,aid,role); outs.append(dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))))
        ids=[a.row.get('source_record_id','') for a in assessments]
        q=[]; q.append(_quality(f,stage,'UPSTREAM_ARTIFACT_IMMUTABLE',before==file_sha256(upath),{'sha256':before})); q.append(_quality(f,stage,'REFERENCE_SNAPSHOT_HASH_MATCH',file_sha256(refcopy)==file_sha256(reference_path),{'source_sha256':file_sha256(reference_path),'snapshot_sha256':file_sha256(refcopy)})); q.append(_quality(f,stage,'ROW_CONSERVATION',len(rows)==len(assessments),{'rows':len(rows)})); q.append(_quality(f,stage,'SOURCE_RECORD_ID_UNIQUE',len(ids)==len(set(ids)) and all(ids),{'records':len(ids),'unique':len(set(ids))})); q.append(_quality(f,stage,'REFERENCE_COUNTS_EXPECTED',ri['sectors']==5 and ri['industries']==23 and ri['subindustries']==105,ri)); q.append(_quality(f,stage,'REFERENCE_HIERARCHY_ONE_PARENT',ri['industries_with_not_one_sector']==0 and ri['subindustries_with_not_one_parent']==0,ri)); q.append(_quality(f,stage,'REFERENCE_NORMALIZED_NAMES_UNAMBIGUOUS',ri['normalized_sector_collisions']==0 and ri['normalized_industry_collisions']==0 and ri['normalized_subindustry_collisions']==0,ri)); q.append(_quality(f,stage,'SHADOW_MODE_NON_GATING',policy.get('mode')=='shadow' and policy.get('gating') is False,{'policy_id':policy.get('policy_id')}))
        bad=any(x['status']!='PASS' for x in q); status='FAILED' if bad else 'SUCCEEDED'; f.finish_stage(stage,status,None if not bad else 'Phase03 infrastructure QG failed'); f.set_run_status(run_id,'FAILED' if bad else prior)
        sr=dict(f.registry.query_one('SELECT * FROM stage_runs WHERE stage_run_id=?',(stage,)))
        write_json(sd/'stage_manifest.json',stage_manifest(stage_run_id=stage,run_id=run_id,stage_name='03_taxonomy_validation_shadow',attempt=sr['attempt'],status=status,code_version=code_version,config_hash=config_hash,policy_version=PHASE03_POLICY_VERSION,inputs=[upstream,dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(refaid,)))],outputs=outs,stats=summary,quality_checks=q,error_summary=None if not bad else 'infrastructure QG failed'))
        return {'run_id':run_id,'stage_run_id':stage,'stage_status':status,'run_status':dict(f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,)))['status'],'taxonomy':summary,'quality_checks':q}
    finally: f.registry.close()

def run_phase03(input_file:Path,runtime:Path,ddl_path:Path,*,structural_policy_path:Path|None=None,taxonomy_policy_path:Path|None=None,reference_path:Path|None=None,parent_run_id:str|None=None,notes:str|None=None)->dict:
    p2=run_phase02(input_file,runtime,ddl_path,policy_path=structural_policy_path,parent_run_id=parent_run_id,notes=notes)
    p3=append_phase03_shadow(p2['phase02']['run_id'],runtime,ddl_path,policy_path=taxonomy_policy_path,reference_path=reference_path)
    return {'phase01':p2['phase01'],'phase02':p2['phase02'],'phase03':p3}
