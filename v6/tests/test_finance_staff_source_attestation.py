"""Isolated unit tests for read-only XML reconciliation; no real company data."""
import importlib.util
import json
import zipfile
from hashlib import sha256
from pathlib import Path
from copy import deepcopy

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools' / 'finance_staff_source_attestation.py'
SPEC = importlib.util.spec_from_file_location('finance_staff_source_attestation', TOOL)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)

TEST_INN = '1234567890'
XML = f'''<Response><Data><Report><INN>{TEST_INN}</INN><Finance><FinPeriod PeriodName="2025" DateBegin="2025-01-01" DateEnd="2025-12-31"><StringList><String Form="Отчет о финансовых результатах" Name="Выручка" Code="2110" Value="123000" /></StringList></FinPeriod></Finance><FinanceAndTaxesFTS><Period EndDate="2025-12-31"><Income>130000</Income></Period></FinanceAndTaxesFTS><StaffNumberFTS><Number ActualDate="2025-12-31">0</Number></StaffNumberFTS></Report></Data></Response>'''.encode()


def make_fixture(tmp_path):
    zip_path=tmp_path/'sample.zip'
    with zipfile.ZipFile(zip_path,'w') as z:z.writestr(f'ExtendedReport/{TEST_INN}.xml',XML)
    sha=sha256(XML).hexdigest(); observations=[]
    settings=[('SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED','revenue','ACCOUNTING_REVENUE_LINE_2110','SOURCE_UNIT_UNCONFIRMED','FINANCE_2110_2025','123000','NOT_EXPLICIT'),
              ('SPARK_RAW_FTS_INCOME_UNVALIDATED','fts_income','FTS_TAX_INCOME_DISTINCT_FROM_REVENUE','SOURCE_UNIT_UNCONFIRMED','FTS_INCOME_2025','130000','NOT_EXPLICIT'),
              ('SPARK_RAW_FTS_STAFF_UNVALIDATED','employees','FTS_STAFF_NUMBER_UNCLASSIFIED','PERSONS_INFERRED','FTS_STAFF_2025','0','PERSONS_INFERRED')]
    for i,(typ,metric,semantics,unit,field,value,unit_in_xml) in enumerate(settings):
        oid=f'E{i}'
        observations.append(dict(observation_id=oid,company_id='C1',source='SPARK',evidence_type=typ,metric=metric,
            measurement_semantics=semantics,entity_scope='LEGAL_ENTITY',unit=unit,reference_year=2025,value=value,
            quality_status='REVIEW',origin='SOURCE',validation=dict(measurement_semantics_established=False),
            source_record=dict(inn=TEST_INN,member=f'ExtendedReport/{TEST_INN}.xml',xml_sha256=sha,
            source_field=field,source_observation_id=oid,raw_value=value,company_candidate_id='C1',
            identity_outcome='PASS',comparison_status=None,unit_in_xml=unit_in_xml,canonical_fact=False,
            budibase_publishable=False,source_locator=MOD.SOURCE_FIELDS[typ][1] + ('/@Value' if typ=='SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED' else '/text()'))))
    raw=dict(cohort=['C1'],observations=observations)
    policy=dict(observations=[dict(observation_id=o['observation_id'],value=o['value'],company_id='C1',
        trust='QUARANTINED',admissible_for_canonical_use=False,admissible_for_source_view=False,
        admissible_for_reference_year=False) for o in observations],budibase_writes=0,release_status='NOT_AUTHORIZED',run_id='TEST')
    rawp=tmp_path/'raw.json';polp=tmp_path/'policy.json'
    rawp.write_text(json.dumps(raw),encoding='utf-8');polp.write_text(json.dumps(policy),encoding='utf-8')
    return rawp,zip_path,polp


def test_full_source_matches_but_semantic_attestation_remains_hold(tmp_path):
    paths=make_fixture(tmp_path)
    result=MOD.validate(*paths,enforce_pinned_counts=False)
    assert result['report']['observations']==3
    assert result['report']['xml_members_reconciled']==1
    assert result['report']['policy_canonical_admitted']==0
    assert result['report']['semantic_attestation_complete'] is False
    assert result['report']['staff_zero_observations']==1
    assert result['report']['decision']=='HOLD_NO_CAPABILITY_PROMOTION_NO_PUBLISH'
    assert all(x['canonical_admitted']==0 for x in result['entries'])
    MOD.write_outputs(result,tmp_path/'output')
    assert 'HOLD' in (tmp_path/'output'/'attestation_decision_matrix.csv').read_text('utf-8-sig')


@pytest.mark.parametrize('target,mutation,error',[
    ('raw',lambda j: j['observations'][0]['source_record'].update(xml_sha256='f'*64),'XML_SHA256_MISMATCH'),
    ('raw',lambda j: j['observations'][1].update(value='130001'),'XML_RAW_VALUE_OR_PROVENANCE_MISMATCH'),
    ('raw',lambda j: j['observations'][0]['source_record'].update(inn='9999999999'),'XML_MEMBER_OR_INN_INVALID'),
    ('raw',lambda j: j['observations'][1].update(reference_year=2024),'MEASUREMENT_FIELD_OR_PERIOD_MISMATCH'),
    ('raw',lambda j: j['observations'][0]['source_record'].update(canonical_fact=True),'SEMANTIC_HOLD_DISPOSITION_VIOLATED'),
    ('raw',lambda j: j['observations'][0]['source_record'].update(source_locator='BAD'),'SOURCE_LOCATOR_MISMATCH'),
    ('raw',lambda j: j['observations'].append(deepcopy(j['observations'][0])),'RAW_DUPLICATE_OBSERVATION_ID'),
    ('policy',lambda j: j['observations'][0].update(trust='VERIFIED'),'POLICY_QUARANTINE_OR_VALUE_MISMATCH'),
    ('policy',lambda j: j.update(release_status='AUTHORIZED'),'POLICY_PUBLICATION_OR_RELEASE_MUST_BE_BLOCKED'),
    ('policy',lambda j: j['observations'][2].update(admissible_for_source_view=True),'POLICY_QUARANTINE_OR_VALUE_MISMATCH'),
])
def test_fail_closed_against_tampering(tmp_path,target,mutation,error):
    rawp,zipp,polp=make_fixture(tmp_path)
    path=rawp if target=='raw' else polp
    data=json.loads(path.read_text('utf-8')); mutation(data);path.write_text(json.dumps(data),encoding='utf-8')
    with pytest.raises(ValueError,match=error):MOD.validate(rawp,zipp,polp,enforce_pinned_counts=False)


def test_xml_source_does_not_equal_attested_unit(tmp_path):
    rawp,zipp,polp=make_fixture(tmp_path)
    r=MOD.validate(rawp,zipp,polp,enforce_pinned_counts=False)
    assert all(x['unit_explicit_in_xml']=='NO' and x['admission_status']=='HOLD' for x in r['decisions'])
