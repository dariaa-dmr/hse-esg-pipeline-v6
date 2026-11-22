import json
from copy import deepcopy
from types import SimpleNamespace
import pytest
from test_description_snapshot import fixture, Backend
from test_evidence_policy import observation, reported, bundle, D, E
from esg_pipeline.description_builder import snapshot_digest
from esg_pipeline.description_authorization import POLICY_VERSION, authorize_description_facts
from esg_pipeline.description_generator import prompts, generate_description, validate_description
from esg_pipeline.description_realization import realizations
from esg_pipeline.rfsd import digest


def configured(finance=None):
    row,builder,_,_=fixture(bundle([]) if finance is None else finance)
    cid=row['company_candidate_id']
    row['identity']=dict(resolution_outcome_shadow='PASS',verification_status='VERIFIED_DADATA_INN',
        preferred_name_verified='1',preferred_name_source='DADATA',dadata_response_id='DADATA1',
        preferred_name_candidate='Мебель',CompanyName_dadata='Мебель')
    tax=dict(source_record_id='SRC1',taxonomy_outcome_shadow='PASS',canonical_sector_shadow='Промышленность',
        canonical_industry_shadow='Производство мебели',canonical_subindustry_shadow='Офисная мебель')
    row['taxonomy_assignments']=[tax]
    row['source_records']=[dict(tax,company_candidate_id=cid)]
    row['geography']={}
    for role in ('REGISTRATION','HEADQUARTERS','OPERATION'):
        g=dict(geo_approved_fact_id='G_'+role,geo_approval_decision_id='GD_'+role,company_candidate_id=cid,
            semantic_role=role,approval_status='APPROVED_SHADOW',approval_scope='LEGAL_ADDRESS',precision='ADDRESS',
            normalized_region='Санкт-Петербург',normalized_address='Адрес '+role,candidate_status='VERIFIED',
            support_evidence_ids_json='["GE1"]',phase09_snapshot_candidate_ids_json='["GC1"]',
            temporal_status='DATE_NOT_AVAILABLE',policy_id='GEO_APPROVAL_POLICY_V2',source_registry_version='GEO_SOURCE_REGISTRY_V2')
        # Synthetic embedded typed evidence exercises V2. Native facts without this
        # linkage are deliberately CAPABILITY_UNRESOLVED, never inferred by provider.
        provider='OFFICIAL_WEBSITE' if role=='HEADQUARTERS' else 'SPARK'
        etype={'REGISTRATION':'SPARK_LEGAL_ADDRESS','OPERATION':'SPARK_STRUCTURAL_OPERATION_LOCATION',
               'HEADQUARTERS':'OFFICIAL_WEBSITE_EXPLICIT_ROLE_ADDRESS'}[role]
        g.update(support_evidence_ids_json=json.dumps(['GE_'+role]),
                 support_source_record_ids_json=json.dumps(['GS_'+role]),support_providers_json=json.dumps([provider]))
        row['source_records'].append(dict(source_record_id='GS_'+role,evidence_id='GE_'+role,
            source=provider,evidence_type=etype,semantic_role=role,status='VERIFIED',company_candidate_id=cid))
        row['geography'][role]=dict(status='APPROVED_SHADOW',facts=[g])
    return row,builder


def build(row,builder):
    row['snapshot_row_id']=snapshot_digest(row)
    return builder.build(row)


def metrics(inp):return [x['fact']['metric'] for x in inp['facts']]


@pytest.mark.parametrize('metric',['company_name','sector','industry','subindustry','registration_region','headquarters','operation_region','operation_location'])
def test_allowed_native_facts(metric):
    row,builder=configured(); inp=build(row,builder)
    if metric=='headquarters':
        assert metric not in metrics(inp)
        assert any('CAPABILITY_INACTIVE' in d['reason_codes'] for d in inp['excluded'] if d['metric']==metric)
        return
    assert metric in metrics(inp)
    assert next(x for x in inp['facts'] if x['fact']['metric']==metric)['authorization']['disposition']=='ALLOW'


@pytest.mark.parametrize('status',['UNRESOLVED','INVALID','OUT_OF_SCOPE','REVIEW','UNKNOWN','CONFLICT','REJECTED','DEFERRED','SOURCE_REPORTED'])
def test_identity_denied_without_fallback(status):
    row,builder=configured();row['identity']['resolution_outcome_shadow']=status
    row['identity'].update(INN_dadata='1234567890',url='https://company.example')
    assert 'company_name' not in metrics(build(row,builder))


