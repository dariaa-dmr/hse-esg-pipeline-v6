from __future__ import annotations
import csv, json, shutil
from pathlib import Path
from .dadata_evidence import assess_rows, load_response_bundle, summarize, write_csv, write_jsonl
from .foundation import Foundation
from .manifests import stage_manifest, write_json
from .phase03 import run_phase03
from .util import file_sha256, stable_json_hash

PHASE04_CODE_VERSION="v6-phase04-1.0.0"; PHASE04_POLICY_VERSION="DADATA_EVIDENCE_SHADOW_V1"

def _art(f,run,stage,role):
    r=f.registry.query_one('''SELECT a.* FROM artifacts a JOIN stage_outputs so ON so.artifact_id=a.artifact_id JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id WHERE sr.run_id=? AND sr.stage_name=? AND so.output_role=? ORDER BY sr.attempt DESC LIMIT 1''',(run,stage,role))
    if not r: raise RuntimeError((run,stage,role))
    return dict(r)
def _path(runtime,a):
    p=Path(a['path']); return p if p.is_absolute() else runtime/p
def _read(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def _quality(f,s,name,ok,details):
    q=f.add_quality_check('STAGE_RUN',s,name,'PASS' if ok else 'FAIL',details); return {'check_id':q,'check_name':name,'status':'PASS' if ok else 'FAIL','details':details}
def _load_policy(path): return json.loads(Path(path).read_text(encoding='utf-8'))

def append_phase04_shadow(run_id:str,runtime:Path,ddl_path:Path,*,policy_path:Path|None=None,response_bundle_path:Path|None=None,code_version:str=PHASE04_CODE_VERSION)->dict:
    runtime=Path(runtime).resolve(); ddl_path=Path(ddl_path).resolve(); base=Path(__file__).resolve().parents[2]
    policy_path=Path(policy_path).resolve() if policy_path else base/'policies'/'dadata_policy_v1.json'; policy=_load_policy(policy_path)
    if policy.get('mode')!='shadow' or policy.get('gating') is not False or policy.get('network_enabled') is not False: raise ValueError('Phase04 requires offline shadow non-gating policy')
    response_bundle_path=Path(response_bundle_path).resolve() if response_bundle_path else None
    config_hash=stable_json_hash({'phase04':'dadata_evidence','policy':policy,'response_bundle_sha256':file_sha256(response_bundle_path) if response_bundle_path else None})
    f=Foundation(runtime,ddl_path)
    try:
        rr=f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,));
        if not rr: raise KeyError(run_id)
        prior=rr['status'];
        if prior=='FAILED': raise RuntimeError('cannot append to failed run')
        upstream=_art(f,run_id,'03_taxonomy_validation_shadow','assessment'); upath=_path(runtime,upstream); before=file_sha256(upath)
        stage=f.start_stage(run_id,'04_dadata_evidence_shadow',code_version=code_version,config_hash=config_hash,policy_version=PHASE04_POLICY_VERSION); f.attach_input(stage,upstream['artifact_id'],'taxonomy_assessment')
        sd=f.stage_dir(stage); inp=sd/'inputs'; inp.mkdir(exist_ok=True)
        bundle_art=None
        if response_bundle_path:
            cp=inp/'dadata_response_bundle.jsonl'; shutil.copy2(response_bundle_path,cp)
            bundle_art=f.register_existing_artifact(cp,'DADATA_OFFLINE_RESPONSE_BUNDLE',stage_run_id=stage,row_count=sum(1 for x in cp.read_text(encoding='utf-8-sig').splitlines() if x.strip()),schema_name='dadata_response_bundle',schema_version='1'); f.attach_input(stage,bundle_art,'offline_response_bundle')
        rows=_read(upath); bundle=load_response_bundle(response_bundle_path); links,findings,responses=assess_rows(rows,bundle,policy); summary=summarize(links,responses,bundle,policy); summary.update({'run_id':run_id,'stage_name':'04_dadata_evidence_shadow','shadow_only':True,'response_bundle_supplied':bool(response_bundle_path)})
        out=sd/'outputs'; ep=out/'dadata_evidence.csv'; fp=out/'dadata_findings.csv'; rp=out/'dadata_responses.jsonl'; sp=out/'dadata_summary.json'
        write_csv(ep,links); write_csv(fp,findings); write_jsonl(rp,responses); write_json(sp,summary)
        specs=[(ep,'DADATA_EVIDENCE',len(links),'evidence'),(fp,'DADATA_FINDINGS',len(findings),'findings'),(rp,'DADATA_RESPONSES',len(responses),'responses'),(sp,'DADATA_SUMMARY',None,'summary')]; outs=[]
        for p,t,c,role in specs:
            aid=f.register_existing_artifact(p,t,stage_run_id=stage,row_count=c,schema_name='dadata_evidence_shadow',schema_version='1'); f.attach_output(stage,aid,role); outs.append(dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))))
        q=[]; q.append(_quality(f,stage,'UPSTREAM_ARTIFACT_IMMUTABLE',before==file_sha256(upath),{'sha256':before})); q.append(_quality(f,stage,'ROW_CONSERVATION',len(rows)==len(links),{'input_rows':len(rows),'evidence_links':len(links)})); q.append(_quality(f,stage,'NETWORK_CALLS_ZERO',summary['network_calls']==0,{'network_calls':summary['network_calls']})); q.append(_quality(f,stage,'SHADOW_MODE_NON_GATING',policy.get('mode')=='shadow' and policy.get('gating') is False,{'policy_id':policy.get('policy_id')})); q.append(_quality(f,stage,'PROVIDER_STATUS_SEPARATE_FROM_LEGAL_STATUS',all(r['provider_status']=='SUCCESS' or not r.get('company_legal_status_dadata') for r in links),{'rule':'only SUCCESS may carry company_legal_status_dadata'})); q.append(_quality(f,stage,'RESPONSE_DEDUP_BY_INN',len(responses)<=summary['unique_inn'],{'responses':len(responses),'unique_inn':summary['unique_inn']}))
        bad=any(x['status']!='PASS' for x in q); status='FAILED' if bad else 'SUCCEEDED'; f.finish_stage(stage,status,None if not bad else 'Phase04 infrastructure QG failed'); f.set_run_status(run_id,'FAILED' if bad else prior)
        sr=dict(f.registry.query_one('SELECT * FROM stage_runs WHERE stage_run_id=?',(stage,)))
        ins=[upstream]+([dict(f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?',(bundle_art,)))] if bundle_art else [])
        write_json(sd/'stage_manifest.json',stage_manifest(stage_run_id=stage,run_id=run_id,stage_name='04_dadata_evidence_shadow',attempt=sr['attempt'],status=status,code_version=code_version,config_hash=config_hash,policy_version=PHASE04_POLICY_VERSION,inputs=ins,outputs=outs,stats=summary,quality_checks=q,error_summary=None if not bad else 'infrastructure QG failed'))
        return {'run_id':run_id,'stage_run_id':stage,'stage_status':status,'run_status':dict(f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(run_id,)))['status'],'dadata':summary,'quality_checks':q}
    finally: f.registry.close()

def run_phase04(input_file:Path,runtime:Path,ddl_path:Path,*,structural_policy_path:Path|None=None,taxonomy_policy_path:Path|None=None,taxonomy_reference_path:Path|None=None,dadata_policy_path:Path|None=None,response_bundle_path:Path|None=None,parent_run_id:str|None=None,notes:str|None=None)->dict:
    p3=run_phase03(input_file,runtime,ddl_path,structural_policy_path=structural_policy_path,taxonomy_policy_path=taxonomy_policy_path,reference_path=taxonomy_reference_path,parent_run_id=parent_run_id,notes=notes)
    p4=append_phase04_shadow(p3['phase03']['run_id'],runtime,ddl_path,policy_path=dadata_policy_path,response_bundle_path=response_bundle_path)
    return {'phase01':p3['phase01'],'phase02':p3['phase02'],'phase03':p3['phase03'],'phase04':p4}
