"""Description-only authorization v2. Pure Snapshot projection; no I/O/enrichment."""
from copy import deepcopy
import json
from .rfsd import digest
from .snapshot_policy import validate_decision_integrity
from .description_capabilities import (geo_evidence_capabilities, financial_capability,
    REGISTRY_REFERENCES, FINANCIAL_CAPABILITIES_DIGEST)

POLICY_VERSION = 'DESCRIPTION_AUTHORIZATION_POLICY_V2'
ORDER = {name: i for i, name in enumerate(('company_name', 'sector', 'industry', 'subindustry',
         'registration_region', 'headquarters', 'operation_region', 'operation_location', 'revenue', 'employees'))}
DENIED = {'SOURCE_REPORTED', 'REVIEW', 'UNKNOWN', 'CONFLICT', 'REJECTED', 'DEFERRED', 'UNRESOLVED', 'INVALID', 'OUT_OF_SCOPE', 'QUARANTINED'}
POLICY_DEFINITION = dict(version=POLICY_VERSION, allow=list(ORDER), deny=sorted(DENIED),
    pending=['founding_year', 'additional_claims'], finance='VERIFIED_CANONICAL_AND_EXISTING_DESCRIPTION_PERMISSION',
    identity='PASS_VERIFIED_DADATA_INN_PREFERRED_NAME_VERIFIED', taxonomy='PASS_CANONICAL_LINKED_SOURCE_RECORD',
    geo='PINNED_ACTIVE_TYPED_CAPABILITY_APPROVED_ROLE_EXACT', operation_limit=None, infer=False,
    geo_registries=REGISTRY_REFERENCES, financial_capabilities_digest=FINANCIAL_CAPABILITIES_DIGEST,
    p1_p2_provenance='SNAPSHOT_POINTER_ONLY', reasons='MULTIPLE_PRESERVED', categories='INDEPENDENT')
POLICY_DIGEST = digest(POLICY_DEFINITION)


def snapshot_digest(row):
    payload = {k: v for k, v in row.items() if k != 'snapshot_row_id'}
    payload['input_artifacts'] = sorted([dict(artifact_type=a['artifact_type'], sha256=a['sha256']) for a in row['input_artifacts']], key=digest)
    return digest(payload)


def reason(status, fallback='NOT_AUTHORIZED'):
    status = str(status or '').upper()
    if status == 'SOURCE_REPORTED': return 'SOURCE_REPORTED_NOT_AUTHORIZED'
    for token in ('CONFLICT','REJECTED','DEFERRED','REVIEW','UNKNOWN','UNRESOLVED','INVALID','OUT_OF_SCOPE','QUARANTINED'):
        if token in status: return token
    if status in {'NOT_COLLECTED','NOT_CHECKED','NO_USABLE_VALUE','NOT_FOUND_IN_SUPPLIED_OBSERVATIONS',''}: return 'NOT_PRESENT'
    return fallback


def text_value(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip().upper() not in DENIED and not any(ord(c)<32 for c in value)


def json_ids(value):
    try: ids = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError): return []
    return sorted(set(ids)) if isinstance(ids, list) and all(isinstance(x,str) and x for x in ids) else []


def pointer(path):
    return dict(kind='SNAPSHOT_POINTER', pointer=path)


