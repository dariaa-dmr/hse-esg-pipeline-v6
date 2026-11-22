from copy import deepcopy
import pytest
from esg_pipeline.provenance_audit import audit_row,resolve_pointer
from esg_pipeline.description_authorization import snapshot_digest

def row():
    r={'company_candidate_id':'CMP_FIXTURE','identity':{},'source_records':[],'input_artifacts':[]}
    r['snapshot_row_id']=snapshot_digest(r);return r

def test_all_five_pointer_classes_and_tampering():
    r=row();r['input_artifacts']=[{'artifact_id':'A','artifact_type':'FIXTURE','sha256':'abc'}];r['snapshot_row_id']=snapshot_digest(r)
    assert audit_row(r,{'A':{'sha256':'abc'}})[0]['status']=='RESOLVABLE'
    assert audit_row(r,{},True)[0]['status']=='HISTORICAL_ARTIFACT_NOT_PRESENT'
    assert audit_row(r,{})[0]['status']=='BROKEN_POINTER'
    assert audit_row(r,{'A':{'sha256':'other'}})[0]['status']=='BROKEN_POINTER'
    assert audit_row(row(),{})[0]['status']=='NOT_APPLICABLE'
    r=row();r['revenue']={'dimensions':[{'observations':[{'observation_id':'O','evidence_ids':['RAW_MISSING']}],'assessments':[],'decisions':[]}]};r['snapshot_row_id']=snapshot_digest(r)
    assert any(e['status']=='EXTERNAL_ARTIFACT_REQUIRED' for e in audit_row(r,{}))
    r['identity']['name']='changed'
    assert audit_row(r,{})[0]['status']=='BROKEN_POINTER'

def test_json_pointer_exact_resolution():
    assert resolve_pointer({'a/b':[{'~':'value'}]},'/a~1b/0/~0')=='value'
    with pytest.raises((KeyError,IndexError)):resolve_pointer({'a':[]},'/a/0')

@pytest.mark.parametrize('status',['REVIEW','UNKNOWN','VERIFIED_PROVIDER_CONFLICT','VERIFIED_NEW_UNREGISTERED'])
def test_bridge_does_not_promote_arbitrary_status(status):
    from esg_pipeline.snapshot_geo_bridge import bridge
    r={'geography':{'OPERATION':{'facts':[{'source_registry_version':'GEO_SOURCE_REGISTRY_V2','approval_status':'APPROVED_SHADOW','candidate_status':status}]}},'source_records':[]}
    with pytest.raises(ValueError,match='nonqualifying native approval'):bridge([r],[],[],[],[],{})
