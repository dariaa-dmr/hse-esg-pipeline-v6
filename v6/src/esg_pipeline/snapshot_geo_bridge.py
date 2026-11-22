"""Explicit native GEO -> Snapshot representation bridge, no new decisions/providers.

Original Phase10/11 records are retained in each projection. Any unresolved current
ID aborts the new Snapshot; historical imported snapshots are never rewritten.
"""
from copy import deepcopy
import json
from .description_capabilities import geo_capability


def ids(value):
    if not value:return []
    out=json.loads(value) if isinstance(value,str) else value
    if not isinstance(out,list) or any(not isinstance(v,str) or not v for v in out):raise ValueError('BROKEN_POINTER: malformed ID list')
    return out


def unique(rows,key,value):
    found=[r for r in rows if r.get(key)==value]
    if len(found)!=1:raise ValueError('BROKEN_POINTER: '+key+'='+value)
    return found[0]


NATIVE_APPROVED_STATUSES={'VERIFIED_PHASE09_CARRY_FORWARD','VERIFIED_PROVIDER_AGREEMENT','VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW','VERIFIED_DADATA_ONLY','VERIFIED_SPARK_ONLY','VERIFIED_SPARK_STRUCTURAL_OPERATION'}

def bridge(rows,candidates,spark_evidence,phase09,evidence,artifact_refs):
    result=deepcopy(rows)
    for row in result:
        additions={}
        for role,component in row['geography'].items():
            for fact in component['facts']:
                if fact['source_registry_version']!='GEO_SOURCE_REGISTRY_V2':continue # V1 remains original; no registry upgrade.
                native=deepcopy(fact.get('native_approved_fact',fact))
                if native.get('approval_status')!='APPROVED_SHADOW' or native.get('candidate_status') not in NATIVE_APPROVED_STATUSES:raise ValueError('BROKEN_POINTER: nonqualifying native approval')
                candidate_ids=ids(fact.get('phase09_snapshot_candidate_ids_json'))
                if not candidate_ids:raise ValueError('BROKEN_POINTER: approved fact lacks native candidate')
                linked=[];precisions=set()
                for candidate_id in candidate_ids:
                    c=unique(candidates,'geo_verified_candidate_id',candidate_id)
                    if c.get('candidate_status')!=native['candidate_status']:raise ValueError('BROKEN_POINTER: native candidate status differs')
                    if c['company_candidate_id']!=row['company_candidate_id'] or c['semantic_role']!=role:raise ValueError('BROKEN_POINTER: candidate identity/role')
                    for eid in ids(c.get('spark_geo_evidence_ids_json')):
                        e=unique(spark_evidence,'spark_geo_evidence_id',eid)
                        if e.get('evidence_status')!='ACCEPTED' or e.get('company_candidate_id')!=row['company_candidate_id'] or e.get('semantic_role_claim')!=role:raise ValueError('BROKEN_POINTER: inadmissible support')
                        if e.get('normalized_address')!=c.get('normalized_address') and c.get('verification_scope')=='LEGAL_ADDRESS':raise ValueError('BROKEN_POINTER: address support differs')
                        linked.append((eid,e['provider'],e.get('evidence_type'),e,'spark_evidence'))
                        # Existing explicit native LEGAL_ADDRESS scope, not inferred geocoding accuracy.
                        if c.get('verification_scope')=='LEGAL_ADDRESS' and e.get('normalized_address'):precisions.add('ADDRESS')
                    for pid in ids(c.get('phase09_snapshot_candidate_ids_json')):
                        p=unique(phase09,'geo_snapshot_candidate_id',pid)
                        if p['company_candidate_id']!=row['company_candidate_id'] or p['semantic_role']!=role or p.get('verification_tier')!='VERIFIED':raise ValueError('BROKEN_POINTER: Phase09 support')
                        if p.get('precision'):precisions.add(p['precision'])
                        for eid in ids(p.get('support_evidence_ids_json')):
                            e=unique(evidence,'geo_evidence_id',eid)
                            if e.get('provider') not in ids(p.get('trusted_support_providers_json')):continue
                            if e.get('company_candidate_id')!=row['company_candidate_id']:raise ValueError('BROKEN_POINTER: evidence identity')
                            linked.append((eid,e['provider'],e.get('evidence_type'),e,'geo_evidence'))
                if not linked:raise ValueError('BROKEN_POINTER: no native typed support')
                # Phase10/11 approve typed *legal-address* contracts. Raw Phase09
                # may also carry DaData coordinates, which are not an authorized
                # proof of a REGISTRATION region under Registry V2. Those bytes
                # remain reachable through the original Phase09 candidate IDs,
                # but must never be projected as VERIFIED support or coordinates.
                # Only REGISTRATION/REGION, with no address/coordinates in the
                # native approved fact, may exclude this exact contextual type.
                if (role=='REGISTRATION' and fact.get('approval_scope')=='REGION'
                        and fact.get('precision')=='REGION'
                        and not any(fact.get(k) for k in ('normalized_address','latitude','longitude'))):
                    context=[entry for entry in linked if
                        entry[1]=='DADATA' and entry[2]=='DADATA_LEGAL_ADDRESS_COORDINATES'
                        and entry[4]=='geo_evidence']
                    if context:
                        declared=set()
                        contracts_valid=True
                        for candidate_id in candidate_ids:
                            candidate=unique(candidates,'geo_verified_candidate_id',candidate_id)
                            try:
                                raw=candidate.get('support_evidence_contracts_json','')
                                contracts=json.loads(raw) if isinstance(raw,str) else raw
                                if not isinstance(contracts,list) or not contracts:raise ValueError('contracts missing')
                                typed={(item['provider'],item['evidence_type']) for item in contracts
                                       if isinstance(item,dict) and isinstance(item.get('provider'),str)
                                       and isinstance(item.get('evidence_type'),str)
                                       and item['provider'] and item['evidence_type']}
                                if len(typed)!=len(contracts):raise ValueError('malformed/duplicate contracts')
                                declared.update(typed)
                                if {pair[0] for pair in typed}!=set(ids(candidate.get('support_providers_json'))):
                                    raise ValueError('contract/provider mismatch')
                            except (ValueError,TypeError,KeyError,AttributeError):
                                contracts_valid=False
                                break
                        authoritative=[entry for entry in linked if entry not in context]
                        # Never throw away unregistered or missing authoritative evidence.
                        # No context-only evidence may stand in for a declared type.
                        observed={(entry[1],entry[2]) for entry in authoritative}
                        if (contracts_valid and declared and declared==observed
                                and {pair[0] for pair in declared}==set(ids(fact.get('support_providers_json')))
                                and all(not geo_capability(fact['source_registry_version'],p,t,role)[0]
                                        for p,t in declared)):
                            linked=authoritative
                # Continue to fail closed for all remaining unauthorized evidence.
                failures=[geo_capability(fact['source_registry_version'],provider,etype,role)[0] for _,provider,etype,_,_ in linked]
                if any(failures):
                    fact['bridge_status']='CAPABILITY_UNRESOLVED';fact['bridge_errors']=sorted(set(x for x in failures if x));continue
                if set(ids(fact['support_providers_json']))!={p for _,p,_,_,_ in linked}:raise ValueError('BROKEN_POINTER: provider support differs')
                support=[]
                for eid,provider,etype,e,artifact_role in linked:
                    sid='GEO_NATIVE_'+eid;support.append(sid)
                    additions[eid]=dict(source_record_id=sid,evidence_id=eid,source=provider,evidence_type=etype,semantic_role=role,status='VERIFIED',company_candidate_id=row['company_candidate_id'],record_kind='NATIVE_GEO_SUPPORT',native_record=deepcopy(e),artifact_ref=artifact_refs[artifact_role])
                fact['native_approved_fact']=native
                fact['native_candidate_records']=[deepcopy(unique(candidates,'geo_verified_candidate_id',v)) for v in candidate_ids]
                fact['candidate_status']='VERIFIED' # supported by approved V2 decision + exact active typed evidence above
                fact['support_evidence_ids_json']=json.dumps(sorted({e[0] for e in linked}))
                fact['support_source_record_ids_json']=json.dumps(sorted(set(support)))
                if not fact.get('precision') and fact['approval_scope']=='LEGAL_ADDRESS' and precisions=={'ADDRESS'}:fact['precision']='ADDRESS'
                fact['bridge_status']='RESOLVED_NATIVE_V2'
        row['source_records'].extend(additions[k] for k in sorted(additions))
    return result
