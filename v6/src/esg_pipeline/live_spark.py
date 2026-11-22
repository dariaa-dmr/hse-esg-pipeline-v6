"""Independent immutable SPARK deliveries; native audit and GEO policy only."""
import csv,json,tempfile,xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import replace,asdict
from .bulk_intake import members,audit
from .spark_structure import parse_structure_bundle,_reports
from .util import file_sha256
from .productization import register_import
from . import operator_service as op

def inspect_delivery(path,out):
    sha=file_sha256(path);inns=set();methods=set()
    try:
        for name,raw in members(path):
            if not name.lower().endswith('.xml'):continue
            if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('XML_ENTITY_FORBIDDEN')
            for report in _reports(ET.fromstring(raw)):
                inn=(report.findtext('INN') or '').strip()
                if inn:inns.add(inn)
            methods.add('ExtendedReport' if 'extendedreport' in name.lower() else 'CompanyStructure')
        if not inns:raise ValueError('EMPTY_DELIVERY')
        out=Path(out);out.mkdir(parents=True,exist_ok=True);cohort=out/'delivery_inventory.csv';cohort.write_text('inn\n'+'\n'.join(sorted(inns))+'\n', encoding='utf-8')
        result=audit(path,cohort,out/'audit',len(inns));bundle=parse_structure_bundle(path);errors=[asdict(d) for d in bundle.diagnostics if d.severity=='ERROR']
        return dict(status='READY' if result['status']=='PASS' and not errors else 'BLOCKED_XML_AUDIT',sha256=sha,methods=sorted(methods),inns=sorted(inns),audit=result,diagnostics=errors,audit_scope='DELIVERY_INVENTORY_NOT_COHORT_COVERAGE')
    except Exception:return dict(status='BLOCKED_XML_AUDIT',sha256=sha,methods=sorted(methods),inns=sorted(inns))
def append(root,rid,paths):
    from . import phase10 as p10
    root=Path(root);f=op.foundation(root)
    refs={k:op.output_ref(f,rid,s,r) for k,s,r in [('companies','05_company_resolution_shadow','candidates'),('gate','09_geo_candidate_gate_adjudication_shadow','gate'),('snapshot','09_geo_candidate_gate_adjudication_shadow','candidate_snapshot')]}
    refs.update({'spark_delivery_'+str(i):register_import(root,Path(p),'SPARK_RAW_DELIVERY') for i,p in enumerate(paths)})
    def handler(inputs,out,ids):
        def read(p):
            with p.open(encoding='utf-8-sig',newline='') as h:return list(csv.DictReader(h))
        companies=read(inputs['companies']);inns={r['identifier_value'] for r in companies};legal=[];structural=[];findings=[];deliveries=[];observations=[];seen=set()
        policy=json.loads((root/'v6/policies/spark_geo_completion_policy_v2.json').read_text(encoding='utf-8'));reference=p10.RegionReference.load(root/'v6/references/regions_current_20260930/regions_reference_v1.csv')
        for key in sorted(k for k in inputs if k.startswith('spark_delivery_')):
            report=inspect_delivery(inputs[key],out/key);report.update(artifact_id=ids[key],matched_inns=sorted(inns.intersection(report['inns'])));deliveries.append(report)
            if report['status']!='READY' or report['sha256'] in seen:continue
            seen.add(report['sha256']);bundle=parse_structure_bundle(inputs[key]);obs=tuple(replace(o,raw_artifact_ref=report['sha256']+'/'+o.raw_artifact_ref) for o in bundle.observations if o.parent_inn in inns);bundle=replace(bundle,observations=obs);observations.extend(asdict(o) for o in obs)
            rows=[dict(INN=a.parent_inn,SparkID=a.parent_spark_id,SparkSourceFile=report['sha256']+'/'+a.raw_artifact_ref+'#sha256='+a.raw_artifact_sha256,SparkReportActualDate=a.source_actual_date or '',SparkExtractionStatus='ok',SparkExtractionConfidence='high',SparkAddress=a.address_raw or '') for a in bundle.legal_addresses if a.parent_inn in inns]
            le,lf=p10.normalize_spark_geo_evidence(rows,companies,reference,policy);se,sf=p10.normalize_structural_operation_evidence(bundle,companies,policy);legal.extend(le);structural.extend(se);findings.extend(lf+sf)
        gates,snapshot,queue,extra=p10.complete_verified_geo_v2(read(inputs['gate']),read(inputs['snapshot']),legal,structural,policy);findings.extend(extra)
        result={}
        for role,rows,fields in [('spark_geo_evidence',p10.legal_evidence_to_v2(legal)+structural,p10.SPARK_EVIDENCE_FIELDS_V2),('completion_gate',gates,p10.COMPLETION_GATE_FIELDS_V2),('verified_candidate_snapshot',snapshot,p10.VERIFIED_SNAPSHOT_FIELDS_V2),('completion_queue',queue,p10.QUEUE_FIELDS_V2),('findings',findings,p10.FINDING_FIELDS)]:
            path=out/(role+'.csv');p10.write_csv(path,rows,fields);result[role]=path
        result['summary']=op._json(out,'summary',dict(deliveries=deliveries,shadow=True,source_independence=True));result['observations']=op._json(out,'observations',observations)
        result.update({p.relative_to(out).as_posix().replace('/','_'):p for p in out.rglob('*') if p.is_file() and p not in result.values()})
        return 'SUCCEEDED_WITH_REVIEW',result
    types=dict(spark_geo_evidence='SPARK_GEO_EVIDENCE_V2',completion_gate='GEO_VERIFIED_COMPLETION_GATE',verified_candidate_snapshot='GEO_VERIFIED_CANDIDATE_SNAPSHOT',completion_queue='GEO_VERIFIED_COMPLETION_QUEUE',findings='GEO_VERIFIED_COMPLETION_FINDINGS',summary='GEO_VERIFIED_COMPLETION_SUMMARY')
    try:return op.stage(f,rid,p10.STAGE_NAME,refs,handler,types)
    finally:f.registry.close()
