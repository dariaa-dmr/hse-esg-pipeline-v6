"""Financial view candidate: freshness and verification remain independent."""
from .rfsd import company_index, digest

POLICY = {
    'version': 'FINANCIAL_PROJECTION_V1',
    'latest_available': 'LATEST_NONFUTURE_YEAR_THEN_VERIFIED_WITHIN_YEAR',
    'latest_verified': 'LATEST_NONFUTURE_VERIFIED_SPARK_YEAR',
    'source_reported': 'RETAIN_SEPARATELY_INCLUDING_REVIEW',
    'conflict': 'NO_ARBITRARY_WINNER',
    'promotion': 'NONE',
}

def project(companies, observations, verified, target_year, complete):
    from .rfsd_collect import select_coverage
    from .rfsd import reconcile
    comparisons=reconcile(observations,verified)
    available={r['inn']:r for r in select_coverage(companies,observations,verified,target_year,complete)}
    trusted={r['inn']:r for r in select_coverage(companies,[],verified,target_year,complete)}
    reported={r['inn']:r for r in select_coverage(companies,observations,[],target_year,complete)}
    result=[]
    for key,cid in sorted(company_index(companies).items()):
        latest=available[key]
        outcome=('SEARCH_INCOMPLETE' if not complete else 'CONFLICT' if latest['status']=='CONFLICT' else
                 'NOT_FOUND' if latest['value_rub'] is None else
                 'FOUND_REVIEW' if latest['status']=='SOURCE_REPORTED_REVIEW' else
                 'FOUND_HISTORICAL' if latest['historical_fallback'] else 'FOUND_CURRENT')
        row=dict(contract_version=POLICY['version'], policy_sha256=digest(POLICY),inn=key,
            company_candidate_id=cid,metric='revenue',target_year=target_year,
            latest_available=latest,latest_verified=trusted[key],latest_source_reported=reported[key],
            outcome=outcome,comparison_statuses=sorted({r['comparison_status'] for r in comparisons if r['inn']==key}),
            description_use='NOT_AUTHORIZED',release_use='NOT_AUTHORIZED',canonical_fact_writes=0)
        row['projection_id']=digest(row)
        result.append(row)
    return result
