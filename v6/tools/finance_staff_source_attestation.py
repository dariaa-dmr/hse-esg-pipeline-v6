"""Read-only SPARK raw Finance/Staff source attestation preflight (NOT admission).

Requires the pinned native Policy input, output, and supplied SPARK XML bundle.
No network, providers, database access, mutation of original inputs, or
capability/description authorization. Outputs ONLY to --out, a distinct folder.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

SOURCE_FIELDS = {
    'SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED': ('FINANCE_2110_2025', "./Data/Report/Finance/FinPeriod[@PeriodName='2025'][@DateBegin='2025-01-01'][@DateEnd='2025-12-31']/StringList/String[@Form='Отчет о финансовых результатах'][@Code='2110'][@Name='Выручка']", 'Value', 'ACCOUNTING_REVENUE_LINE_2110'),
    'SPARK_RAW_FTS_INCOME_UNVALIDATED': ('FTS_INCOME_2025', "./Data/Report/FinanceAndTaxesFTS/Period[@EndDate='2025-12-31']/Income", None, 'FTS_TAX_INCOME_DISTINCT_FROM_REVENUE'),
    'SPARK_RAW_FTS_STAFF_UNVALIDATED': ('FTS_STAFF_2025', "./Data/Report/StaffNumberFTS/Number[@ActualDate='2025-12-31']", None, 'FTS_STAFF_NUMBER_UNCLASSIFIED'),
}
EXPECTED_COUNTS = {
    'SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED': 284,
    'SPARK_RAW_FTS_STAFF_UNVALIDATED': 236,
    'SPARK_RAW_FTS_INCOME_UNVALIDATED': 235,
}


def sha_file(path: Path):
    h = sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def fail(code):
    raise ValueError(code)


def validate(raw_path: Path, xml_zip_path: Path, policy_path: Path, *, enforce_pinned_counts=True):
    raw = json.loads(raw_path.read_text('utf-8'))
    policy = json.loads(policy_path.read_text('utf-8'))
    if not isinstance(raw.get('observations'), list) or not isinstance(policy.get('observations'), list):
        fail('OBSERVATIONS_MISSING')
    raw_obs = raw['observations']
    if len(raw_obs) != len({o['observation_id'] for o in raw_obs}):
        fail('RAW_DUPLICATE_OBSERVATION_ID')
    policy_obs = {o['observation_id']: o for o in policy['observations']}
    if len(policy_obs) != len(policy['observations']) or set(policy_obs) != {o['observation_id'] for o in raw_obs}:
        fail('POLICY_SOURCE_OBSERVATIONS_DIFFER')
    if policy.get('budibase_writes') != 0 or policy.get('release_status') != 'NOT_AUTHORIZED':
        fail('POLICY_PUBLICATION_OR_RELEASE_MUST_BE_BLOCKED')
    counts = Counter(o['evidence_type'] for o in raw_obs)
    if set(counts) - set(SOURCE_FIELDS):
        fail('UNSUPPORTED_EVIDENCE_TYPE')
    if enforce_pinned_counts and (dict(counts) != EXPECTED_COUNTS or len(raw_obs) != 755 or len(raw['cohort']) != 290):
        fail('PINNED_INPUT_COUNTS_CHANGED')
    cohort = set(raw['cohort'])
    if any(o['company_id'] not in cohort for o in raw_obs):
        fail('OUT_OF_COHORT_OBSERVATION')
    entries, xml_hashes, findings = [], {}, []
    with zipfile.ZipFile(xml_zip_path) as z:
        names = set(z.namelist())
        for o in raw_obs:
            sr = o['source_record']; typ = o['evidence_type']; field,xpath,attr,semantics=SOURCE_FIELDS[typ]
            if o.get('reference_year') != 2025 or sr.get('source_field') != field or o.get('measurement_semantics') != semantics:
                fail('MEASUREMENT_FIELD_OR_PERIOD_MISMATCH')
            expected_locator = xpath + ('/@' + attr if attr else '/text()')
            if sr.get('source_locator') != expected_locator:
                fail('SOURCE_LOCATOR_MISMATCH')
            inn = sr.get('inn'); member = sr.get('member')
            if not re.fullmatch(r'\d{10}', inn or '') or member != f'ExtendedReport/{inn}.xml' or member not in names:
                fail('XML_MEMBER_OR_INN_INVALID')
            if member not in xml_hashes:
                blob = z.read(member)
                xml_hashes[member] = (sha256(blob).hexdigest(), ET.fromstring(blob))
            digest, tree = xml_hashes[member]
            if digest != sr.get('xml_sha256') or not re.fullmatch(r'[0-9a-fA-F]{64}',digest):
                fail('XML_SHA256_MISMATCH')
            xml_inns = tree.findall('./Data/Report/INN')
            if len(xml_inns) != 1 or (xml_inns[0].text or '').strip() != inn:
                fail('XML_ENTITY_INN_MISMATCH')
            els = tree.findall(xpath)
            if len(els) != 1:
                fail('XML_SOURCE_PATH_NOT_UNIQUE')
            xml_val = els[0].attrib.get(attr) if attr else els[0].text
            xml_val = (xml_val or '').strip()
            if (str(o['value']) != xml_val or str(sr.get('raw_value')) != xml_val or
                    sr.get('source_observation_id') != o['observation_id'] or
                    sr.get('company_candidate_id') != o['company_id']):
                fail('XML_RAW_VALUE_OR_PROVENANCE_MISMATCH')
            try:
                n = Decimal(xml_val)
            except InvalidOperation:
                fail('NON_NUMERIC_XML_VALUE')
            if not n.is_finite() or n < 0:
                fail('INVALID_NUMERIC_XML_VALUE')
            if typ.endswith('STAFF_UNVALIDATED') and n != n.to_integral_value():
                fail('NON_INTEGER_STAFF_VALUE')
            pol = policy_obs[o['observation_id']]
            if (pol.get('value') != o['value'] or pol.get('company_id') != o['company_id'] or
                    pol.get('trust') != 'QUARANTINED' or
                    pol.get('admissible_for_canonical_use') is not False or
                    pol.get('admissible_for_source_view') is not False or
                    pol.get('admissible_for_reference_year') is not False):
                fail('POLICY_QUARANTINE_OR_VALUE_MISMATCH')
            if (o.get('origin') != 'SOURCE' or o.get('quality_status') != 'REVIEW' or o.get('validation',{}).get('measurement_semantics_established') is not False or
                    sr.get('unit_in_xml') not in ('NOT_EXPLICIT','PERSONS_INFERRED') or
                    sr.get('canonical_fact') is not False or sr.get('budibase_publishable') is not False):
                fail('SEMANTIC_HOLD_DISPOSITION_VIOLATED')
            is_zero = (typ=='SPARK_RAW_FTS_STAFF_UNVALIDATED' and n==0)
            is_discrepancy = sr.get('comparison_status')=='NUMERIC_DISCREPANCY_REVIEW'
            identity_review = sr.get('identity_outcome')!='PASS'
            flags = ['MEASUREMENT_SEMANTICS_UNATTESTED']
            if typ=='SPARK_RAW_FTS_STAFF_UNVALIDATED':flags += ['PERSONS_INFERRED_NOT_ATTESTED']
            else:flags += ['FINANCIAL_UNIT_NOT_EXPLICIT_IN_XML']
            if is_zero:flags += ['STAFF_ZERO_REQUIRES_EXPLICIT_POLICY']
            if is_discrepancy:flags += ['RFSD_NUMERIC_DISCREPANCY_REVIEW']
            if identity_review:flags += ['COMPANY_IDENTITY_REVIEW']
            entries.append(dict(observation_id=o['observation_id'],company_id=o['company_id'],inn=inn,
                    evidence_type=typ,source_field=field,reference_year=o['reference_year'],
                    raw_value=xml_val,raw_unit=o['unit'],xml_unit_disposition=sr.get('unit_in_xml'),
                    xml_member=member,xml_sha256=digest,source_locator=sr.get('source_locator'),
                    identity_outcome=sr.get('identity_outcome'),comparison_status=sr.get('comparison_status') or '',
                    staff_zero=int(is_zero),rfsd_discrepancy=int(is_discrepancy),
                    semantic_review_flags=';'.join(flags),policy_trust=pol.get('trust'),
                    canonical_admitted=int(pol.get('admissible_for_canonical_use',False)),
                    source_view_admitted=int(pol.get('admissible_for_source_view',False))))
    zeros = [e for e in entries if e['staff_zero']]
    discrepancies=[e for e in entries if e['rfsd_discrepancy']]
    identity_reviews=[e for e in entries if e['identity_outcome']!='PASS']
    decisions=[]
    for typ in SOURCE_FIELDS:
        subset=[e for e in entries if e['evidence_type']==typ]
        decisions.append(dict(evidence_type=typ,count=len(subset),
                xml_reconciled=len(subset),identity_review=sum(e['identity_outcome']!='PASS' for e in subset),
                raw_unit=subset[0]['raw_unit'] if subset else '',
                unit_explicit_in_xml='NO',semantic_definition_attested='NO',
                external_source_contract_attested='NO',reference_period='2025',
                admission_status='HOLD',confirmed_source_records='YES',
                required_decisions=('Approve 2110 monetary scale and legal-entity/nonconsolidated scope from official SPARK contract + source cross-check' if typ=='SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED' else
                'Attest FTS income measure and unit; do NOT equate FTS income to accounting revenue' if typ=='SPARK_RAW_FTS_INCOME_UNVALIDATED' else
                'Attest whether StaffNumberFTS means annual average or point-in-time headcount, unit persons and zero treatment')))
    return dict(
        report={
            'contract':'FINANCE_STAFF_XML_SOURCE_ATTESTATION_PREFLIGHT_V1',
            'run_id':policy.get('run_id'), 'raw_input_sha256':sha_file(raw_path),
            'xml_archive_sha256':sha_file(xml_zip_path),'policy_snapshot_sha256':sha_file(policy_path),
            'cohort_companies':len(cohort),'observations':len(entries),'xml_members_reconciled':len(xml_hashes),
            'types':dict(counts),'identity_review_observations':len(identity_reviews),
            'identity_review_unique_companies':len(set(e['company_id'] for e in identity_reviews)),
            'staff_zero_observations':len(zeros),'rfsd_numeric_discrepancy_observations':len(discrepancies),
            'policy_canonical_admitted':sum(e['canonical_admitted'] for e in entries),
            'policy_source_view_admitted':sum(e['source_view_admitted'] for e in entries),
            'xml_field_value_and_sha_verified':len(entries),
            'semantic_attestation_complete':False,
            'decision':'HOLD_NO_CAPABILITY_PROMOTION_NO_PUBLISH',
            'original_source_zip_equivalence_proven':False,
            'note':'This checks byte-identical XML member hashes and value extraction, NOT provider ownership, explicit units, mean-vs-date semantics, or archival ZIP equivalence.'
        },
        entries=entries,decisions=decisions,
        exceptions=[e for e in entries if e['staff_zero'] or e['rfsd_discrepancy'] or e['identity_outcome']!='PASS'],
    )


def write_outputs(result: dict, outdir: Path):
    outdir.mkdir(parents=True,exist_ok=True)
    (outdir/'SOURCE_ATTESTATION_REPORT.json').write_text(json.dumps(result['report'],ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for key,name in [('entries','observation_review_ledger.csv'),('decisions','attestation_decision_matrix.csv'),('exceptions','priority_review_cases.csv')]:
        rows=result[key]
        with (outdir/name).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else list(result['entries'][0]))
            w.writeheader();w.writerows(rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raw',type=Path,required=True)
    p.add_argument('--xml-zip',type=Path,required=True)
    p.add_argument('--policy',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--unpin-counts-for-test',action='store_true',help=argparse.SUPPRESS)
    a=p.parse_args()
    r=validate(a.raw,a.xml_zip,a.policy,enforce_pinned_counts=not a.unpin_counts_for_test)
    write_outputs(r,a.out)
    print(json.dumps(r['report'],ensure_ascii=False,indent=2))

if __name__=='__main__':main()
