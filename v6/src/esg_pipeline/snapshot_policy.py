"""Attach authoritative policy decisions to the existing company snapshot assembly."""
from copy import deepcopy
from .rfsd import digest
from .evidence_policy import build_snapshot, CONTRACT


def validate_decision_integrity(decision):
    """Reject a changed persisted payload; the ID itself is outside the hash."""
    payload = {k: v for k, v in decision.items() if k != 'decision_id'}
    if decision.get('decision_id') != 'DEC_' + digest(payload):
        raise ValueError('decision payload integrity failure')


def integrate(rows, policy, bundle, artifact):
    # Verify decisions, not just bytes: only the current supported policy can govern.
    if policy.get('contract') != CONTRACT or build_snapshot(bundle) != policy:
        raise ValueError('policy result does not match current policy and input bundle')
    if {r['company_candidate_id'] for r in rows} != set(bundle['cohort']):
        raise ValueError('policy/snapshot cohort mismatch')
    companies={c['company_id']:c for c in policy['companies']}
    for row in rows:
        row['contract_version']='COMPANY_SNAPSHOT_CANDIDATE_V2'
        cid=row['company_candidate_id']; metrics=companies[cid]['metrics']
        for name in ('revenue','employees'):
            dimensions=[m for m in metrics if m['dimension'][0]==name]
            if not dimensions:continue  # Explicit policy scope: legacy uncovered metrics retained.
            legacy=row[name];resolved=[]
            for m in dimensions:
                observations=[o for o in policy['observations'] if o['company_id']==cid and [o[k] for k in ('metric','measurement_semantics','entity_scope','unit')]==m['dimension']]
                assessments=[]
                for o in observations:
                    a=dict(observation_id=o['observation_id'],policy_version=CONTRACT,policy_snapshot_digest=policy['snapshot_digest'],assessment=deepcopy(o))
                    a['assessment_id']='ASM_'+digest(a);assessments.append(a)
                by_id={a['observation_id']:a['assessment_id'] for a in assessments}
                decisions=[];views={}
                for view in ('latest_available','latest_verified','latest_source_reported'):
                    v=deepcopy(m[view]); selected=v['value'] is not None and v['status'] in {'VERIFIED','VERIFIED_SOURCE_PREFERRED','SOURCE_REPORTED'}
                    ids=v.get('observation_ids',[]) if selected else []
                    if any(i not in by_id for i in ids):raise ValueError('policy observation link missing')
                    dec=dict(policy_version=CONTRACT,policy_snapshot_digest=policy['snapshot_digest'],company_id=cid,dimension=m['dimension'],view=view,result=v,selected_observation_ids=ids,assessment_ids=[by_id[i] for i in ids],alternatives=[o['observation_id'] for o in observations])
                    # Freeze the payload by ownership: no view or policy object shares
                    # its nested containers. Enrichment happens only on the view.
                    dec=deepcopy(dec)
                    dec['decision_id']='DEC_'+digest(dec);decisions.append(dec)
                    v.update(observation_ids=deepcopy(ids),assessment_ids=deepcopy(dec['assessment_ids']),decision_id=dec['decision_id'],policy_version=CONTRACT)
                    if not selected:v.update(value=None,canonical=False)
                    views[view]=v
                canonical=deepcopy(views['latest_verified']) if views['latest_verified'].get('canonical') and views['latest_verified']['value'] is not None else None
                resolved.append(dict(dimension=m['dimension'],reference_year=m['reference_year'],reference_year_evidence_ids=m['reference_year_evidence_ids'],outcome=m['outcome'],search=m['search'],canonical_fact=canonical,**views,observations=observations,assessments=assessments,decisions=decisions,description=deepcopy(m['description'])))
            # No scalar flattening across incompatible measures.
            row[name]=dict(decision_layer=CONTRACT,policy_artifact=artifact,policy_snapshot_digest=policy['snapshot_digest'],dimensions=resolved,legacy_projection=legacy)
            if name=='revenue':
                row['blockers']=[b for b in row['blockers'] if b not in {'FINANCIAL_PROJECTION_MISSING','FINANCIAL_REQUIRES_REVIEW'}]
                if any(d['latest_available']['value'] is None for d in resolved):row['blockers'].append('FINANCIAL_REQUIRES_REVIEW')
            else:
                row['blockers']=[b for b in row['blockers'] if b not in {'EMPLOYEES_NOT_COLLECTED','EMPLOYEES_CONFLICT'}]
                if any(d['latest_available']['value'] is None for d in resolved):row['blockers'].append('EMPLOYEES_POLICY_UNRESOLVED')
        row['blockers']=sorted(set(row['blockers']))
        payload={k:v for k,v in row.items() if k!='snapshot_row_id'}
        payload['input_artifacts']=sorted([dict(artifact_type=a['artifact_type'],sha256=a['sha256']) for a in row['input_artifacts']],key=digest)
        row['snapshot_row_id']=digest(payload)
        for name in ('revenue', 'employees'):
            for metric in row[name].get('dimensions', []):
                for decision in metric['decisions']:
                    validate_decision_integrity(decision)
    return rows
