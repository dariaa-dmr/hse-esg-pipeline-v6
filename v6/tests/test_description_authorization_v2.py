"""V2 regression: only synthetic fixtures/mocked clients; never live generation."""
import json
from copy import deepcopy
from pathlib import Path
import pytest
from test_description_authorization import configured, build, metrics, employee
from test_description_snapshot import fixture, Backend
from test_evidence_policy import observation, reported, bundle, D, E
from esg_pipeline.description_authorization import POLICY_VERSION, POLICY_DIGEST
from esg_pipeline.description_capabilities import geo_capability, financial_capability
from esg_pipeline.description_generator import generate_description, prompts, validate_description
from esg_pipeline.description_builder import DescriptionInputBuilder


def geo(row,role='OPERATION'):
    return row['geography'][role]['facts'][0]


def support(row,role='OPERATION'):
    return next(s for s in row['source_records'] if s.get('semantic_role')==role)


def reasons(inp,metric):
    return {c for d in inp['excluded'] if d['metric']==metric for c in d['reason_codes']}


@pytest.mark.parametrize('version,provider,etype,role,expected',[
    ('GEO_SOURCE_REGISTRY_V2','SPARK','SPARK_STRUCTURAL_OPERATION_LOCATION','OPERATION',None),
    ('GEO_SOURCE_REGISTRY_V2','SPARK','SPARK_LEGAL_ADDRESS','REGISTRATION',None),
    ('GEO_SOURCE_REGISTRY_V2','DADATA','DADATA_LEGAL_ADDRESS','REGISTRATION',None),
    ('GEO_SOURCE_REGISTRY_V1','SPARK','LEGAL_ADDRESS','REGISTRATION',None),
    ('GEO_SOURCE_REGISTRY_V1','SPARK','SPARK_STRUCTURAL_OPERATION_LOCATION','OPERATION','CAPABILITY_NOT_REGISTERED'),
    ('GEO_SOURCE_REGISTRY_V2','SPARK','SPARK_LEGAL_ADDRESS','OPERATION','CAPABILITY_NOT_REGISTERED'),
    ('GEO_SOURCE_REGISTRY_V2','SPARK','SPARK_LEGAL_ADDRESS','HEADQUARTERS','CAPABILITY_NOT_REGISTERED'),
    ('GEO_SOURCE_REGISTRY_V2','OFFICIAL_WEBSITE','OFFICIAL_WEBSITE_EXPLICIT_ROLE_ADDRESS','HEADQUARTERS','CAPABILITY_INACTIVE'),
    ('GEO_SOURCE_REGISTRY_V2','EGRUL_FNS','EGRUL_EXPLICIT_HQ','HEADQUARTERS','CAPABILITY_INACTIVE'),
    ('GEO_SOURCE_REGISTRY_V2','SPARK',None,'OPERATION','CAPABILITY_UNRESOLVED'),
    ('GEO_SOURCE_REGISTRY_UNKNOWN','SPARK','SPARK_LEGAL_ADDRESS','REGISTRATION','CAPABILITY_UNRESOLVED'),
    ('GEO_SOURCE_REGISTRY_V2','NEW_PROVIDER','SPARK_LEGAL_ADDRESS','REGISTRATION','CAPABILITY_NOT_REGISTERED'),
])
def test_upstream_typed_registry_exact(version,provider,etype,role,expected):
    code,ref=geo_capability(version,provider,etype,role)
    assert code==expected and ref['registry_version']==version
    if expected!='CAPABILITY_UNRESOLVED':assert len(ref['registry_sha256'])==64


@pytest.mark.parametrize('change,expected',[
    ('type_missing','CAPABILITY_UNRESOLVED'),('source_link_missing','CAPABILITY_UNRESOLVED'),
    ('duplicate_evidence','CAPABILITY_UNRESOLVED'),('foreign_company','CONFLICT'),
    ('wrong_role','CONFLICT'),('legal_operation','CAPABILITY_NOT_REGISTERED'),
    ('unavailable_registry','CAPABILITY_UNRESOLVED'),('v1_cannot_use_v2','CAPABILITY_NOT_REGISTERED'),
    ('inactive','CAPABILITY_INACTIVE'),('native_approved_only','CAPABILITY_UNRESOLVED')])