def test_registration_is_not_operation():
    row,builder=configured();row['geography'].pop('OPERATION');row['geography'].pop('HEADQUARTERS')
    inp=build(row,builder)
    assert 'registration_region' in metrics(inp)
    assert 'operation_location' not in metrics(inp) and 'operation_region' not in metrics(inp)
    row['geography']['REGISTRATION']['facts'][0]['semantic_role']='OPERATION'
    assert 'registration_region' not in metrics(build(row,builder))


def test_all_operation_locations_and_stable_order():
    row,builder=configured(); g=row['geography']['OPERATION']['facts'][0]
    row['geography']['OPERATION']['facts']=[dict(g,normalized_address=x,geo_approved_fact_id='G'+x,geo_approval_decision_id='D'+x) for x in ['Ярославль','Архангельск','Москва']]
    inp=build(row,builder)
    locations=[x['fact']['value'] for x in inp['facts'] if x['fact']['metric']=='operation_location']
    assert locations==['Архангельск','Москва','Ярославль']
    assert prompts(inp)==prompts(build(row,builder))
    row['geography']['OPERATION']['facts'].reverse()
    assert [x['fact']['value'] for x in build(row,builder)['facts'] if x['fact']['metric']=='operation_location']==locations


def employee():
    return observation('EMP',metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],
        evidence_type='SPARK_EMPLOYEE_OBSERVATION',reference_year=2023,value='45')


@pytest.mark.parametrize('metric',['revenue','employees'])
def test_independent_verified_finance(metric):
    obs=observation() if metric=='revenue' else employee(); dim=D if metric=='revenue' else E
    row,builder=configured(bundle([obs],metrics=[D,E],description_fields=[dim]))
    inp=build(row,builder); assert metric in metrics(inp)
    other='employees' if metric=='revenue' else 'revenue'
    assert other not in metrics(inp) and inp['status']=='READY'
    fact=next(x['fact'] for x in inp['facts'] if x['fact']['metric']==metric)
    assert all(k in fact for k in ['reference_period','measurement_semantics','unit','status'])


@pytest.mark.parametrize('metric',['revenue','employees'])
def test_source_reported_never_in_model_input(metric):
    obs=reported()
    dim=D
    if metric=='employees':
        dim=E;obs.update(metric='employees',measurement_semantics=E[1],entity_scope=E[2],unit=E[3],evidence_type='RFSD_EMPLOYEE_OBSERVATION')
    row,builder=configured(bundle([obs],metrics=[D,E],description_fields=[dim]))
    if metric=='employees':
        # Native registry currently has no RFSD employee capability; exercise the explicit
        # deny independently of that upstream quarantine without changing its policy.
        row['employees']['dimensions'][0]['observations'][0]['trust']='SOURCE_REPORTED'
    inp=build(row,builder)
    assert metric not in metrics(inp)
    assert any(d['reason_code']=='SOURCE_REPORTED_NOT_AUTHORIZED' for d in inp['excluded'])
    assert 'SOURCE_REPORTED' not in prompts(inp)[1]


@pytest.mark.parametrize('status',['REVIEW','UNKNOWN','CONFLICT','REJECTED','DEFERRED','SOURCE_REPORTED'])
def test_taxonomy_geo_denied_statuses(status):
    row,builder=configured();row['taxonomy_assignments'][0]['taxonomy_outcome_shadow']=status
    row['geography']['OPERATION']['facts'][0]['candidate_status']=status
    inp=build(row,builder)
    assert not {'sector','industry','subindustry','operation_region','operation_location'}&set(metrics(inp))


def test_founding_pending_and_other_claims_denied():
    row,builder=configured();row['identity']['founding_year']=1990;row['industry_leader']=True
    inp=build(row,builder)
    assert any(d['metric']=='founding_year' and d['disposition']=='PENDING' for d in inp['excluded'])
    assert '1990' not in prompts(inp)[1] and 'industry_leader' not in prompts(inp)[1]


@pytest.mark.parametrize('claim',['leading manufacturer','market leader','one of the largest','major supplier','national supplier','rapidly growing',
    'ведущий производитель мебели','крупнейший работодатель','Основана в 1990 году','Работает в Москве',
    'Выручка составляет 900 рублей','Штат составляет 900 человек','Поставляет мебель в Китай'])