def authorize_description_facts(snapshot):
    """Return immutable-by-ownership facts and decisions, never modify the Snapshot.

    Snapshot pointers address real embedded state, not fabricated historical IDs.
    Missing upstream observation/assessment IDs remain explicit limitations.
    """
    row = deepcopy(snapshot)
    if row.get('contract_version') != 'COMPANY_SNAPSHOT_CANDIDATE_V2' or snapshot_digest(row) != row.get('snapshot_row_id'):
        raise ValueError('description authorization requires intact Snapshot V2')
    cid = row['company_candidate_id']; allowed = []; decisions = []
    def reject(metric, path, code, disposition='DENY', *, codes=(), statuses=None, capabilities=None):
        node=row
        try:
            for key in path.strip('/').split('/'):
                if key:node=node[int(key)] if isinstance(node,list) else node[key]
        except (KeyError,IndexError,TypeError,ValueError):node={}
        if statuses is None and isinstance(node,dict):
            statuses={k:node[k] for k in ('status','verification_status','resolution_outcome_shadow',
                'taxonomy_outcome_shadow','approval_status','candidate_status','temporal_status','trust','quality_status') if k in node}
        rec = dict(metric=metric, snapshot_pointer=path, disposition=disposition, reason_code=code,
                   primary_reason_code=code, reason_codes=sorted(set([code,*codes])),
                   observed_statuses=deepcopy(statuses or {}), capability_refs=deepcopy(capabilities or []),
                   policy_version=POLICY_VERSION, policy_digest=POLICY_DIGEST, snapshot_row_id=row['snapshot_row_id'])
        rec['authorization_id']='DA_'+digest(rec); decisions.append(rec)
    def admit(metric, value, path, trace, **fields):
        if not text_value(value):
            reject(metric,path,reason(value) if str(value).strip().upper() in DENIED else 'NOT_PRESENT'); return
        fact = dict(metric=metric, value=value, **fields)
        trace = dict(deepcopy(trace), snapshot_version=row['contract_version'], snapshot_row_id=row['snapshot_row_id'],
                     provenance_mode=trace['provenance_scope'], fact_ref=pointer(path))
        fact['fact_id']='DF_'+digest(dict(fact=fact, provenance=trace))
        rec=dict(metric=metric, fact_id=fact['fact_id'], snapshot_pointer=path, disposition='ALLOW', reason_code='AUTHORIZED', primary_reason_code='AUTHORIZED',
                 reason_codes=['AUTHORIZED'], observed_statuses={'selected_status':fields.get('status')},
                 capability_refs=deepcopy(trace.get('capability_refs',[])),
                 policy_version=POLICY_VERSION, policy_digest=POLICY_DIGEST, snapshot_row_id=row['snapshot_row_id'])
        rec['authorization_id']='DA_'+digest(rec); decisions.append(rec)
        allowed.append(dict(fact=fact, provenance=trace, authorization=deepcopy(rec)))

    # Name requires the native resolved identity contract. No name/INN/URL inference.
    identity=row.get('identity',{}); name=identity.get('preferred_name_candidate')
    if identity.get('company_candidate_id') not in (None,cid):
        reject('company_name','/identity','CONFLICT')
    elif identity.get('resolution_outcome_shadow')!='PASS':
        reject('company_name','/identity',reason(identity.get('resolution_outcome_shadow') or identity.get('verification_status')))
    elif identity.get('verification_status')!='VERIFIED_DADATA_INN' or identity.get('preferred_name_verified') not in ('1',True):
        reject('company_name','/identity',reason(identity.get('verification_status')))
    elif identity.get('preferred_name_source')!='DADATA' or not identity.get('dadata_response_id'):
        reject('company_name','/identity','PROVENANCE_INCOMPLETE')
    elif name!=identity.get('CompanyName_dadata'):
        reject('company_name','/identity','CONFLICT')
    else:
        admit('company_name',name,'/identity/preferred_name_candidate',dict(
            observation_refs=[dict(kind='DADATA_RESPONSE_ID',id=identity['dadata_response_id']),pointer('/identity/CompanyName_dadata')],
            assessment_refs=[pointer('/identity/verification_status'),pointer('/identity/resolution_outcome_shadow')],
            decision_refs=[pointer('/identity/preferred_name_candidate'),pointer('/identity/preferred_name_verified')],
            upstream_policy_version=None, upstream_assessment_id=None, upstream_decision_id=None,
            capability_refs=[dict(kind='NATIVE_RESOLUTION_CONTRACT',provider='DADATA',rule='VERIFIED_DADATA_INN')],
            provenance_scope='SNAPSHOT_EMBEDDED_RESOLUTION',
            limitations=['UPSTREAM_POLICY_VERSION_NOT_EMBEDDED','NO_SEPARATE_IDENTITY_ASSESSMENT_DECISION_IDS']),status='VERIFIED')

    # Each passed assignment is retained; multi-label classification is not a conflict.
    assignments=row.get('taxonomy_assignments',[]); sources=row.get('source_records',[])
    for metric in ('sector','industry','subindustry'):
        key='canonical_'+metric+'_shadow'
        if not assignments:reject(metric,'/taxonomy_assignments','NOT_PRESENT')
        for i,t in enumerate(assignments):
            path=f'/taxonomy_assignments/{i}/{key}'; sid=t.get('source_record_id')
            if t.get('taxonomy_outcome_shadow')!='PASS':
                reject(metric,path,reason(t.get('taxonomy_outcome_shadow')));continue
            matches=[(j,s) for j,s in enumerate(sources) if sid and s.get('source_record_id')==sid]
            if len(matches)!=1:
                reject(metric,path,'PROVENANCE_INCOMPLETE');continue
            j,s=matches[0]
            if s.get('company_candidate_id')!=cid or s.get('taxonomy_outcome_shadow')!='PASS' or s.get(key)!=t.get(key):
                reject(metric,path,'CONFLICT');continue
            admit(metric,t.get(key),path,dict(observation_refs=[pointer(f'/source_records/{j}'),dict(kind='SOURCE_RECORD_ID',id=sid)],
                assessment_refs=[pointer(f'/source_records/{j}/taxonomy_outcome_shadow')],decision_refs=[pointer(path)],
                upstream_policy_version=None, upstream_assessment_id=None, upstream_decision_id=None,
                capability_refs=[dict(kind='NATIVE_TAXONOMY_ASSIGNMENT',rule='PASS_CANONICAL_LINKED_SOURCE_RECORD',field=key)],
                provenance_scope='SNAPSHOT_EMBEDDED_TAXONOMY',
                limitations=['UPSTREAM_POLICY_VERSION_NOT_EMBEDDED','NO_SEPARATE_TAXONOMY_ASSESSMENT_DECISION_IDS']),status='PASS')

    # Approved GEO facts already contain role-specific decisions. Never map roles.
    for role,metrics in [('REGISTRATION',['registration_region']),('HEADQUARTERS',['headquarters']),('OPERATION',['operation_region','operation_location'])]:
        component=row.get('geography',{}).get(role,{})
        base='/geography/'+role
        if component.get('status')!='APPROVED_SHADOW':
            for metric in metrics:reject(metric,base,reason(component.get('status')))
            continue
        geo=component.get('facts',[])
        if not geo:
            for metric in metrics:reject(metric,base,'NOT_PRESENT')
        # Singular roles cannot silently select one inconsistent approved location.
        locations={(g.get('normalized_region'),g.get('normalized_address')) for g in geo}
        if role!='OPERATION' and len(locations)>1:
            for metric in metrics:reject(metric,base,'CONFLICT')
            continue
        for i,g in enumerate(geo):
            path=f'{base}/facts/{i}'
            code=None
            if g.get('semantic_role')!=role or g.get('company_candidate_id')!=cid:code='CONFLICT'
            elif g.get('approval_status')!='APPROVED_SHADOW':code=reason(g.get('approval_status'))
            elif g.get('candidate_status')!='VERIFIED':code=reason(g.get('candidate_status'))
            elif g.get('temporal_status') not in {'DATE_NOT_AVAILABLE','LATEST_VERIFIED_DATE_AVAILABLE'}:code=reason(g.get('temporal_status'))
            elif not all(g.get(k) for k in ('geo_approved_fact_id','geo_approval_decision_id','policy_id','source_registry_version')) or not json_ids(g.get('support_evidence_ids_json')):code='PROVENANCE_INCOMPLETE'
            if code:
                for metric in metrics:reject(metric,path,code)
                continue
            capability_errors, capability_refs = geo_evidence_capabilities(g,row)
            if capability_errors:
                for metric in metrics:reject(metric,path,capability_errors[0],codes=capability_errors,capabilities=capability_refs,
                    statuses={'approval_status':g.get('approval_status'),'candidate_status':g.get('candidate_status')})
                continue
            trace=dict(capability_refs=capability_refs, observation_refs=[dict(kind='GEO_EVIDENCE_ID',id=e) for e in json_ids(g['support_evidence_ids_json'])],
                assessment_refs=[pointer(path+'/candidate_status')]+[dict(kind='GEO_VERIFIED_CANDIDATE_ID',id=e) for e in json_ids(g.get('phase09_snapshot_candidate_ids_json'))],
                decision_refs=[dict(kind='GEO_APPROVAL_DECISION_ID',id=g['geo_approval_decision_id']),pointer(path+'/approval_status')],
                upstream_fact_id=g['geo_approved_fact_id'],upstream_policy_version=g['policy_id'],source_registry_version=g['source_registry_version'],
                provenance_scope='SNAPSHOT_EMBEDDED_GEO_APPROVAL',limitations=['EXTERNAL_GEO_EVIDENCE_NOT_FETCHED'])
            region=g.get('normalized_region');address=g.get('normalized_address')
            location_allowed=g.get('approval_scope') in {'LEGAL_ADDRESS','MULTIPLE_LOCATIONS'} and g.get('precision') in {'ADDRESS','BUILDING','EXACT','COORDINATES'}
            for metric in metrics:
                is_location=metric=='operation_location' or metric=='headquarters' and location_allowed and bool(address)
                if metric=='operation_location' and not location_allowed:
                    reject(metric,path,'NOT_AUTHORIZED');continue
                val=address if is_location else region;field='normalized_address' if is_location else 'normalized_region'
                admit(metric,val,path+'/'+field,trace,status='APPROVED_SHADOW',semantic_role=role,
                      precision='LOCATION' if is_location else 'REGION')

    for metric in ('revenue','employees'):
        component=row.get(metric,{})
        dims=component.get('dimensions',[])
        if not dims:reject(metric,'/'+metric,'NOT_PRESENT',codes=['OBSERVATION_ABSENT'] if not component.get('observations') else ['NOT_AUTHORIZED'])
        for i,m in enumerate(dims):
            path=f'/{metric}/dimensions/{i}';fact=m.get('canonical_fact'); permission=m.get('description',{})
            # Preserve each denial dimension; READY never upgrades SOURCE_REPORTED.
            observations=m.get('observations',[])
            if not observations:
                reject(metric,path+'/observations','NOT_PRESENT',codes=['OBSERVATION_ABSENT'])
            for j,o in enumerate(observations):
                cap_code,cap_ref=financial_capability(o)
                codes=[]
                if o.get('trust')!='VERIFIED':codes.append(reason(o.get('trust')))
                if o.get('quality_status')!='READY':codes.append(reason(o.get('quality_status')))
                if o.get('origin')!='SOURCE':codes.append('NOT_AUTHORIZED')
                if o.get('value') is None:codes.extend(['NOT_PRESENT','VALUE_ABSENT'])
                if cap_code:codes.append(cap_code)
                if codes:
                    reject(metric,f'{path}/observations/{j}',codes[0],codes=codes,
                        statuses={k:o.get(k) for k in ('trust','quality_status','origin')},capabilities=[cap_ref])
            if not fact or fact.get('value') is None:
                available=m.get('latest_available',{});status=available.get('status')
                if status=='NO_USABLE_VALUE':status=m.get('outcome')
                if status=='REVIEW' and available.get('discrepancy_recorded') is True:status='CONFLICT'
                reject(metric,path+'/canonical_fact',reason(status),codes=['REVIEW'] if status=='CONFLICT' else [],
                    statuses={'latest_available':available.get('status'),'outcome':m.get('outcome')});continue
            if fact.get('canonical') is not True or fact.get('status') not in {'VERIFIED','VERIFIED_SOURCE_PREFERRED'}:
                reject(metric,path+'/canonical_fact',reason(fact.get('status')));continue
            if permission.get('authorized') is not True:
                reject(metric,path+'/description','NOT_AUTHORIZED',codes=['UPSTREAM_POLICY_NOT_AUTHORIZED']);continue
            if fact!=m.get('latest_verified'):raise ValueError('description canonical/verified mismatch')
            ds=[d for d in m.get('decisions',[]) if d.get('decision_id')==fact.get('decision_id') and d.get('view')=='latest_verified']
            if len(ds)!=1:raise ValueError('description financial decision missing')
            dec=ds[0];validate_decision_integrity(dec)
            expected = dict(dec['result'], observation_ids=dec['selected_observation_ids'],
                            assessment_ids=dec['assessment_ids'], decision_id=dec['decision_id'], policy_version=dec['policy_version'])
            if fact != expected or dec['company_id'] != cid or dec['dimension'] != m['dimension']:
                raise ValueError('description financial fact/decision mismatch')
            ids=fact.get('observation_ids',[]);aids=fact.get('assessment_ids',[])
            if not ids or ids!=permission.get('observation_ids') or ids!=dec.get('selected_observation_ids') or aids!=dec.get('assessment_ids') or len(ids)!=len(aids):
                raise ValueError('description financial provenance mismatch')
            obs={o['observation_id']:o for o in m.get('observations',[])};asm={a['assessment_id']:a for a in m.get('assessments',[])}
            capability_refs=[]
            for oid,aid in zip(ids,aids):
                o=obs.get(oid);a=asm.get(aid)
                if not o or not a or o.get('trust')!='VERIFIED' or o.get('quality_status')!='READY' or o.get('origin')!='SOURCE' :
                    raise ValueError('description selected financial observation inadmissible')
                cap_code,cap_ref=financial_capability(o)
                if cap_code or o.get('admissible_for_canonical_use') is not True:
                    raise ValueError('description financial capability inadmissible')
                capability_refs.append(cap_ref)
                if a.get('assessment')!=o or a.get('observation_id')!=oid or aid!='ASM_'+digest({k:v for k,v in a.items() if k!='assessment_id'}):
                    raise ValueError('description selected financial assessment mismatch')
            d=m['dimension']
            trace=dict(capability_refs=capability_refs, observation_ids=ids,assessment_ids=aids,decision_id=dec['decision_id'],policy_version=dec['policy_version'],
                policy_snapshot_digest=dec['policy_snapshot_digest'],observation_refs=[dict(kind='OBSERVATION_ID',id=x) for x in ids],
                assessment_refs=[dict(kind='ASSESSMENT_ID',id=x) for x in aids],decision_refs=[dict(kind='DECISION_ID',id=dec['decision_id'])],
                upstream_policy_version=dec['policy_version'],provenance_scope='ADDRESSABLE_FINANCIAL_CHAIN',limitations=[])
            admit(metric,fact['value'],path+'/canonical_fact',trace,status=fact['status'],reference_period=fact['year'],
                measurement_semantics=d[1],entity_scope=d[2],unit=d[3])
    reject('founding_year','/identity','PENDING_POLICY','PENDING')
    reject('additional_claims','/','NOT_AUTHORIZED')
    # No truncation. All confirmed OPERATION locations are retained in stable order.
    allowed.sort(key=lambda x:(ORDER[x['fact']['metric']],str(x['fact'].get('value','')),digest(x['fact'])))
    decisions.sort(key=lambda x:(ORDER.get(x['metric'],100),x['snapshot_pointer'],x['reason_code'],x['authorization_id']))
    result=dict(policy_version=POLICY_VERSION,policy_digest=POLICY_DIGEST,snapshot_row_id=row['snapshot_row_id'],facts=allowed,decisions=decisions)
    result['authorization_digest']=digest(result)
    return result