def test_geo_capability_enforced_inside_existing_builder(change,expected):
    row,builder=configured();g=geo(row);e=support(row)
    if change=='type_missing':e.pop('evidence_type')
    if change=='source_link_missing':g['support_source_record_ids_json']='[]'
    if change=='duplicate_evidence':row['source_records'].append(deepcopy(e))
    if change=='foreign_company':e['company_candidate_id']='OTHER'
    if change=='wrong_role':e['semantic_role']='REGISTRATION'
    if change=='legal_operation':e['evidence_type']='SPARK_LEGAL_ADDRESS'
    if change=='unavailable_registry':g['source_registry_version']='GEO_SOURCE_REGISTRY_V99'
    if change=='v1_cannot_use_v2':g['source_registry_version']='GEO_SOURCE_REGISTRY_V1'
    if change=='inactive':
        e.update(source='OFFICIAL_WEBSITE',evidence_type='OFFICIAL_WEBSITE_EXPLICIT_ROLE_ADDRESS')
        g['support_providers_json']='["OFFICIAL_WEBSITE"]'
    if change=='native_approved_only':
        row['source_records'].remove(e)
        # Neither the provider nor approval_basis can fill in the missing type.
        g['approval_basis']='SPARK structural OPERATION explicitly approved'
    inp=build(row,builder)
    assert 'operation_location' not in metrics(inp)
    assert expected in reasons(inp,'operation_location')
    assert 'company_name' in metrics(inp) and 'industry' in metrics(inp)


@pytest.mark.parametrize('status',['SOURCE_REPORTED','REVIEW','UNKNOWN','CONFLICT'])
def test_denied_embedded_geo_evidence_never_leaks(status):
    row,builder=configured();support(row)['status']=status
    inp=build(row,builder)
    assert 'operation_location' not in metrics(inp) and 'operation_region' not in metrics(inp)
    expected='SOURCE_REPORTED_NOT_AUTHORIZED' if status=='SOURCE_REPORTED' else status
    assert expected in reasons(inp,'operation_location')


def test_p1_p2_pointer_mode_only_and_bound_to_snapshot():
    row,builder=configured();inp=build(row,builder)
    for entry in inp['facts']:
        if entry['fact']['metric'] not in {'company_name','sector','industry','subindustry'}:continue
        p=entry['provenance']
        assert p['provenance_mode'] in {'SNAPSHOT_EMBEDDED_RESOLUTION','SNAPSHOT_EMBEDDED_TAXONOMY'}
        assert p['upstream_assessment_id'] is None and p['upstream_decision_id'] is None and p['upstream_policy_version'] is None
        assert p['limitations']
        for ref in p['assessment_refs']+p['decision_refs']:
            assert ref['kind']=='SNAPSHOT_POINTER'
            obj=row
            for key in ref['pointer'].split('/')[1:]:obj=obj[int(key)] if isinstance(obj,list) else obj[key]
            assert obj is not None
        assert p['snapshot_row_id']==inp['snapshot_row_id']
    row['source_records'][0]['company_candidate_id']='OTHER'
    assert 'industry' not in metrics(build(row,builder))


@pytest.mark.parametrize('blocked',['identity','taxonomy','geography','revenue','employees'])
def test_categories_authorized_independently(blocked):
    row,builder=configured(bundle([observation(),employee()],metrics=[D,E],description_fields=[D,E]))
    if blocked=='identity':row['identity']['resolution_outcome_shadow']='REVIEW'
    if blocked=='taxonomy':row['taxonomy_assignments'][0]['taxonomy_outcome_shadow']='REVIEW'
    if blocked=='geography':
        for g in row['geography'].values():g['status']='UNKNOWN'
    if blocked in {'revenue','employees'}:
        remaining=[employee()] if blocked=='revenue' else [observation()]
        row,builder=configured(bundle(remaining,metrics=[D,E],description_fields=[D,E]))
    mm=set(metrics(build(row,builder)))
    expected={'identity':{'company_name'},'taxonomy':{'sector','industry','subindustry'},
              'geography':{'registration_region','operation_region','operation_location'},
              'revenue':{'revenue'},'employees':{'employees'}}
    assert not expected[blocked]&mm
    for key,values in expected.items():
        if key!=blocked:assert values<=mm


def test_multiple_denial_reasons_retained_without_values_in_input():
    row,builder=configured(bundle([dict(reported(quality_status='REVIEW'),value=None)]))
    inp=build(row,builder)
    d=next(d for d in inp['excluded'] if '/observations/' in d['snapshot_pointer'])
    assert {'SOURCE_REPORTED_NOT_AUTHORIZED','REVIEW','NOT_PRESENT','VALUE_ABSENT'}<=set(d['reason_codes'])
    assert d['primary_reason_code']=='SOURCE_REPORTED_NOT_AUTHORIZED'
    assert d['observed_statuses']['quality_status']=='REVIEW'
    assert 'revenue' not in metrics(inp) and 'SOURCE_REPORTED' not in prompts(inp)[1]


def test_conflict_retains_native_review_status():
    row,builder=configured(bundle([observation(),observation('S2',value='999')]))
    inp=build(row,builder)
    assert {'CONFLICT','REVIEW'}<=reasons(inp,'revenue')
    d=next(d for d in inp['excluded'] if d['metric']=='revenue' and d['reason_code']=='CONFLICT')
    assert d['observed_statuses']['latest_available']=='REVIEW'


