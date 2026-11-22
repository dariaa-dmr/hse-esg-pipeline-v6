"""Deterministic, fail-closed Snapshot V2 -> description input boundary."""
from copy import deepcopy
from .evidence_policy import build_snapshot, CONTRACT as POLICY_CONTRACT
from .rfsd import digest
from .snapshot_policy import validate_decision_integrity

from .description_authorization import authorize_description_facts

CONTRACT = 'DESCRIPTION_INPUT_V2'


def snapshot_digest(row):
    payload = {k: v for k, v in row.items() if k != 'snapshot_row_id'}
    payload['input_artifacts'] = sorted(
        [dict(artifact_type=a['artifact_type'], sha256=a['sha256']) for a in row['input_artifacts']], key=digest)
    return digest(payload)


class DescriptionInputBuilder:
    def __init__(self, policy, policy_bundle, snapshot_artifact, policy_artifact):
        if policy.get('contract') != POLICY_CONTRACT or build_snapshot(policy_bundle) != policy:
            raise ValueError('description policy integrity failure')
        for ref in (snapshot_artifact, policy_artifact):
            if not ref.get('artifact_id') or len(ref.get('sha256', '')) != 64:
                raise ValueError('registered artifact reference required')
        self._policy = deepcopy(policy)
        self._snapshot_artifact = deepcopy(snapshot_artifact)
        self._policy_artifact = deepcopy(policy_artifact)
        self._metrics = {c['company_id']: {tuple(m['dimension']): m for m in c['metrics']} for c in self._policy['companies']}

    def build(self, row):
        if row.get('contract_version') != 'COMPANY_SNAPSHOT_CANDIDATE_V2':
            raise ValueError('Snapshot V2 required; legacy description inference disabled')
        if snapshot_digest(row) != row.get('snapshot_row_id'):
            raise ValueError('snapshot row integrity failure')
        cid = row['company_candidate_id']
        if cid not in self._metrics:
            raise ValueError('snapshot outside policy cohort')
        facts, excluded = [], []
        for name in ('revenue', 'employees'):
            component = row[name]
            if 'dimensions' not in component:
                excluded.append(dict(component=name, reason='NO_AUTHORITATIVE_DESCRIPTION_DECISION'))
                continue
            if (component['decision_layer'] != POLICY_CONTRACT or
                component['policy_snapshot_digest'] != self._policy['snapshot_digest'] or
                component['policy_artifact'] != self._policy_artifact or
                not any(a['artifact_id'] == self._policy_artifact['artifact_id'] and a['sha256'] == self._policy_artifact['sha256'] for a in row['input_artifacts'])):
                raise ValueError('snapshot policy reference mismatch')
            dimensions = component['dimensions']
            if len({tuple(m['dimension']) for m in dimensions}) != len(dimensions):
                raise ValueError('duplicate snapshot dimension')
            expected = {d for d in self._metrics[cid] if d[0] == name}
            if {tuple(m['dimension']) for m in dimensions} != expected:
                raise ValueError('snapshot policy dimension coverage mismatch')
            for m in dimensions:
                d = tuple(m['dimension']); original = self._metrics[cid][d]
                if m['description'] != original['description']:
                    raise ValueError('description authorization mismatch')
                # Verify the authoritative selected decision even when no fact is admitted.
                for dec in m['decisions']:
                    validate_decision_integrity(dec)
                    if (dec['company_id'] != cid or tuple(dec['dimension']) != d or
                        dec['policy_version'] != POLICY_CONTRACT or
                        dec['policy_snapshot_digest'] != self._policy['snapshot_digest'] or
                        dec['result'] != original[dec['view']]):
                        raise ValueError('decision policy mismatch')
                permission = original['description']
                if permission.get('authorized') is not True:
                    excluded.append(dict(component=name, dimension=list(d), reason='POLICY_NOT_AUTHORIZED'))
                    continue
                fact = m.get('canonical_fact')
                if not fact or fact != m['latest_verified'] or fact.get('canonical') is not True or fact['value'] is None or fact['status'] not in {'VERIFIED', 'VERIFIED_SOURCE_PREFERRED'}:
                    raise ValueError('authorized canonical fact missing')
                decisions = [x for x in m['decisions'] if x['decision_id'] == fact.get('decision_id') and x['view'] == 'latest_verified']
                if len(decisions) != 1:
                    raise ValueError('selected decision unresolved')
                dec = decisions[0]
                ids = permission['observation_ids']
                if not ids or fact['observation_ids'] != ids or dec['selected_observation_ids'] != ids or fact['assessment_ids'] != dec['assessment_ids']:
                    raise ValueError('selected provenance mismatch')
                view = deepcopy(original['latest_verified'])
                view.update(observation_ids=ids, assessment_ids=dec['assessment_ids'], decision_id=dec['decision_id'], policy_version=POLICY_CONTRACT)
                if fact != view:
                    raise ValueError('canonical value differs from policy')
                obs = {o['observation_id']: o for o in m['observations']}
                assessments = {a['assessment_id']: a for a in m['assessments']}
                authoritative = {o['observation_id']: o for o in self._policy['observations']}
                if len(ids) != len(dec['assessment_ids']):
                    raise ValueError('assessment cardinality mismatch')
                for oid, aid in zip(ids, dec['assessment_ids']):
                    a = assessments.get(aid); o = obs.get(oid)
                    if not a or not o or o != authoritative.get(oid) or o['trust'] != 'VERIFIED' or o['quality_status'] != 'READY':
                        raise ValueError('selected observation inadmissible')
                    if (aid != 'ASM_' + digest({k: v for k, v in a.items() if k != 'assessment_id'}) or
                        a['observation_id'] != oid or a['assessment'] != o or a['policy_version'] != POLICY_CONTRACT or a['policy_snapshot_digest'] != self._policy['snapshot_digest']):
                        raise ValueError('selected assessment integrity failure')
        authorization = authorize_description_facts(row)
        facts = authorization['facts']
        excluded = [x for x in authorization['decisions'] if x['disposition'] != 'ALLOW']
        result = dict(contract=CONTRACT, snapshot_version=row['contract_version'], snapshot_row_id=row['snapshot_row_id'],
                      company_candidate_id=cid, snapshot_artifact=deepcopy(self._snapshot_artifact),
                      policy_artifact=deepcopy(self._policy_artifact), policy_snapshot_digest=self._policy['snapshot_digest'],
                      authorization=authorization,
                      status='READY' if facts else 'BLOCKED_NO_AUTHORIZED_FACTS', facts=facts, excluded=excluded,
                      model_input=dict(facts=[deepcopy(x['fact']) for x in facts]))
        result['input_bundle_id'] = 'DI_' + digest(result)
        return result