def test_unsupported_claim_rejected(claim):
    row,builder=configured();inp=build(row,builder)
    f=next(x['fact'] for x in inp['facts'] if x['fact']['metric']=='industry')
    reply=json.dumps({'sentences':[dict(text=claim+'.',fact_ids=[f['fact_id']])]})
    v=validate_description(reply,inp)
    assert v['status']=='REJECTED' and 'UNSUPPORTED_CLAIM_OR_REALIZATION' in v['issues']


class AuthorizedBackend:
    cfg=Backend.cfg
    def __init__(self):self.calls=[]
    def complete(self,system,user):
        self.calls.append((system,user));facts=json.loads(user)['facts']
        return json.dumps({'sentences':[dict(text=f['realization_options'][0],fact_ids=[f['fact_id']]) for f in facts]},ensure_ascii=False)


def test_deterministic_input_provenance_and_single_yandex_path():
    row,builder=configured(bundle([observation(reference_year=2024),employee()],metrics=[D,E],description_fields=[D,E]))
    before=deepcopy(row);inp=build(row,builder);before['snapshot_row_id']=row['snapshot_row_id']
    assert row==before
    assert json.dumps(inp,ensure_ascii=False).encode()==json.dumps(build(row,builder),ensure_ascii=False).encode()
    assert metrics(inp)==['company_name','sector','industry','subindustry','registration_region','operation_region','operation_location','revenue','employees']
    assert [x['fact']['reference_period'] for x in inp['facts'][-2:]]==[2024,2023]
    for entry in inp['facts']:
        p=entry['provenance'];a=entry['authorization']
        assert p['snapshot_row_id']==row['snapshot_row_id']
        assert p['observation_refs'] and p['assessment_refs'] and p['decision_refs']
        assert a['fact_id']==entry['fact']['fact_id'] and a['policy_version']==POLICY_VERSION
        current=row
        for key in p['fact_ref']['pointer'].split('/')[1:]:current=current[int(key)] if isinstance(current,list) else current[key]
        assert current is not None
    backend=AuthorizedBackend();artifact=generate_description(inp,backend)
    assert artifact['status']=='NEEDS_REVIEW' and len(backend.calls)==1
    assert artifact['model']['backend']=='YANDEX'
    assert artifact['description_authorization_digest']==inp['authorization']['authorization_digest']
    assert artifact['input_bundle_id']==inp['input_bundle_id'] and artifact['prompt_version']
    reply=json.loads(backend.complete(*prompts(inp)));reply['sentences'].pop()
    assert validate_description(json.dumps(reply),inp)['status']=='REJECTED'


def test_authorization_no_io_or_legacy_enrichment(monkeypatch):
    import builtins,socket
    row,builder=configured();row['snapshot_row_id']=snapshot_digest(row)
    def denied(*args,**kwargs):raise AssertionError('hidden enrichment')
    monkeypatch.setattr(builtins,'open',denied);monkeypatch.setattr(socket,'socket',denied)
    assert builder.build(row)['facts']

@pytest.mark.parametrize('case',['REVIEW','UNKNOWN','CONFLICT'])
def test_financial_denial_diagnostics(case):
    observations={'REVIEW':[observation(quality_status='REVIEW')], 'UNKNOWN':[],
        'CONFLICT':[observation(),observation('OTHER',value='999')]}[case]
    row,builder=configured(bundle(observations));inp=build(row,builder)
    assert 'revenue' not in metrics(inp)
    # Expose the existing discrepancy as a description reason; upstream REVIEW is unchanged.
    expected=case
    assert any(d['metric']=='revenue' and d['reason_code']==expected for d in inp['excluded'])


def test_authorization_cannot_be_removed_from_existing_bundle():
    row,builder=configured();inp=build(row,builder)
    inp['authorization']['policy_version']='OTHER'
    inp['input_bundle_id']='DI_'+digest({k:v for k,v in inp.items() if k!='input_bundle_id'})
    backend=AuthorizedBackend()
    with pytest.raises(ValueError,match='authorization'):generate_description(inp,backend)
    assert not backend.calls


def test_region_precision_does_not_authorize_address():
    row,builder=configured();g=row['geography']['OPERATION']['facts'][0]
    g['approval_scope']='REGION';g['precision']='REGION'
    inp=build(row,builder)
    assert 'operation_region' in metrics(inp) and 'operation_location' not in metrics(inp)
    assert g['normalized_address'] not in prompts(inp)[1]
