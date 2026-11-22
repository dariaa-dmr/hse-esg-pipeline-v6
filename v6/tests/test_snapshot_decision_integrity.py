"""D01: persisted decision hashes and isolation from mutable snapshot views."""
from copy import deepcopy
import json
import pytest
from esg_pipeline.rfsd import digest
from esg_pipeline.evidence_policy import build_snapshot
from esg_pipeline.snapshot_policy import integrate, validate_decision_integrity
from test_snapshot_policy_integration import cards
from test_evidence_policy import bundle, reported, observation

@pytest.mark.parametrize('observations', [[], [reported()], [reported(quality_status='REVIEW')], [observation(), observation('conflict',value='200')]], ids=['empty','source_reported','review_observation','review_conflict'])
def test_all_decisions_hash_final_payload_and_preserve_policy(observations):
    b=bundle(observations);policy=build_snapshot(b);before=deepcopy(policy)
    result=integrate(cards(),policy,b,{'artifact_id':'P','sha256':'a'*64})
    metric=result[0]['revenue']['dimensions'][0]
    assert policy==before
    for d in metric['decisions']:
        payload={k:v for k,v in d.items() if k!='decision_id'}
        assert d['decision_id']=='DEC_'+digest(payload)
        assert 'decision_id' not in d['result']
        assert d['result']==policy['companies'][0]['metrics'][0][d['view']]
        validate_decision_integrity(json.loads(json.dumps(d)))
    if not observations:
        assert all(d['result']['value'] is None for d in metric['decisions'])
    elif observations[0]['quality_status']=='REVIEW':
        assert metric['outcome']=='REVIEW'
        assert metric['latest_available']['value'] is None
    elif len(observations)==2:
        assert metric['latest_available']['status']=='REVIEW'
    else:
        assert metric['latest_source_reported']['value']=='120'
        assert metric['canonical_fact'] is None
    assert result==integrate(cards(),policy,b,{'artifact_id':'P','sha256':'a'*64})


def test_view_and_policy_mutations_cannot_modify_hashed_payload():
    b=bundle([reported()]);policy=build_snapshot(b)
    m=integrate(cards(),policy,b,{})[0]['revenue']['dimensions'][0]
    d=next(d for d in m['decisions'] if d['view']=='latest_source_reported');before=deepcopy(d)
    m['latest_source_reported']['value']='999'
    m['latest_source_reported']['observation_ids'].append('foreign')
    m['latest_source_reported']['assessment_ids'].clear()
    m['dimension'].append('changed')
    policy['companies'][0]['metrics'][0]['latest_source_reported']['value']='888'
    assert d==before
    validate_decision_integrity(d)


@pytest.mark.parametrize('mutation',['value','nested_ids','id','no_usable'])
def test_tampering_cannot_validate_with_old_id(mutation):
    b=bundle([] if mutation=='no_usable' else [reported()])
    d=integrate(cards(),build_snapshot(b),b,{})[0]['revenue']['dimensions'][0]['decisions'][0]
    validate_decision_integrity(d)
    old=d['decision_id']
    if mutation in {'value','no_usable'}:d['result']['value']='999'
    elif mutation=='nested_ids':d['result']['observation_ids'].append('forged')
    else:d['decision_id']='DEC_'+'0'*64
    with pytest.raises(ValueError,match='decision payload integrity'):
        validate_decision_integrity(d)
    if mutation!='id':assert d['decision_id']==old
