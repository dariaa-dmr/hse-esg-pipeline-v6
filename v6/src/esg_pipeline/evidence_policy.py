"""Opt-in policy v1.1 shadow engine. Does not replace the frozen GEO pipeline.

Inputs are explicit normalized evidence plus validation attestations from adapters.
It is not a source collector, an identity verifier, or a publication gate.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from .rfsd import digest

CONTRACT = 'EVIDENCE_POLICY_SHADOW_V1_1'
# Entries derive from existing RFSD and caller-supplied SPARK fact contracts.
# No Dadata financial capability is invented. GEO keeps its own typed registry.
CAPABILITIES = (
    ('SPARK', 'SPARK_VERIFIED_REVENUE_SNAPSHOT', 'revenue', 'ANNUAL_REVENUE', 'LEGAL_ENTITY_UNCONSOLIDATED', 'RUB', 'VERIFIED'),
    ('RFSD', 'RFSD_FINANCIAL_STATEMENT_REVENUE', 'revenue', 'ANNUAL_REVENUE', 'LEGAL_ENTITY_UNCONSOLIDATED', 'RUB', 'SOURCE_REPORTED'),
    ('SPARK', 'SPARK_EMPLOYEE_OBSERVATION', 'employees', 'AVERAGE_HEADCOUNT', 'LEGAL_ENTITY', 'PERSONS', 'VERIFIED'),
    ('SPARK', 'SPARK_EMPLOYEE_OBSERVATION', 'employees', 'HEADCOUNT_AT_DATE', 'LEGAL_ENTITY', 'PERSONS', 'VERIFIED'),
)

def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('as_of_date requires timezone')
    return dt

def numeric(value):
    if value is None or isinstance(value, bool) or str(value).strip() == '':
        return None
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return n if n.is_finite() and n >= 0 else None

def dimension(o):
    return (o['metric'], o['measurement_semantics'], o['entity_scope'], o['unit'])

def assess(raw, cohort, as_of_date, capabilities=CAPABILITIES):
    o = dict(raw)
    required = ('observation_id', 'company_id', 'metric', 'measurement_semantics',
                'entity_scope', 'unit', 'source', 'evidence_type', 'reference_year',
                'value', 'origin', 'quality_status', 'evidence_ids', 'validation')
    if any(k not in o for k in required):
        raise ValueError('incomplete observation contract')
    if not isinstance(o['observation_id'], str) or not o['observation_id']:
        raise ValueError('observation_id required')
    if o['company_id'] not in cohort:
        raise ValueError('out-of-cohort observation')
    key = (o['source'], o['evidence_type'], *dimension(o))
    matches = [x[-1] for x in capabilities if x[:-1] == key]
    if len(matches) > 1:
        raise ValueError('duplicate capability')
    trust = matches[0] if matches else 'QUARANTINED'
    if trust not in {'VERIFIED', 'SOURCE_REPORTED', 'QUARANTINED'}:
        raise ValueError('unsupported trust level')
    v = o['validation']
    if not isinstance(v, dict): raise ValueError('validation must be an object')
    checks = ['successful_read', 'metric_established', 'period_established',
              'measurement_semantics_established', 'entity_established']
    reasons = [k.upper() + '_NOT_ESTABLISHED' for k in checks if v.get(k) is not True]
    if not matches: reasons.append('CAPABILITY_NOT_REGISTERED')
    if o['origin'] != 'SOURCE': reasons.append('NOT_ORIGINAL_SOURCE_EVIDENCE')
    if not isinstance(o['evidence_ids'], list) or not o['evidence_ids'] or not all(isinstance(e,str) and e for e in o['evidence_ids']):
        reasons.append('PROVENANCE_MISSING')
    y = o['reference_year']
    if type(y) is not int or not 1900 <= y <= timestamp(as_of_date).year:
        reasons.append('INVALID_OR_FUTURE_YEAR')
    if o['value'] is None or str(o['value']).strip() == '': reasons.append('MISSING_SOURCE_VALUE')
    reference_ok = not reasons
    n = numeric(o['value'])
    value_ok = (reference_ok and o['quality_status'] == 'READY'
                and v.get('value_valid') is True and n is not None)
    if o['metric'] == 'employees' and n is not None and n != n.to_integral_value():
        value_ok = False
    # SOURCE_REPORTED may be presented as a separate observation view, not canonical fact.
    canonical_ok = value_ok and trust == 'VERIFIED'
    return dict(o, trust=trust, admissible_for_reference_year=reference_ok,
                admissible_for_canonical_use=canonical_ok,
                admissible_for_source_view=value_ok,
                reference_admissibility_reasons=sorted(reasons),
                normalized_value=format(n, 'f') if n is not None else None)

def reconcile_group(rows):
    """Only compare identical company, metric, semantics, entity, unit and year."""
    if not rows: return dict(status='NO_USABLE_VALUE', value=None, observation_ids=[])
    keys = {(r['company_id'], dimension(r), r['reference_year']) for r in rows}
    if len(keys) != 1: raise ValueError('incomparable observations')
    usable = [r for r in rows if r['admissible_for_source_view']]
    trusted = [r for r in usable if r['admissible_for_canonical_use']]
    chosen = trusted or usable
    values = {Decimal(r['normalized_value']) for r in chosen}
    discrepancy = len({Decimal(r['normalized_value']) for r in usable}) > 1
    if not chosen:
        status = 'REVIEW' if any(r['quality_status'] == 'REVIEW' for r in rows) else 'NO_USABLE_VALUE'
    elif len(values) > 1: status = 'REVIEW'
    elif trusted:
        status = 'VERIFIED_SOURCE_PREFERRED' if discrepancy else 'VERIFIED'
    else: status = 'SOURCE_REPORTED'
    value = format(next(iter(values)), 'f') if len(values) == 1 else None
    return dict(status=status, value=value,
                observation_ids=sorted(r['observation_id'] for r in chosen),
                all_observation_ids=sorted(r['observation_id'] for r in rows),
                discrepancy_recorded=discrepancy, year=rows[0]['reference_year'],
                canonical=status in {'VERIFIED','VERIFIED_SOURCE_PREFERRED'})

def completeness(plan, executions):
    """Plan is explicit route IDs for one company and one metric dimension.

