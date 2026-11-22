"""Read-only assembly of a company snapshot candidate, preserving all source states."""
from collections import defaultdict
from .rfsd import digest, inn, number

CONTRACT='COMPANY_SNAPSHOT_CANDIDATE_V1'


def employee_projection(rows, target_year):
    normalized=[]
    for raw in rows:
        r=dict(raw)
        required=('observation_id','inn','metric','value','unit','reference_period','source','epistemic_status','evidence_ids','measure')
        if any(k not in r for k in required) or r['metric']!='employees' or r['unit']!='PERSONS':
            raise ValueError('invalid employee observation contract')
        if r['measure'] not in {'AVERAGE_HEADCOUNT','HEADCOUNT_AT_DATE'}:
            raise ValueError('unsupported employee measure; FTE needs a separate contract')
        n=number(r['value'])
        if not inn(r['inn']) or n is None or n<0 or n!=n.to_integral_value():
            raise ValueError('invalid employees value/identity')
        if type(r['reference_period']) is not int or not 1900<=r['reference_period']<=2100:
            raise ValueError('invalid employees period')
        if r['epistemic_status'] not in {'VERIFIED','SOURCE_REPORTED'}:
            raise ValueError('estimates need a separate contract')
        if r['epistemic_status']=='VERIFIED' and r['source']!='SPARK':
            raise ValueError('unsupported verified employees provider')
        if not r['observation_id'] or not isinstance(r['evidence_ids'],list) or not r['evidence_ids'] or not all(isinstance(x,str) and x for x in r['evidence_ids']):
            raise ValueError('employee provenance required')
        if r['epistemic_status']=='SOURCE_REPORTED' and not str(r.get('source_url','')).startswith(('https://','http://')):
            raise ValueError('source-reported employees require source URL')
        r['value']=str(int(n));normalized.append(r)
    if len({r['observation_id'] for r in normalized})!=len(normalized):
        raise ValueError('duplicate employee observation ID')
    def latest(group):
        group=[r for r in group if r['reference_period']<=target_year]
        if not group:return dict(status='NOT_FOUND_IN_SUPPLIED_OBSERVATIONS',value=None,year=None,evidence_ids=[])
        year=max(r['reference_period'] for r in group)
        chosen=[r for r in group if r['reference_period']==year]
        trusted=[r for r in chosen if r['epistemic_status']=='VERIFIED']
        chosen=trusted or chosen
        values=sorted({r['value'] for r in chosen})
        return dict(status='CONFLICT' if len(values)>1 else chosen[0]['epistemic_status'],value=values[0] if len(values)==1 else None,
            year=year,historical_fallback=year!=target_year,evidence_ids=sorted({v for r in chosen for v in r['evidence_ids']}),
            observation_ids=sorted(r['observation_id'] for r in chosen),sources=sorted({r['source'] for r in chosen}))
    measures=sorted({r['measure'] for r in normalized})
    incomparable=dict(status='INCOMPARABLE_MEASURES',value=None,year=None,evidence_ids=[])
    return dict(observations=sorted(normalized,key=lambda r:r['observation_id']),
                by_measure={m:latest([r for r in normalized if r['measure']==m]) for m in measures},
                latest_available=incomparable if len(measures)>1 else latest(normalized),
                latest_verified=incomparable if len({r['measure'] for r in normalized if r['epistemic_status']=='VERIFIED'})>1 else latest([r for r in normalized if r['epistemic_status']=='VERIFIED']))


