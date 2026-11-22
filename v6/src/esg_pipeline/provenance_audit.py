"""Classify actual Snapshot references. Missing history is never fabricated.

Scope: artifact refs, source hash, name response, typed GEO support, financial
observation/assessment/decision links and explicit JSON pointers. IDs defining
objects are not confused with references to other objects.
"""
from collections import Counter
import json,csv,io
from .description_authorization import snapshot_digest
from .snapshot_policy import validate_decision_integrity

STATES=('RESOLVABLE','HISTORICAL_ARTIFACT_NOT_PRESENT','BROKEN_POINTER','EXTERNAL_ARTIFACT_REQUIRED','NOT_APPLICABLE')

def resolve_pointer(obj,path):
    if not path.startswith('/'):raise KeyError(path)
    for key in path.split('/')[1:]:
        key=key.replace('~1','/').replace('~0','~')
        obj=obj[int(key)] if isinstance(obj,list) else obj[key]
    return obj


def audit_row(row,artifact_index,historical=False,response_ids=(),native_index=None):
    entries=[]
    def emit(path,target,status,reason):entries.append({'path':path,'target':target,'status':status,'reason':reason})
    absent='HISTORICAL_ARTIFACT_NOT_PRESENT' if historical else 'BROKEN_POINTER'
    if row.get('snapshot_row_id')!=snapshot_digest(row):emit('/snapshot_row_id',row.get('snapshot_row_id'),'BROKEN_POINTER','Snapshot content digest differs')
    def artifact(path,ref):
        found=artifact_index.get(ref.get('artifact_id'))
        # Hash identity may resolve re-registered historical bytes without pretending IDs match.
        matches=[a for a in artifact_index.values() if a['sha256']==ref.get('sha256')]
        if found and found['sha256']!=ref.get('sha256'):status='BROKEN_POINTER';reason='registered ID/hash mismatch'
        elif found or matches:status='RESOLVABLE';reason='registered bytes match by ID/hash or historical hash'
        else:status=absent;reason='not present in local registered artifact set'
        emit(path,ref,status,reason)
    for i,a in enumerate(row.get('input_artifacts',[])):artifact('/input_artifacts/'+str(i),a)
    identity=row.get('identity',{});rid=identity.get('dadata_response_id')
    emit('/identity/dadata_response_id',rid,'RESOLVABLE' if rid in response_ids else absent if rid else 'NOT_APPLICABLE','raw response ID lookup; absent name evidence is not a fabricated response')
    native_index=native_index or {}
    def native_ref(path,key,value,role=None):
        if not value:return
        matches=native_index.get((key,value),[])
        valid=matches and all(m.get('company_candidate_id')==row['company_candidate_id'] and (role is None or m.get('semantic_role')==role) for m in matches)
        emit(path,value,'RESOLVABLE' if valid else 'BROKEN_POINTER' if matches else absent,'registered native defining record and company/role lookup')
    for i,t in enumerate(row.get('taxonomy_assignments',[])):
        sid=t.get('source_record_id')
        matches=[v for v in row.get('source_records',[]) if v.get('source_record_id')==sid]
        emit(f'/taxonomy_assignments/{i}/source_record_id',sid,'RESOLVABLE' if sid and len(matches)==1 else absent,'embedded selected assignment source')
    records=row.get('source_records',[])
    for i,s in enumerate(records):
        if s.get('artifact_ref'):artifact(f'/source_records/{i}/artifact_ref',s['artifact_ref'])
        if s.get('source_artifact_sha256'):
            found=any(a['sha256']==s['source_artifact_sha256'] for a in artifact_index.values())
            emit(f'/source_records/{i}/source_artifact_sha256',s['source_artifact_sha256'],'RESOLVABLE' if found else absent,'raw source hash')
    for role,component in row.get('geography',{}).items():
        for i,g in enumerate(component['facts']):
            native_ref(f'/geography/{role}/facts/{i}/geo_approval_decision_id','geo_approval_decision_id',g.get('geo_approval_decision_id'),role)
            for ident in json.loads(g.get('phase09_snapshot_candidate_ids_json') or '[]'):
                native_ref(f'/geography/{role}/facts/{i}/phase09_snapshot_candidate_ids_json','geo_verified_candidate_id',ident,role)
            raw=g.get('support_evidence_ids_json') or g.get('spark_geo_evidence_ids_json') or '[]'
            try:eids=json.loads(raw) if isinstance(raw,str) else raw
            except ValueError:eids=[];emit(f'/geography/{role}/{i}',raw,'BROKEN_POINTER','invalid evidence ID list')
            for eid in eids:
                matches=[s for s in records if s.get('evidence_id')==eid and s.get('company_candidate_id')==row['company_candidate_id']]
                emit(f'/geography/{role}/facts/{i}/support',eid,'RESOLVABLE' if len(matches)==1 else absent if not matches else 'BROKEN_POINTER','typed embedded evidence lookup')
    for name in ['revenue','employees']:
        for i,m in enumerate(row.get(name,{}).get('dimensions',[])):
            prefix=f'/{name}/dimensions/{i}'
            obs={o['observation_id']:o for o in m['observations']};ass={a['assessment_id']:a for a in m['assessments']};decs={d['decision_id']:d for d in m['decisions']}
            for aid,a in ass.items():emit(prefix+'/assessments/'+aid,a['observation_id'],'RESOLVABLE' if a['observation_id'] in obs and a['assessment']==obs[a['observation_id']] else 'BROKEN_POINTER','assessment observation/value linkage')
            for did,d in decs.items():
                try:validate_decision_integrity(d);valid=True
                except ValueError:valid=False
                emit(prefix+'/decisions/'+did,did,'RESOLVABLE' if valid else 'BROKEN_POINTER','decision payload digest')
                for key,pool in [('selected_observation_ids',obs),('assessment_ids',ass),('alternatives',obs)]:
                    for ident in d[key]:emit(prefix+'/decisions/'+did+'/'+key,ident,'RESOLVABLE' if ident in pool else 'BROKEN_POINTER','embedded financial link')
            for view in ['canonical_fact','latest_available','latest_verified','latest_source_reported']:
                v=m.get(view)
                if not v:emit(prefix+'/'+view,None,'NOT_APPLICABLE','no selected fact');continue
                for key,pool in [('observation_ids',obs),('assessment_ids',ass)]:
                    for ident in v.get(key,[]):emit(prefix+'/'+view+'/'+key,ident,'RESOLVABLE' if ident in pool else 'BROKEN_POINTER','selected view link')
                did=v.get('decision_id');emit(prefix+'/'+view+'/decision_id',did,'RESOLVABLE' if did in decs else 'BROKEN_POINTER','view decision')
            for oid,o in obs.items():
                for eid in o.get('evidence_ids',[]):
                    # External raw evidence is not identical to a validated observation object.
                    source=o.get('source_record',{})
                    sha=source.get('raw_artifact_sha256') or source.get('source_sha256') or source.get('input_sha256')
                    matched=sha and any(a['sha256']==sha for a in artifact_index.values())
                    emit(prefix+'/observations/'+oid+'/evidence_ids',eid,'RESOLVABLE' if matched else 'HISTORICAL_ARTIFACT_NOT_PRESENT' if historical else 'EXTERNAL_ARTIFACT_REQUIRED','raw evidence behind observation; normalized record alone is not raw source')
    if row.get('contract_version')=='COMPANY_SNAPSHOT_CANDIDATE_V2' and row.get('snapshot_row_id')==snapshot_digest(row):
        from .description_authorization import authorize_description_facts
        def walk(value):
            if isinstance(value,dict):
                if value.get('kind')=='SNAPSHOT_POINTER':
                    path=value['pointer']
                    try:resolve_pointer(row,path);status='RESOLVABLE'
                    except (KeyError,IndexError,ValueError,TypeError):status='BROKEN_POINTER'
                    emit(path,path,status,'authorized fact exact embedded JSON pointer')
                for v in value.values():walk(v)
            elif isinstance(value,list):
                for v in value:walk(v)
        walk(authorize_description_facts(row)['facts'])
    return entries


