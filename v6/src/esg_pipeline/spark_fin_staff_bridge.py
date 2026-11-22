"""Opt-in Stage39 SPARK raw Finance/Staff intake into V6 Evidence Policy.

Inputs remain QUARANTINED. This module does not attest units, claim VERIFIED
or SOURCE_REPORTED, call providers, write registries or publish data.
"""
from __future__ import annotations
from copy import deepcopy
import re
from .spark_fin_staff_semantics import validate_raw_observation

RAW_TYPES = {
    'SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED': ('revenue','ACCOUNTING_REVENUE_LINE_2110','LEGAL_ENTITY','SOURCE_UNIT_UNCONFIRMED'),
    'SPARK_RAW_FTS_INCOME_UNVALIDATED': ('fts_income','FTS_TAX_INCOME_DISTINCT_FROM_REVENUE','LEGAL_ENTITY','SOURCE_UNIT_UNCONFIRMED'),
    'SPARK_RAW_FTS_STAFF_UNVALIDATED': ('employees','FTS_STAFF_NUMBER_UNCLASSIFIED','LEGAL_ENTITY','PERSONS_INFERRED'),
}


def merge_raw_spark_bundle(native_bundle:dict, raw_bundle:dict)->dict:
    """Preserve native RFSD and append separate, explicitly quarantined raw SPARK dims.

    Requires exactly matching full cohort, provenance and fail-closed semantics.
    Stage39 run_id is a diagnostic marker and is not used as the live run ID.
    """
    required={'cohort','metrics','observations','search','run_id','as_of_date'}
    if not isinstance(raw_bundle,dict) or not required.issubset(raw_bundle):
        raise ValueError('SPARK_RAW_CONTRACT_MISSING')
    base=deepcopy(native_bundle)
    raw=deepcopy(raw_bundle)
    cohort=raw['cohort'];base_cohort=base['cohort']
    if len(set(cohort))!=len(cohort) or set(cohort)!=set(base_cohort):
        raise ValueError('SPARK_RAW_COHORT_MISMATCH')
    expected=set(RAW_TYPES.values())
    dims=[tuple(x) for x in raw['metrics']]
    if len(dims)!=3 or set(dims)!=expected:
        raise ValueError('SPARK_RAW_DIMENSIONS_UNSUPPORTED')
    if set(map(tuple,base['metrics'])).intersection(expected):
        raise ValueError('SPARK_RAW_DUPLICATE_DIMENSION')
    existing_ids={v['observation_id'] for v in base['observations']}
    seen=set()
    for obs in raw['observations']:
        oid=obs.get('observation_id')
        if not isinstance(oid,str) or not oid or oid in seen or oid in existing_ids:
            raise ValueError('SPARK_RAW_DUPLICATE_OBSERVATION')
        seen.add(oid)
        dim=RAW_TYPES.get(obs.get('evidence_type'))
        if dim is None or tuple(obs.get(k) for k in ('metric','measurement_semantics','entity_scope','unit'))!=dim:
            raise ValueError('SPARK_RAW_TYPE_SEMANTICS_MISMATCH')
        v=obs.get('validation')
        if obs.get('company_id') not in cohort or not isinstance(v,dict):
            raise ValueError('SPARK_RAW_IDENTITY_INVALID')
        if obs.get('source')!='SPARK' or obs.get('origin')!='SOURCE' or obs.get('quality_status')!='REVIEW':
            raise ValueError('SPARK_RAW_TRUST_PROMOTION_FORBIDDEN')
        if v.get('measurement_semantics_established') is not False:
            raise ValueError('SPARK_RAW_SEMANTICS_MUST_BE_UNATTESTED')
        sr=obs.get('source_record')
        if (not isinstance(sr,dict) or sr.get('canonical_fact') is not False
                or sr.get('budibase_publishable') is not False
                or sr.get('evidence_policy_capability')!='NOT_ASSERTED'
                or not isinstance(sr.get('xml_sha256'),str)
                or re.fullmatch(r'[0-9a-fA-F]{64}',sr['xml_sha256']) is None
                or str(sr.get('raw_value'))!=str(obs.get('value'))
                or sr.get('source_observation_id')!=oid):
            raise ValueError('SPARK_RAW_PROVENANCE_OR_DISPOSITION_INVALID')
        if obs.get('evidence_ids')!=[oid] or sr.get('company_candidate_id')!=obs.get('company_id'):
            raise ValueError('SPARK_RAW_PROVENANCE_LINK_INVALID')
        validate_raw_observation(obs)
    keys=set();dims_set=set(dims)
    for search in raw['search']:
        if search.get('company_id') not in cohort or tuple(search.get('dimension',[])) not in dims_set:
            raise ValueError('SPARK_RAW_SEARCH_SCOPE_INVALID')
        key=(search['company_id'],tuple(search['dimension']))
        if key in keys:raise ValueError('SPARK_RAW_SEARCH_SCOPE_DUPLICATED')
        keys.add(key)
    if len(keys)!=len(cohort)*len(dims):
        raise ValueError('SPARK_RAW_SEARCH_SCOPE_INCOMPLETE')
    base_keys={(s['company_id'],tuple(s['dimension'])) for s in base['search']}
    if keys.intersection(base_keys):
        raise ValueError('SPARK_RAW_SEARCH_SCOPE_COLLISION')
    base['metrics'].extend(raw['metrics'])
    base['observations'].extend(raw['observations'])
    base['search'].extend(raw['search'])
    base['spark_raw_intake_status']='QUARANTINE_ONLY_UNITS_AND_SEMANTICS_NOT_ATTESTED'
    base['spark_raw_input_run_id']=raw['run_id']
    return base