def assemble(companies, links, geo, finance, employees, target_year, provenance):
    if type(target_year)is not int or not 1900<=target_year<=2100:raise ValueError('invalid target year')
    ids=[r['company_candidate_id'] for r in companies]
    if len(ids)!=len(set(ids)):raise ValueError('duplicate company candidate')
    by_id={r['company_candidate_id']:r for r in companies}
    by_inn={r['identifier_value']:r['company_candidate_id'] for r in companies if r.get('identifier_type')=='INN'}
    if len(by_inn)!=sum(r.get('identifier_type')=='INN' for r in companies):raise ValueError('ambiguous company INN')
    for r in companies:
        if r.get('identifier_type')=='INN' and not inn(r.get('identifier_value')):raise ValueError('invalid company INN')
    grouped={k:defaultdict(list) for k in ('links','geo','finance','employees')}
    for name,rows in (('links',links),('geo',geo),('finance',finance)):
        for row in rows:
            cid=row.get('company_candidate_id')
            if cid not in by_id:raise ValueError('orphan '+name+' record')
            if name=='finance' and (row.get('inn')!=by_id[cid].get('identifier_value') or row.get('target_year')!=target_year):
                raise ValueError('financial identity or period mismatch')
            if name=='geo' and (row.get('semantic_role') not in {'REGISTRATION','HEADQUARTERS','OPERATION'} or row.get('approval_status')!='APPROVED_SHADOW'):
                raise ValueError('invalid GEO approval contract')
            grouped[name][cid].append(row)
    for row in employees:
        if row.get('inn') not in by_inn:raise ValueError('out-of-cohort employee observation')
        grouped['employees'][by_inn[row['inn']]].append(row)
    result=[]
    for cid,c in sorted(by_id.items()):
        fin=grouped['finance'][cid]
        if len(fin)>1:raise ValueError('duplicate financial projection')
        source_links=sorted(grouped['links'][cid],key=digest)
        roles={role:sorted([r for r in grouped['geo'][cid] if r['semantic_role']==role],key=digest) for role in ('REGISTRATION','HEADQUARTERS','OPERATION')}
        emp=employee_projection(grouped['employees'][cid],target_year)
        blocks=['SIZE_POLICY_PENDING','DESCRIPTION_POLICY_PENDING','RELEASE_NOT_APPROVED']
        if not source_links:blocks.append('SOURCE_LINKS_MISSING')
        if not fin:blocks.append('FINANCIAL_PROJECTION_MISSING')
        if not emp['observations']:blocks.append('EMPLOYEES_NOT_COLLECTED')
        if c.get('resolution_outcome_shadow')!='PASS':blocks.append('IDENTITY_REQUIRES_REVIEW')
        if any(not rows for rows in roles.values()):blocks.append('GEO_HAS_UNKNOWN_ROLES')
        if fin and (fin[0]['outcome'] not in {'FOUND_CURRENT','FOUND_HISTORICAL'} or 'MISMATCH' in fin[0].get('comparison_statuses',[])):
            blocks.append('FINANCIAL_REQUIRES_REVIEW')
        if emp['latest_available']['status'] in {'CONFLICT','INCOMPARABLE_MEASURES'}:blocks.append('EMPLOYEES_CONFLICT')
        taxonomy=[{k:r.get(k,'') for k in ('source_record_id','canonical_sector_shadow','canonical_industry_shadow','canonical_subindustry_shadow','taxonomy_outcome_shadow')} for r in source_links]
        row=dict(contract_version=CONTRACT,company_candidate_id=cid,identity=dict(c),target_year=target_year,
            source_records=source_links,taxonomy_assignments=taxonomy,
            geography={role:dict(status='APPROVED_SHADOW' if rows else 'UNKNOWN',facts=rows) for role,rows in roles.items()},
            revenue=fin[0] if fin else dict(status='NOT_COLLECTED'),employees=emp,
            publication_status='CANDIDATE_ONLY',blockers=sorted(blocks),input_artifacts=provenance,
            description=dict(status='NOT_GENERATED',source_descriptions_preserved=True),size_decision=dict(status='NOT_EVALUATED'))
        identity_payload=dict(row,input_artifacts=sorted([dict(artifact_type=a['artifact_type'],sha256=a['sha256']) for a in provenance],key=digest))
        row['snapshot_row_id']=digest(identity_payload);result.append(row)
    return result
