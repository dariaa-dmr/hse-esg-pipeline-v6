"""No real company data. No network, registry, provider or publication writes."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from esg_pipeline.spark_fin_staff_bridge import merge_raw_spark_bundle
from esg_pipeline.spark_fin_staff_semantics import validate_raw_observation
from esg_pipeline.evidence_policy import build_snapshot, CAPABILITIES

POLICY_PATH = Path(__file__).resolve().parents[1] / 'policies' / 'spark_finance_staff_semantic_hold_v1.json'


def obs(typ, field, value, *, year=2025, unit_xml='NOT_EXPLICIT'):
    return dict(evidence_type=typ, source_record=dict(source_field=field,
                raw_value=value, unit_in_xml=unit_xml), reference_year=year,
                value=value)


def test_pinned_semantic_contract_is_not_an_executable_approval():
    p = json.loads(POLICY_PATH.read_text(encoding='utf-8'))
    assert p['contract'] == 'SPARK_FINANCE_STAFF_SEMANTIC_HOLD_V1'
    assert p['approved_for_promotion'] is False
    assert p['finance_2110']['scale_to_rub'] is None
    assert p['fts_income']['not_equivalent_to'] == 'revenue'
    assert p['fts_staff']['explicit_zero'].startswith('PRESERVE_AS_ZERO')
    assert not any(cap[1].startswith('SPARK_RAW_') for cap in CAPABILITIES)


def test_raw_revenue_never_scales_even_when_thousands_plausible():
    o = obs('SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED', 'FINANCE_2110_2025', '1842390000')
    before = deepcopy(o)
    validate_raw_observation(o)
    assert o == before and o['value'] == '1842390000'
    o['value'] = '1842390000000'
    with pytest.raises(ValueError, match='RAW_VALUE_CHANGED_OR_MISSING'):
        validate_raw_observation(o)


def test_income_is_independent_not_imputed_from_revenue():
    revenue = obs('SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED', 'FINANCE_2110_2025', '1842390000')
    income_prior_year = obs('SPARK_RAW_FTS_INCOME_UNVALIDATED', 'FTS_INCOME_2024', '1851288000', year=2024)
    validate_raw_observation(revenue)
    validate_raw_observation(income_prior_year)
    assert income_prior_year['reference_year'] == 2024
    assert revenue['value'] != income_prior_year['value']
    assert {item['evidence_type'] for item in (revenue,income_prior_year)} == {
        'SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED', 'SPARK_RAW_FTS_INCOME_UNVALIDATED'}


def test_income_missing_2025_cannot_be_relabelled_from_2024():
    o = obs('SPARK_RAW_FTS_INCOME_UNVALIDATED', 'FTS_INCOME_2024', '1851288000', year=2025)
    with pytest.raises(ValueError, match='SOURCE_FIELD_OR_YEAR_MISMATCH'):
        validate_raw_observation(o)


def test_staff_explicit_zero_is_not_null_or_a_missing_record():
    zero = obs('SPARK_RAW_FTS_STAFF_UNVALIDATED','FTS_STAFF_2025','0',unit_xml='PERSONS_INFERRED')
    validate_raw_observation(zero)
    assert zero['value'] == '0'
    for missing in (None, '', ' '):
        o=deepcopy(zero);o['value']=missing;o['source_record']['raw_value']=missing
        with pytest.raises(ValueError,match='RAW_VALUE_CHANGED_OR_MISSING'):
            validate_raw_observation(o)


def test_staff_zero_requires_no_claim_about_people_working():
    staff = obs('SPARK_RAW_FTS_STAFF_UNVALIDATED','FTS_STAFF_2025','0',unit_xml='PERSONS_INFERRED')
    validate_raw_observation(staff)
    contract=json.loads(POLICY_PATH.read_text(encoding='utf-8'))
    assert contract['fts_staff']['staff_definition'].startswith('UNATTESTED_')
    assert contract['fts_staff']['admission']=='HOLD'


@pytest.mark.parametrize('mutation,error', [
    (lambda o:o['source_record'].update(unit_in_xml='RUB'), 'UNIT_ATTESTATION_NOT_SUPPORTED'),
    (lambda o:o['source_record'].update(source_field='FTS_INCOME_2025'),'SOURCE_FIELD_OR_YEAR_MISMATCH'),
    (lambda o:o.update(value=True),'RAW_VALUE_CHANGED_OR_MISSING'),
    (lambda o:o.update(value='NaN') or o['source_record'].update(raw_value='NaN'),'INVALID_SOURCE_VALUE'),
    (lambda o:o.update(value='-1') or o['source_record'].update(raw_value='-1'),'INVALID_SOURCE_VALUE'),
    (lambda o:o.update(reference_year='2025'),'INVALID_REFERENCE_YEAR'),
])
def test_fails_closed(mutation,error):
    o=obs('SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED','FINANCE_2110_2025','42')
    mutation(o)
    with pytest.raises(ValueError,match=error):validate_raw_observation(o)


def test_no_fractional_headcount():
    o=obs('SPARK_RAW_FTS_STAFF_UNVALIDATED','FTS_STAFF_2025','1.5',unit_xml='PERSONS_INFERRED')
    with pytest.raises(ValueError,match='NON_INTEGER_STAFF'):validate_raw_observation(o)


def test_raw_bridge_and_policy_keep_all_spark_quarantined():
    # Exercise the wired bridge, not only the isolated checker.
    from test_bridges_guarded_offline import financial_inputs
    base, raw = financial_inputs()
    original = deepcopy(raw)
    merged = merge_raw_spark_bundle(base, raw)
    assert raw == original
    assert [o['value'] for o in merged['observations']] == ['100','200','0']
    report=build_snapshot(merged)
    assert [o['trust'] for o in report['observations']] == ['QUARANTINED']*3
    assert all(not o['admissible_for_canonical_use'] and not o['admissible_for_source_view'] for o in report['observations'])
    assert report['budibase_writes']==0 and report['release_status']=='NOT_AUTHORIZED'


def test_raw_bridge_rejects_fake_approved_monetary_unit():
    from test_bridges_guarded_offline import financial_inputs
    base, raw = financial_inputs()
    raw['observations'][0]['source_record']['unit_in_xml'] = 'RUB'
    with pytest.raises(ValueError,match='UNIT_ATTESTATION_NOT_SUPPORTED'):
        merge_raw_spark_bundle(base,raw)