def audit_workspace(root):
    from .control_read import Reader
    reader=Reader(root);artifacts=reader.artifacts();index={a['artifact_id']:a for a in artifacts};responses=set()
    for a in artifacts:
        if a['artifact_type']=='DADATA_RESPONSES':
            for line in reader.content(a['artifact_id']).splitlines():
                o=json.loads(line);responses.add(o.get('dadata_response_id') or o.get('response_id'))
    native_index={}
    for a in artifacts:
        key={'GEO_APPROVAL_DECISIONS':'geo_approval_decision_id','GEO_VERIFIED_CANDIDATE_SNAPSHOT':'geo_verified_candidate_id'}.get(a['artifact_type'])
        if key:
            for rec in csv.DictReader(io.StringIO(reader.content(a['artifact_id']).decode('utf-8-sig'))):native_index.setdefault((key,rec[key]),[]).append(rec)
    result=[]
    for a in sorted(artifacts,key=lambda a:a['artifact_id']):
        if a['artifact_type'] not in {'IMPORTED_SNAPSHOT','SNAPSHOT_SNAPSHOT'}:continue
        historical=a['artifact_type']=='IMPORTED_SNAPSHOT'
        for line in reader.content(a['artifact_id']).splitlines():
            row=json.loads(line)
            for entry in audit_row(row,index,historical,responses,native_index):result.append({'snapshot_artifact_id':a['artifact_id'],'company_candidate_id':row['company_candidate_id'],'historical':historical,**entry})
    counts={s:sum(e['status']==s for e in result) for s in STATES}
    broken=[e for e in result if e['status']=='BROKEN_POINTER']
    return {'scope':'registered Snapshots and their explicit references; definition IDs excluded','counts':counts,'broken_current_pointers':sum(not e['historical'] for e in broken),'broken_historical_pointers':sum(e['historical'] for e in broken),'status':'BLOCKED' if broken else 'PASS','entries':result}
