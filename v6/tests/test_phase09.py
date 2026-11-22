from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_gate import gate_geo_candidates, validate_adjudication_rows
from esg_pipeline.phase09 import append_phase09_shadow, run_phase09
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'


def success_payload(inn='1234567890', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', lat='59.0', lon='39.0'):
    return {"suggestions":[{"value":"ООО Тест","data":{"inn":inn,"name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":lat,"geo_lon":lon},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}


def fact(fid, provider, role='REGISTRATION', region='Вологодская область', loc=None):
    return {
        'geo_fact_candidate_id':fid,'company_candidate_id':'C1','semantic_role':role,
        'location_candidate_id':loc or f'L_{fid}','location_candidate_type':'REGION',
        'precision':'REGION','normalized_region':region,'normalized_address':'',
        'latitude':'','longitude':'','candidate_status':'SUPPORTED','support_rule':'TEST',
        'support_count':'1','support_evidence_ids_json':f'["E_{fid}"]',
        'support_providers_json':json.dumps([provider]),'support_source_record_ids_json':'[]',
        'support_relationship_types_json':'[]','policy_id':'P8'
    }


def resolution(status, ids, role='REGISTRATION'):
    return {
        'company_candidate_id':'C1','semantic_role':role,'resolution_status':status,
        'resolution_reason':'test','logical_location_count':str(max(1,len(ids))) if ids else '0',
        'fact_candidate_count':str(len(ids)),'fact_candidate_ids_json':json.dumps(ids),
        'location_candidate_ids_json':json.dumps([f'L_{x}' for x in ids])
    }


class Phase09Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        base=Path(__file__).resolve().parents[1]
        self.ddl=base/'database'/'registry.sql'
        self.sp=base/'policies'/'structural_policy_v1.json'; self.tp=base/'policies'/'taxonomy_policy_v1.json'
        self.tref=base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
        self.dp=base/'policies'/'dadata_policy_v1.json'; self.cp=base/'policies'/'company_resolution_policy_v1.json'
        self.gp=base/'policies'/'geo_evidence_policy_v1.json'; self.gnp=base/'policies'/'geo_location_normalization_policy_v1.json'
        self.rref=base/'references'/'regions_current_20260930'/'regions_reference_v1.csv'
        self.gsp=base/'policies'/'geo_semantic_resolution_policy_v1.json'; self.ggate=base/'policies'/'geo_candidate_gate_policy_v2.json'

    def tearDown(self): self.tmp.cleanup()

    def inp(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); return p

    def bundle(self, objs):
        p=self.root/'bundle.jsonl'; p.write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in objs)+'\n',encoding='utf-8'); return p

    def run_case(self, body, bundle=None):
        runtime=self.root/'runtime'
        result=run_phase09(
            self.inp(body),runtime,self.ddl,
            structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.tref,
            dadata_policy_path=self.dp,response_bundle_path=bundle,company_resolution_policy_path=self.cp,
            geo_evidence_policy_path=self.gp,geo_normalization_policy_path=self.gnp,region_reference_path=self.rref,
            geo_semantic_policy_path=self.gsp,geo_gate_policy_path=self.ggate,
        )
        return runtime,result

    def outputs(self,runtime,result):
        run_id=result['phase09']['run_id']; base=runtime/'runs'/run_id/'09_geo_candidate_gate_adjudication_shadow'/'attempt_001'/'outputs'
        def read(name):
            with (base/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        return read('geo_candidate_gate.csv'),read('geo_candidate_snapshot.csv'),read('geo_adjudication_queue.csv'),read('geo_adjudication_decision_template.csv'),read('geo_gate_findings.csv'),json.loads((base/'geo_gate_summary.json').read_text(encoding='utf-8'))

    def role(self,gates,role): return next(r for r in gates if r['semantic_role']==role)
    def policy(self): return json.loads(self.ggate.read_text(encoding='utf-8'))

    def test_source_only_roles_require_manual_verification(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,Вологодская область,Вологодская область,D,,src\n'
        runtime,result=self.run_case(body)
        gates,snapshot,queue,templates,findings,summary=self.outputs(runtime,result)
        self.assertEqual({g['gate_status'] for g in gates},{'MANUAL_VERIFICATION_REQUIRED'})
        self.assertEqual(snapshot,[]); self.assertEqual(len(queue),3); self.assertEqual(len(templates),3); self.assertEqual(findings,[])
        self.assertTrue(all(r['required_action']=='MANUAL_VERIFICATION' for r in queue))
        self.assertEqual(summary['candidate_snapshot_rows'],0)

    def test_unknown_stays_unknown_while_source_registration_requires_verification(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        gates,snapshot,queue,_,_,_=self.outputs(runtime,result)
        self.assertEqual(self.role(gates,'REGISTRATION')['gate_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertEqual(self.role(gates,'HEADQUARTERS')['gate_status'],'PRESERVE_UNKNOWN')
        self.assertEqual(self.role(gates,'OPERATION')['gate_status'],'PRESERVE_UNKNOWN')
        self.assertEqual(snapshot,[]); self.assertEqual(len(queue),1)

    def test_source_vs_dadata_conflict_prefers_verified_dadata(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(address='190000, г. Санкт-Петербург, Невский пр-кт, д 1',lat='59.9',lon='30.3')}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        gates,snapshot,queue,templates,_,summary=self.outputs(runtime,result)
        reg=self.role(gates,'REGISTRATION')
        self.assertEqual(reg['phase08_resolution_status'],'CONFLICT')
        self.assertEqual(reg['gate_status'],'VERIFIED_SOURCE_PREFERRED'); self.assertEqual(reg['candidate_snapshot_included'],'1')
        self.assertEqual(len(queue),0); self.assertEqual(templates,[])
        regs=[r for r in snapshot if r['semantic_role']=='REGISTRATION']; self.assertEqual(len(regs),1)
        self.assertEqual(regs[0]['support_rule'],'DADATA_LEGAL_ADDRESS_DIRECT'); self.assertEqual(regs[0]['verification_tier'],'VERIFIED')
        self.assertIn('DADATA',regs[0]['trusted_support_providers_json'])
        self.assertEqual(summary['source_tier_overrides_applied'],1); self.assertEqual(summary['trusted_conflicts_auto_resolved'],0)

    def test_consistent_source_and_dadata_keeps_only_verified_dadata(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        gates,snapshot,queue,_,_,_=self.outputs(runtime,result)
        reg=self.role(gates,'REGISTRATION'); self.assertEqual(reg['gate_status'],'AUTO_ELIGIBLE_VERIFIED')
        regs=[r for r in snapshot if r['semantic_role']=='REGISTRATION']; self.assertEqual(len(regs),1)
        self.assertEqual(regs[0]['support_rule'],'DADATA_LEGAL_ADDRESS_DIRECT'); self.assertEqual(queue,[])
        self.assertEqual(len(json.loads(reg['suppressed_fact_candidate_ids_json'])),1)

    def test_review_is_still_manual_even_if_source_exists(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,Ленинградская область / неизвестная площадка,D,,src\n'
        runtime,result=self.run_case(body)
        gates,snapshot,queue,_,_,summary=self.outputs(runtime,result)
        op=self.role(gates,'OPERATION')
        self.assertEqual(op['gate_status'],'MANUAL_REVIEW_REQUIRED'); self.assertEqual(op['candidate_snapshot_included'],'0')
        self.assertEqual(len(queue),2)  # registration source-only + operation review
        self.assertTrue(any(r['required_action']=='MANUAL_REVIEW' and r['semantic_role']=='OPERATION' for r in queue))
        self.assertFalse(any(r['semantic_role']=='OPERATION' for r in snapshot)); self.assertEqual(summary['auto_promoted_review'],0)

    def test_source_only_multiple_operations_are_not_auto_eligible(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,"Ленинградская область, г. Санкт-Петербург",D,,src\n'
        runtime,result=self.run_case(body)
        gates,snapshot,queue,_,_,_=self.outputs(runtime,result)
        op=self.role(gates,'OPERATION'); self.assertEqual(op['gate_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertFalse(any(r['semantic_role']=='OPERATION' for r in snapshot))
        self.assertTrue(any(r['semantic_role']=='OPERATION' and r['required_action']=='MANUAL_VERIFICATION' for r in queue))

    def test_direct_spark_beats_unverified_source(self):
        facts=[fact('F_SRC','SOURCE_RECORD',region='Москва'),fact('F_SPARK','SPARK',region='Санкт-Петербург')]
        gates,snapshot,queue,_,findings=gate_geo_candidates(facts,[resolution('CONFLICT',['F_SRC','F_SPARK'])],[],self.policy())
        self.assertEqual(gates[0]['gate_status'],'VERIFIED_SOURCE_PREFERRED'); self.assertEqual(queue,[]); self.assertEqual(findings,[])
        self.assertEqual([r['geo_fact_candidate_id'] for r in snapshot],['F_SPARK'])

    def test_dadata_vs_spark_is_true_verified_conflict(self):
        facts=[fact('F_D','DADATA',region='Москва'),fact('F_S','SPARK',region='Санкт-Петербург')]
        gates,snapshot,queue,templates,findings=gate_geo_candidates(facts,[resolution('CONFLICT',['F_D','F_S'])],[],self.policy())
        self.assertEqual(gates[0]['gate_status'],'MANUAL_ADJUDICATION_REQUIRED'); self.assertEqual(snapshot,[])
        self.assertEqual(len(queue),1); self.assertEqual(queue[0]['required_action'],'MANUAL_ADJUDICATION'); self.assertEqual(len(templates),1); self.assertEqual(findings,[])

    def test_unclassified_provider_requires_manual_verification(self):
        facts=[fact('F_X','UNKNOWN_PROVIDER')]
        gates,snapshot,queue,_,_=gate_geo_candidates(facts,[resolution('RESOLVED',['F_X'])],[],self.policy())
        self.assertEqual(gates[0]['gate_status'],'MANUAL_VERIFICATION_REQUIRED'); self.assertEqual(snapshot,[]); self.assertEqual(len(queue),1)

    def test_verified_multiple_operations_are_preserved(self):
        facts=[fact('F1','SPARK',role='OPERATION',region='Москва'),fact('F2','SPARK',role='OPERATION',region='Санкт-Петербург')]
        gates,snapshot,queue,_,_=gate_geo_candidates(facts,[resolution('RESOLVED',['F1','F2'],role='OPERATION')],[],self.policy())
        self.assertEqual(gates[0]['gate_status'],'AUTO_ELIGIBLE_VERIFIED'); self.assertEqual(len(snapshot),2); self.assertEqual(queue,[])

    def test_phase08_upstream_artifacts_immutable_on_append(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        run_id=result['phase09']['run_id']; p8=runtime/'runs'/run_id/'08_geo_semantic_resolution_shadow'/'attempt_001'/'outputs'
        paths=[p8/'company_location_fact_candidates.csv',p8/'company_geo_role_resolution.csv',p8/'geo_semantic_findings.csv']
        before={p:file_sha256(p) for p in paths}; append_phase09_shadow(run_id,runtime,self.ddl,policy_path=self.ggate)
        self.assertEqual(before,{p:file_sha256(p) for p in paths})

    def test_policy_cannot_enable_true_conflict_auto_resolution(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        bad=self.root/'bad.json'; obj=self.policy(); obj['auto_resolve_conflicts']=True; bad.write_text(json.dumps(obj),encoding='utf-8')
        with self.assertRaises(ValueError): append_phase09_shadow(result['phase09']['run_id'],runtime,self.ddl,policy_path=bad)

    def test_policy_cannot_make_unverified_auto_eligible(self):
        bad=self.policy(); bad['unverified_source_auto_eligible']=True
        with self.assertRaises(ValueError): gate_geo_candidates([fact('F','SOURCE_RECORD')],[resolution('RESOLVED',['F'])],[],bad)

    def test_description_boundary_quality_gate_passes(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        checks={q['check_name']:q for q in result['phase09']['quality_checks']}
        for name in ['UNAPPROVED_GEO_NOT_EXPOSED_TO_DESCRIPTION','SNAPSHOT_VERIFIED_PROVIDERS_ONLY','UNVERIFIED_FACTS_EXCLUDED_FROM_SNAPSHOT','VERIFIED_SOURCE_PRIORITY_APPLIED']:
            self.assertEqual(checks[name]['status'],'PASS')

    def test_policy_cannot_expose_candidate_geo_to_descriptions(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        bad=self.root/'bad_description.json'; obj=self.policy(); obj['description_consumption_enabled']=True; bad.write_text(json.dumps(obj),encoding='utf-8')
        with self.assertRaises(ValueError): append_phase09_shadow(result['phase09']['run_id'],runtime,self.ddl,policy_path=bad)

    def test_gate_rejects_inconsistent_phase08_resolution(self):
        resolutions=[{'company_candidate_id':'C1','semantic_role':'REGISTRATION','resolution_status':'RESOLVED','resolution_reason':'x','logical_location_count':'1','fact_candidate_count':'1','fact_candidate_ids_json':'["MISSING"]','location_candidate_ids_json':'["L1"]'}]
        gates,snapshot,queue,templates,findings=gate_geo_candidates([],resolutions,[],self.policy())
        self.assertEqual(gates[0]['gate_status'],'BLOCKED_INVALID'); self.assertEqual(snapshot,[]); self.assertEqual(queue,[]); self.assertEqual(templates,[]); self.assertTrue(any(f['severity']=='FAIL' for f in findings))

    def test_blank_adjudication_template_validates_without_applying_decisions(self):
        queue=[{'adjudication_queue_id':'GADJ_1','company_candidate_id':'C1','semantic_role':'REGISTRATION','fact_candidate_ids_json':'["F1","F2"]'}]
        decisions=[{'adjudication_queue_id':'GADJ_1','adjudication_action':'','selected_fact_candidate_ids_json':'','decision_reason':'','adjudicator':''}]
        report=validate_adjudication_rows(queue,decisions,[{'geo_fact_candidate_id':'F1'},{'geo_fact_candidate_id':'F2'}])
        self.assertEqual(report['status'],'PASS'); self.assertEqual(report['decision_rows_with_action'],0)

    def test_manual_registration_selection_requires_exactly_one_fact(self):
        queue=[{'adjudication_queue_id':'GADJ_1','company_candidate_id':'C1','semantic_role':'REGISTRATION','fact_candidate_ids_json':'["F1","F2"]'}]
        facts=[{'geo_fact_candidate_id':'F1'},{'geo_fact_candidate_id':'F2'}]
        decisions=[{'adjudication_queue_id':'GADJ_1','adjudication_action':'SELECT_CANDIDATE','selected_fact_candidate_ids_json':'["F1","F2"]','decision_reason':'manual review','adjudicator':'human'}]
        report=validate_adjudication_rows(queue,decisions,facts)
        self.assertEqual(report['status'],'FAIL'); self.assertTrue(any(x['code']=='SINGLE_LOCATION_ROLE_REQUIRES_ONE_FACT' for x in report['issues']))

    def test_manual_operation_selection_may_choose_multiple_facts(self):
        queue=[{'adjudication_queue_id':'GADJ_1','company_candidate_id':'C1','semantic_role':'OPERATION','fact_candidate_ids_json':'["F1","F2"]'}]
        facts=[{'geo_fact_candidate_id':'F1'},{'geo_fact_candidate_id':'F2'}]
        decisions=[{'adjudication_queue_id':'GADJ_1','adjudication_action':'SELECT_CANDIDATE','selected_fact_candidate_ids_json':'["F1","F2"]','decision_reason':'both operations verified','adjudicator':'human'}]
        report=validate_adjudication_rows(queue,decisions,facts)
        self.assertEqual(report['status'],'PASS'); self.assertEqual(report['valid_decision_rows'],1)

    def test_keep_unknown_requires_human_reason(self):
        queue=[{'adjudication_queue_id':'GADJ_1','company_candidate_id':'C1','semantic_role':'HEADQUARTERS','fact_candidate_ids_json':'[]'}]
        report=validate_adjudication_rows(queue,[{'adjudication_queue_id':'GADJ_1','adjudication_action':'KEEP_UNKNOWN','selected_fact_candidate_ids_json':'','decision_reason':'','adjudicator':''}],[])
        self.assertEqual(report['status'],'FAIL'); self.assertTrue(any(x['code']=='KEEP_UNKNOWN_REQUIRES_REASON_AND_ADJUDICATOR' for x in report['issues']))


if __name__=='__main__': unittest.main()
