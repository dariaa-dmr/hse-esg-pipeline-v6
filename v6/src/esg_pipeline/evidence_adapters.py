"""Explicit adapters for existing v6 observations; no network or trust promotion."""
from .rfsd import reconcile as validate_verified, company_index
from .evidence_policy import numeric

REVENUE = ['revenue','ANNUAL_REVENUE','LEGAL_ENTITY_UNCONSOLIDATED','RUB']

def financial_bundle(companies, collection, verified, *, run_id, as_of_date):
    index=company_index(companies)
    validate_verified([],verified)
    output=[]
    for row in collection['observations']:
        if row.get('contract_version')!='RFSD_REVENUE_OBSERVATION_V1':raise ValueError('unsupported RFSD contract')
        if row['inn'] not in index or row['company_candidate_id']!=index[row['inn']]:raise ValueError('RFSD identity mismatch')
        if (row.get('metric'),row.get('unit'),row.get('entity_scope'),row.get('evidence_type'))!=('revenue','RUB','LEGAL_ENTITY_UNCONSOLIDATED','RFSD_FINANCIAL_STATEMENT_REVENUE'):
            raise ValueError('unsupported RFSD semantics')
        reasons=set(row['reasons']);flags=row['source_flags']
        original=flags.get('imputed')==0 and row.get('source_value_kind')=='DATASET_REPORTED'
        known_year=type(row['reference_period']) is int and not reasons.intersection({'INVALID_YEAR','PARTITION_YEAR_MISMATCH'})
        quality_reasons=reasons-{'NOT_TARGET_YEAR'}
        output.append(dict(observation_id=row['evidence_id'],company_id=index[row['inn']],
            metric='revenue',measurement_semantics='ANNUAL_REVENUE',entity_scope=row['entity_scope'],unit='RUB',
            source='RFSD',evidence_type=row['evidence_type'],reference_year=row['reference_period'],value=row['value_rub'],
            origin='SOURCE' if original else 'IMPUTED' if flags.get('imputed')==1 else 'UNKNOWN',
            quality_status='REVIEW' if quality_reasons else 'READY',evidence_ids=[row['evidence_id']],
            validation=dict(successful_read=True,metric_established=True,period_established=known_year,
                measurement_semantics_established=row['input_unit'] in {'RUB','THOUSAND_RUB'},entity_established=True,
                value_valid=numeric(row['value_rub']) is not None),source_record=dict(row)))
    for fact in verified:
        if fact['inn'] not in index:raise ValueError('out-of-cohort verified fact')
        output.append(dict(observation_id=fact['fact_id'],company_id=index[fact['inn']],metric='revenue',
            measurement_semantics='ANNUAL_REVENUE',entity_scope=fact['entity_scope'],unit='RUB',source='SPARK',
            evidence_type='SPARK_VERIFIED_REVENUE_SNAPSHOT',reference_year=fact['reference_period'],value=fact['value_rub'],
            origin='SOURCE',quality_status='READY',evidence_ids=fact['evidence_ids'],validation=dict(
                successful_read=True,metric_established=True,period_established=True,measurement_semantics_established=True,
                entity_established=True,value_valid=numeric(fact['value_rub']) is not None),source_record=dict(fact)))
    # Scope deliberately means supplied artifacts only; it is not complete SPARK discovery.
    search=[]
    for inn,cid in index.items():
        plan=['SUPPLIED_RFSD_CATALOG'];executions={plan[0]:'FOUND' if collection.get('acquisition_complete') and any(r['inn']==inn for r in collection['observations']) else 'NOT_FOUND' if collection.get('acquisition_complete') else 'FAILED'}
        if verified:
            plan.append('SUPPLIED_SPARK_SNAPSHOT');executions[plan[-1]]='FOUND' if any(r['inn']==inn for r in verified) else 'NOT_FOUND'
        search.append(dict(company_id=cid,dimension=REVENUE,plan=plan,executions=executions))
    return dict(run_id=run_id,as_of_date=as_of_date,cohort=sorted(index.values()),metrics=[REVENUE],observations=output,
                search=search,description_fields=[],source_scope='SUPPLIED_ARTIFACTS_ONLY',
                source_versions=dict(catalog_sha256=collection.get('catalog_sha256'),target_year_used_for_collection=collection.get('target_year')))