Executions are latest declared outcomes, not a promise about all internet sources.
"""
    if len(plan) != len(set(plan)) or any(not isinstance(x,str) or not x for x in plan):
        raise ValueError('invalid source plan')
    if set(executions) - set(plan): raise ValueError('execution outside declared plan')
    allowed = {'FOUND', 'NOT_FOUND', 'FAILED', 'NOT_CHECKED'}
    if any(v not in allowed for v in executions.values()): raise ValueError('invalid execution status')
    checked = sorted(k for k in plan if executions.get(k) in {'FOUND','NOT_FOUND'})
    failed = sorted(k for k in plan if executions.get(k) == 'FAILED')
    unchecked = sorted(set(plan)-set(checked)-set(failed))
    if not plan or len(unchecked) == len(plan): state = 'NOT_STARTED'
    elif len(checked) == len(plan): state = 'COMPLETE_WITHIN_DECLARED_SCOPE'
    else: state = 'INCOMPLETE'
    return dict(state=state, declared_sources=sorted(plan),checked_sources=checked,
                failed_sources=failed,unchecked_sources=unchecked)

def build_snapshot(bundle, capabilities=CAPABILITIES):
    for key in ('run_id','as_of_date','cohort','metrics','observations','search'):
        if key not in bundle: raise ValueError('missing bundle field '+key)
    timestamp(bundle['as_of_date'])
    if bundle.get('mode','LATEST_ADMISSIBLE')!='LATEST_ADMISSIBLE':
        raise ValueError('fixed period uses the legacy explicit target-year route')
    cohort = bundle['cohort']
    if not cohort or len(cohort) != len(set(cohort)) or any(not isinstance(x,str) or not x for x in cohort):
        raise ValueError('cohort must contain unique nonempty identifiers')
    metrics = [tuple(x) for x in bundle['metrics']]
    if not metrics or len(set(metrics)) != len(metrics) or any(len(x)!=4 for x in metrics):
        raise ValueError('metrics require unique metric/semantics/entity/unit tuples')
    if any(len(x)!=7 for x in capabilities) or len({x[:-1] for x in capabilities})!=len(capabilities):
        raise ValueError('invalid capability registry')
    seen = {}; all_raw=[]
    for raw in bundle['observations']:
        oid=raw.get('observation_id')
        if oid in seen and seen[oid]!=raw:raise ValueError('observation ID collision')
        seen[oid]=raw;all_raw.append(dict(raw))
    rows=[assess(raw,set(cohort),bundle['as_of_date'],capabilities) for _,raw in sorted(seen.items())]
    if any(dimension(r) not in metrics for r in rows):raise ValueError('undeclared metric dimension')
    searches={}
    for s in bundle['search']:
        k=(s['company_id'],tuple(s['dimension']))
        if k[0] not in cohort or k[1] not in metrics or k in searches:raise ValueError('invalid or duplicate search scope')
        searches[k]=completeness(s['plan'],s['executions'])
    refs={}
    for d in metrics:
        eligible=[r for r in rows if dimension(r)==d and r['admissible_for_reference_year']]
        year=max((r['reference_year'] for r in eligible),default=None)
        refs[d]=dict(reference_year=year, reference_population='RUN_COHORT',
                     reference_year_evidence_ids=sorted(r['observation_id'] for r in eligible if r['reference_year']==year))
    companies=[]
    for cid in sorted(cohort):
        output=[]
        for d in sorted(metrics):
            obs=[r for r in rows if r['company_id']==cid and dimension(r)==d]
            ref=refs[d]; search=searches.get((cid,d),completeness([],{}))
            groups=defaultdict(list)
            for r in obs:
                if r['admissible_for_reference_year']:groups[r['reference_year']].append(r)
            reconciled=[reconcile_group(groups[y]) for y in sorted(groups)]
            def view(tier=None):
                selected=[r for r in obs if r['admissible_for_source_view'] and (tier is None or r['trust']==tier)]
                if not selected:return dict(status='NO_USABLE_VALUE',value=None,year=None,historical_fallback=None,reference_gap_years=None,calendar_age_years=None,observation_ids=[])
                year=max(r['reference_year'] for r in selected)
                item=reconcile_group([r for r in selected if r['reference_year']==year])
                return dict(item,historical_fallback=year<ref['reference_year'],reference_gap_years=ref['reference_year']-year,calendar_age_years=timestamp(bundle['as_of_date']).year-year)
            latest=view(); verified=view('VERIFIED'); reported=view('SOURCE_REPORTED')
            usable=latest['value'] is not None
            if usable: outcome='FOUND'
            elif obs:outcome='REVIEW'
            elif search['state']=='COMPLETE_WITHIN_DECLARED_SCOPE':outcome='UNKNOWN_WITHIN_DECLARED_SCOPE'
            elif search['state']=='NOT_STARTED':outcome='NOT_CHECKED'
            else:outcome='SEARCH_INCOMPLETE'
            # No field is granted description permission by trust alone.
            authorized = bool(verified.get('canonical') and list(d) in bundle.get('description_fields',[]))
            output.append(dict(dimension=list(d),**ref,search=search,outcome=outcome,observation_count=len(obs),
                latest_available=latest,latest_verified=verified,latest_source_reported=reported,
                reconciliation=reconciled,description=dict(authorized=authorized,observation_ids=verified['observation_ids'] if authorized else [])))
        companies.append(dict(company_id=cid,metrics=output))
    ref_result=[]
    for d in sorted(metrics):
        states=[searches.get((cid,d),completeness([],{})) for cid in cohort]
        ref_result.append(dict(dimension=list(d),**refs[d],
            discovery_completeness='COMPLETE_WITHIN_DECLARED_SCOPE' if all(x['state']=='COMPLETE_WITHIN_DECLARED_SCOPE' for x in states) else 'INCOMPLETE' if any(x['state']!='NOT_STARTED' for x in states) else 'NOT_STARTED',
            checked_sources=sorted({s for x in states for s in x['checked_sources']})))
    result=dict(contract=CONTRACT,run_id=bundle['run_id'],as_of_date=bundle['as_of_date'],
        cohort_digest=digest(sorted(cohort)),cohort_count=len(cohort),
        policy_registry_digest=digest(capabilities),input_digest=digest(bundle),
        reference_periods=ref_result,observations=rows,source_records=all_raw,
        companies=companies,accounting_records=len(cohort)*len(metrics),
        budibase_writes=0,release_status='NOT_AUTHORIZED',size_decision='NOT_EVALUATED')
    result['snapshot_digest']=digest(result)
    return result

def write_shadow(bundle, output_dir):
    """Atomic new output directory; same content rerun is an idempotent readback."""
    import json, os, tempfile, shutil
    from pathlib import Path
    result=build_snapshot(bundle)
    output=Path(output_dir)
    payload=json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2)+'\n'
    if output.exists():
        expected={'snapshot.json','input_bundle.json'}
        if {p.name for p in output.iterdir()}!=expected:raise ValueError('incomplete or unexpected output directory')
        if (output/'snapshot.json').read_text(encoding='utf-8')!=payload or json.loads((output/'input_bundle.json').read_text(encoding='utf-8'))!=bundle:
            raise ValueError('changed or tampered inputs/output; use a new run directory')
        return result
    output.parent.mkdir(parents=True,exist_ok=True)
    temporary=Path(tempfile.mkdtemp(prefix='.policy-',dir=output.parent))
    try:
        (temporary/'snapshot.json').write_text(payload, encoding='utf-8')
        (temporary/'input_bundle.json').write_text(json.dumps(bundle,ensure_ascii=False,sort_keys=True,indent=2)+'\n', encoding='utf-8')
        os.rename(temporary,output)
    finally:
        if temporary.exists():shutil.rmtree(temporary)
    return result

def main():
    import argparse,json
    from pathlib import Path
    p=argparse.ArgumentParser(description='Offline opt-in evidence policy shadow. No network or database writes.')
    p.add_argument('--input',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();r=write_shadow(json.loads(a.input.read_text(encoding='utf-8')),a.output)
    print(json.dumps({'companies':r['cohort_count'],'accounting_records':r['accounting_records'],'snapshot_digest':r['snapshot_digest'],'budibase_writes':0}))

if __name__=='__main__':main()