def test_authorized_financial_alternative_is_not_blocked_by_reported():
    row,builder=configured(bundle([observation(),reported(quality_status='REVIEW')]))
    inp=build(row,builder)
    assert 'revenue' in metrics(inp)
    assert 'SOURCE_REPORTED_NOT_AUTHORIZED' in reasons(inp,'revenue')
    f=next(e for e in inp['facts'] if e['fact']['metric']=='revenue')
    assert f['provenance']['capability_refs'][0]['evidence_type']=='SPARK_VERIFIED_REVENUE_SNAPSHOT'
    assert f['provenance']['observation_ids']==['S1']


def test_financial_capability_includes_semantics_scope_unit():
    o=observation()
    assert financial_capability(o)[0] is None
    for key in ['measurement_semantics','entity_scope','unit','evidence_type','source']:
        assert financial_capability(dict(o,**{key:'UNREGISTERED'}))[0]=='CAPABILITY_NOT_REGISTERED'
    assert financial_capability(reported())[0]=='SOURCE_REPORTED_NOT_AUTHORIZED'


def test_empty_authorization_never_calls_backend():
    row,builder,_,_=fixture(bundle([]));inp=builder.build(row)
    class Never:
        @property
        def cfg(self):raise AssertionError('must not touch backend')
        def complete(self,*_):raise AssertionError('must not call backend')
    assert generate_description(inp,Never())['status']=='BLOCKED_NO_AUTHORIZED_FACTS'


def test_repeated_input_and_registry_references_are_stable():
    row,builder=configured();one=build(row,builder);two=build(deepcopy(row),builder)
    encode=lambda v:json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    assert encode(one)==encode(two)
    assert one['authorization']['policy_version']==POLICY_VERSION=='DESCRIPTION_AUTHORIZATION_POLICY_V2'
    assert one['authorization']['policy_digest']==POLICY_DIGEST
    g=next(x for x in one['facts'] if x['fact']['metric']=='operation_location')
    assert g['authorization']['capability_refs'][0]['registry_version']=='GEO_SOURCE_REGISTRY_V2'


def test_current_445_read_only_builder_replay_no_generation():
    root=Path(__file__).resolve().parents[2]
    inputs=root/'validation/immutable_inputs'
    paths=[inputs/n for n in ['v2_snapshot.jsonl','policy_policy_snapshot.json','policy_input_bundle.json']]
    before={p:p.read_bytes() for p in paths}
    rows=[json.loads(line) for line in before[paths[0]].decode().splitlines()]
    ref=json.loads((root/'validation/first/input_bundles.jsonl').read_text().splitlines()[0])
    builder=DescriptionInputBuilder(json.loads(before[paths[1]]),json.loads(before[paths[2]]),ref['snapshot_artifact'],ref['policy_artifact'])
    outputs=[builder.build(row) for row in rows]
    assert len(outputs)==445 and all(not b['facts'] and b['status']=='BLOCKED_NO_AUTHORIZED_FACTS' for b in outputs)
    assert all(b['model_input']=={'facts':[]} for b in outputs)
    assert sum('SOURCE_REPORTED_NOT_AUTHORIZED' in reasons(b,'revenue') for b in outputs)==380
    assert all(p.read_bytes()==data for p,data in before.items())


def test_registry_mutation_cannot_activate_provider(monkeypatch):
    from esg_pipeline.description_capabilities import _read_pinned_registries
    read=Path.read_bytes
    def tampered(path):
        raw=read(path)
        if path.name=='geo_source_registry_v2.json':
            obj=json.loads(raw);next(s for s in obj['sources'] if s['source_id']=='OFFICIAL_WEBSITE')['active']=True
            return json.dumps(obj).encode()
        return raw
    monkeypatch.setattr(Path,'read_bytes',tampered)
    with pytest.raises(ValueError,match='pin mismatch'):_read_pinned_registries()


def test_all_operation_locations_required_by_existing_validator():
    row,builder=configured();g=geo(row)
    row['geography']['OPERATION']['facts']=[dict(g,normalized_address=x,geo_approved_fact_id='F_'+x) for x in ['Б','А','В']]
    inp=build(row,builder)
    locs=[f['fact'] for f in inp['facts'] if f['fact']['metric']=='operation_location']
    assert [f['value'] for f in locs]==['А','Б','В']
    # Static candidate response, no generator/provider invocation.
    from esg_pipeline.description_realization import realizations
    reply={'sentences':[dict(text=realizations(f['fact'])[0],fact_ids=[f['fact']['fact_id']]) for f in inp['facts']]}
    assert validate_description(json.dumps(reply),inp)['status']=='NEEDS_REVIEW'
    reply['sentences']=[s for s in reply['sentences'] if s['fact_ids']!=[locs[1]['fact_id']]]
    assert validate_description(json.dumps(reply),inp)['status']=='REJECTED'
