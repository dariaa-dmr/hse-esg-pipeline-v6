"""Fail-closed SPARK raw Finance/Staff semantics guard, v1.

This does NOT attest a monetary unit, infer headcount definition, or grant
any Evidence Policy capability. It checks integrity of the source-level
representation before merging opt-in, quarantined observations.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

# Source locators and period suffix are declarations of where a value came from,
# not a contract that the provider has certified its unit or meaning.
SOURCE_FIELDS = {
    'SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED': ('FINANCE_2110_', 'NOT_EXPLICIT'),
    'SPARK_RAW_FTS_INCOME_UNVALIDATED': ('FTS_INCOME_', 'NOT_EXPLICIT'),
    'SPARK_RAW_FTS_STAFF_UNVALIDATED': ('FTS_STAFF_', 'PERSONS_INFERRED'),
}
CONTRACT = 'SPARK_RAW_FINANCE_STAFF_SEMANTICS_GUARD_V1'


def validate_raw_observation(obs: dict) -> None:
    """Check raw field/year/value consistency without mutating observation.

    '0' is a real observed value. Missing source values MUST be represented by
    absence of an observation, not zero, a past-year value or a derived sum.
    This guard cannot establish XML provenance without a separate XML replay.
    """
    typ = obs.get('evidence_type')
    if typ not in SOURCE_FIELDS:
        raise ValueError('SPARK_SEMANTICS_UNSUPPORTED_FIELD')
    source = obs.get('source_record')
    if not isinstance(source, dict):
        raise ValueError('SPARK_SEMANTICS_PROVENANCE_MISSING')
    year = obs.get('reference_year')
    if type(year) is not int or not 1900 <= year <= 2100:
        raise ValueError('SPARK_SEMANTICS_INVALID_REFERENCE_YEAR')
    prefix, xml_unit_disposition = SOURCE_FIELDS[typ]
    if source.get('source_field') != prefix + str(year):
        raise ValueError('SPARK_SEMANTICS_SOURCE_FIELD_OR_YEAR_MISMATCH')
    if source.get('unit_in_xml') != xml_unit_disposition:
        raise ValueError('SPARK_SEMANTICS_UNIT_ATTESTATION_NOT_SUPPORTED')
    # Never multiply by 1000 or normalize with a guessed unit: raw value and
    # observation value must be exactly the same original numeric spelling.
    value = obs.get('value')
    raw = source.get('raw_value')
    if (value is None or raw is None or isinstance(value, bool)
            or isinstance(raw, bool) or str(value).strip() == ''
            or str(value) != str(raw)):
        raise ValueError('SPARK_SEMANTICS_RAW_VALUE_CHANGED_OR_MISSING')
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('SPARK_SEMANTICS_NON_NUMERIC_SOURCE_VALUE') from None
    if not number.is_finite() or number < 0:
        raise ValueError('SPARK_SEMANTICS_INVALID_SOURCE_VALUE')
    if typ == 'SPARK_RAW_FTS_STAFF_UNVALIDATED' and number != number.to_integral_value():
        raise ValueError('SPARK_SEMANTICS_NON_INTEGER_STAFF')
    # No ban on a literal staff zero; no claim that a zero means nobody works.
    # Leave all semantic attestation and identity review to the existing gates.
