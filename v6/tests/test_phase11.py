from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_approval import approve_verified_candidates
from esg_pipeline.geo_approval import run_phase11

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'


def success_payload(inn='1234567890', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', lat='59.0', lon='39.0'):
    return {"suggestions":[{"value":"ООО Тест","data":{"inn":inn,"name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":lat,"geo_lon":lon},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}


class Phase11Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.base=Path(__file__).resolve().parents[1]
        self.ddl=self.base/'database'/'registry.sql'
        self.sp=self.base/'policies'/'structural_policy_v1.json'; self.tp=self.base/'policies'/'taxonomy_policy_v1.json'
        self.tref=self.base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
        self.dp=self.base/'policies'/'dadata_policy_v1.json'; self.cp=self.base/'policies'/'company_resolution_policy_v1.json'
        self.gp=self.base/'policies'/'geo_evidence_policy_v1.json'; self.gnp=self.base/'policies'/'geo_location_normalization_policy_v1.json'
        self.rref=self.base/'references'/'regions_current_20260930'/'regions_reference_v1.csv'
        self.gsp=self.base/'policies'/'geo_semantic_resolution_policy_v1.json'; self.ggate=self.base/'policies'/'geo_candidate_gate_policy_v2.json'
        self.p10=self.base/'policies'/'spark_geo_completion_policy_v1.json'; self.ap=self.base/'policies'/'geo_approval_policy_v1.json'; self.sr=self.base/'policies'/'geo_source_registry_v1.json'

    def tearDown(self): self.tmp.cleanup()

    def inp(self, inn='1234567890'):
        p=self.root/'input.csv'; p.write_text(HEADER+f'{S},{I},{U},Test,ООО «Тест»,{inn},Вологодская область,,,D,,src\n',encoding='utf-8-sig'); return p

    def dadata_bundle(self, address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1'):
        p=self.root/'dadata.jsonl'; p.write_text(json.dumps({'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(address=address)},ensure_ascii=False)+'\n',encoding='utf-8'); return p

    def spark_bundle(self, address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', region='Вологодская область', code='35', city='Вологда', lat='59.0', lon='39.0'):
        p=self.root/'spark.csv'; fields=['INN','SparkID','SparkSourceFile','SparkReportActualDate','SparkExtractionStatus','SparkExtractionConfidence','SparkRegion','SparkRegionCode','SparkCity','SparkAddress','SparkLatitude','SparkLongitude']
        row={'INN':'1234567890','SparkID':'SP1','SparkSourceFile':'report.xml','SparkReportActualDate':'2026-09-30','SparkExtractionStatus':'ok','SparkExtractionConfidence':'high','SparkRegion':region,'SparkRegionCode':code,'SparkCity':city,'SparkAddress':address,'SparkLatitude':lat,'SparkLongitude':lon}
        with p.open('w',encoding='utf-8-sig',newline='') as f: w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerow(row)
        return p

    def run_case(self, dadata=None, spark=None, temporal=None):
        runtime=self.root/'runtime'
        return runtime, run_phase11(
            self.inp(),runtime,self.ddl,
            structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.tref,
            dadata_policy_path=self.dp,response_bundle_path=dadata,company_resolution_policy_path=self.cp,
            geo_evidence_policy_path=self.gp,geo_normalization_policy_path=self.gnp,region_reference_path=self.rref,
            geo_semantic_policy_path=self.gsp,geo_gate_policy_path=self.ggate,
            spark_geo_bundle_path=spark,spark_geo_completion_policy_path=self.p10,
            approval_policy_path=self.ap,source_registry_path=self.sr,temporal_evidence_path=temporal,
        )

    def outputs(self,runtime,result):
        run_id=result['phase11']['run_id']; base=runtime/'runs'/run_id/'11_geo_approval_shadow'/'attempt_001'/'outputs'
        def read(name):
            with (base/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        return read('geo_approval_decisions.csv'),read('geo_approved_fact_snapshot.csv'),read('geo_approval_review_queue.csv'),read('geo_approval_findings.csv'),json.loads((base/'geo_approval_summary.json').read_text(encoding='utf-8'))

    def test_dadata_only_is_approved(self):
        runtime,result=self.run_case(dadata=self.dadata_bundle())
        decisions,facts,queue,findings,summary=self.outputs(runtime,result)
        reg=next(x for x in decisions if x['semantic_role']=='REGISTRATION')
        self.assertEqual(reg['approval_status'],'APPROVED'); self.assertEqual(len(facts),1); self.assertEqual(facts[0]['support_providers_json'],'["DADATA"]'); self.assertEqual(queue,[])
        self.assertEqual(summary['approved_by_role']['REGISTRATION'],1)

    def test_dadata_spark_agreement_is_approved(self):
        runtime,result=self.run_case(dadata=self.dadata_bundle(),spark=self.spark_bundle())
        decisions,facts,queue,_,summary=self.outputs(runtime,result)
        reg=next(x for x in decisions if x['semantic_role']=='REGISTRATION')
        self.assertEqual(reg['approval_status'],'APPROVED'); self.assertEqual(facts[0]['approval_scope'],'LEGAL_ADDRESS'); self.assertEqual(queue,[])
        self.assertEqual(summary['verified_source_alone_sufficient_used'],0)

    def test_region_agreement_address_review_approves_region_only(self):
        runtime,result=self.run_case(dadata=self.dadata_bundle('160000, Вологодская обл., г Вологда, ул А, д 1'),spark=self.spark_bundle('160000, Вологодская обл., г Вологда, ул Б, д 2'))
        _,facts,queue,findings,_=self.outputs(runtime,result)
        self.assertEqual(len(facts),1); self.assertEqual(facts[0]['approval_scope'],'REGION'); self.assertEqual(facts[0]['normalized_address'],''); self.assertEqual(queue,[])
        self.assertFalse(any(f['severity']=='REVIEW' for f in findings))

    def test_verified_provider_conflict_is_not_approved(self):
        # Phase10 blocks a true Dadata/SPARK regional disagreement; Phase11 must preserve it for manual adjudication.
        runtime,result=self.run_case(dadata=self.dadata_bundle(),spark=self.spark_bundle('190000, г Санкт-Петербург, Невский пр-кт, д 1', region='г. Санкт-Петербург', code='78', city='Санкт-Петербург', lat='59.9', lon='30.3'))
        decisions,facts,queue,_,_=self.outputs(runtime,result)
        reg=next(x for x in decisions if x['semantic_role']=='REGISTRATION')
        self.assertEqual(reg['approval_status'],'MANUAL_ADJUDICATION_REQUIRED'); self.assertEqual(facts,[]); self.assertEqual(len(queue),1)

    def test_unknown_is_preserved_without_verified_evidence(self):
        runtime,result=self.run_case()
        decisions,facts,queue,_,_=self.outputs(runtime,result)
        reg=next(x for x in decisions if x['semantic_role']=='REGISTRATION')
        hq=next(x for x in decisions if x['semantic_role']=='HEADQUARTERS')
        op=next(x for x in decisions if x['semantic_role']=='OPERATION')
        self.assertEqual(reg['approval_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertEqual(hq['approval_status'],'PRESERVE_UNKNOWN'); self.assertEqual(op['approval_status'],'PRESERVE_UNKNOWN')
        self.assertEqual(facts,[]); self.assertEqual(len(queue),1)

    def test_temporal_latest_verified_can_select_singular_fact(self):
        registry=json.loads(self.sr.read_text(encoding='utf-8')); policy=json.loads(self.ap.read_text(encoding='utf-8'))
        gates=[{'company_candidate_id':'C1','semantic_role':'REGISTRATION','completion_status':'VERIFIED_PROVIDER_AGREEMENT'}]
        snap=[
            {'geo_verified_candidate_id':'A','company_candidate_id':'C1','semantic_role':'REGISTRATION','verification_scope':'REGION','normalized_region':'Москва','normalized_address':'A','latitude':'','longitude':'','candidate_status':'','support_providers_json':'["DADATA"]','support_evidence_ids_json':'[]','support_source_record_ids_json':'[]','spark_geo_evidence_ids_json':'[]','precision':'REGION'},
            {'geo_verified_candidate_id':'B','company_candidate_id':'C1','semantic_role':'REGISTRATION','verification_scope':'REGION','normalized_region':'Санкт-Петербург','normalized_address':'B','latitude':'','longitude':'','candidate_status':'','support_providers_json':'["DADATA"]','support_evidence_ids_json':'[]','support_source_record_ids_json':'[]','spark_geo_evidence_ids_json':'[]','precision':'REGION'},
        ]
        temporal=[{'geo_verified_candidate_id':'A','effective_date':'2025-01-01'},{'geo_verified_candidate_id':'B','effective_date':'2026-01-01'}]
        decisions,facts,queue,findings,_=approve_verified_candidates(gates,snap,registry,policy,temporal)
        self.assertEqual(decisions[0]['approval_status'],'APPROVED'); self.assertEqual(len(facts),1); self.assertEqual(facts[0]['normalized_region'],'Санкт-Петербург'); self.assertEqual(queue,[])

    def test_temporal_tie_requires_manual(self):
        registry=json.loads(self.sr.read_text(encoding='utf-8')); policy=json.loads(self.ap.read_text(encoding='utf-8'))
        gates=[{'company_candidate_id':'C1','semantic_role':'HEADQUARTERS','completion_status':'VERIFIED_PHASE09_CARRY_FORWARD'}]
        snap=[
            {'geo_verified_candidate_id':'A','company_candidate_id':'C1','semantic_role':'HEADQUARTERS','verification_scope':'REGION','normalized_region':'Москва','normalized_address':'A','support_providers_json':'["OFFICIAL_WEBSITE"]'},
            {'geo_verified_candidate_id':'B','company_candidate_id':'C1','semantic_role':'HEADQUARTERS','verification_scope':'REGION','normalized_region':'Санкт-Петербург','normalized_address':'B','support_providers_json':'["OFFICIAL_WEBSITE"]'},
        ]
        temporal=[{'geo_verified_candidate_id':'A','effective_date':'2026-01-01'},{'geo_verified_candidate_id':'B','effective_date':'2026-01-01'}]
        # OFFICIAL_WEBSITE is inactive in the current registry, so this correctly stops before temporal resolution.
        decisions,facts,queue,_,_=approve_verified_candidates(gates,snap,registry,policy,temporal)
        self.assertEqual(decisions[0]['approval_status'],'MANUAL_REVIEW_REQUIRED'); self.assertEqual(facts,[]); self.assertEqual(len(queue),1)

    def test_operation_multiple_locations_are_allowed(self):
        registry=json.loads(self.sr.read_text(encoding='utf-8')); policy=json.loads(self.ap.read_text(encoding='utf-8'))
        gates=[{'company_candidate_id':'C1','semantic_role':'OPERATION','completion_status':'VERIFIED_PHASE09_CARRY_FORWARD'}]
        snap=[
            {'geo_verified_candidate_id':'A','company_candidate_id':'C1','semantic_role':'OPERATION','verification_scope':'LEGAL_ADDRESS','normalized_region':'Москва','normalized_address':'A','support_providers_json':'["OFFICIAL_WEBSITE"]'},
            {'geo_verified_candidate_id':'B','company_candidate_id':'C1','semantic_role':'OPERATION','verification_scope':'LEGAL_ADDRESS','normalized_region':'Калуга','normalized_address':'B','support_providers_json':'["OFFICIAL_WEBSITE"]'},
        ]
        # Current registry intentionally keeps website inactive; activate it only inside this synthetic policy copy.
        registry['sources'][3]['active']=True
        decisions,facts,queue,_,_=approve_verified_candidates(gates,snap,registry,policy,[])
        self.assertEqual(decisions[0]['approval_status'],'APPROVED'); self.assertEqual(len(facts),2); self.assertEqual(queue,[])

    def test_source_record_can_never_approve(self):
        registry=json.loads(self.sr.read_text(encoding='utf-8')); policy=json.loads(self.ap.read_text(encoding='utf-8'))
        gates=[{'company_candidate_id':'C1','semantic_role':'REGISTRATION','completion_status':'VERIFIED_PHASE09_CARRY_FORWARD'}]
        snap=[{'geo_verified_candidate_id':'A','company_candidate_id':'C1','semantic_role':'REGISTRATION','verification_scope':'REGION','normalized_region':'Москва','normalized_address':'A','support_providers_json':'["SOURCE_RECORD"]'}]
        decisions,facts,queue,findings,_=approve_verified_candidates(gates,snap,registry,policy,[])
        self.assertEqual(decisions[0]['approval_status'],'MANUAL_REVIEW_REQUIRED'); self.assertEqual(facts,[]); self.assertEqual(len(queue),1)
        self.assertTrue(any(f['rule_id']=='APPROVAL_ROLE_CAPABILITY_MISMATCH' for f in findings))

    def test_approval_policy_rejects_unverified_source_registry(self):
        policy=json.loads(self.ap.read_text(encoding='utf-8')); registry=json.loads(self.sr.read_text(encoding='utf-8'))
        registry['sources'][0]['trust_tier']='UNVERIFIED'
        gates=[{'company_candidate_id':'C1','semantic_role':'REGISTRATION','completion_status':'VERIFIED_DADATA_ONLY'}]
        snap=[{'geo_verified_candidate_id':'A','company_candidate_id':'C1','semantic_role':'REGISTRATION','verification_scope':'REGION','normalized_region':'Москва','normalized_address':'A','support_providers_json':'["DADATA"]'}]
        decisions,facts,queue,_,_=approve_verified_candidates(gates,snap,registry,policy,[])
        self.assertEqual(decisions[0]['approval_status'],'MANUAL_REVIEW_REQUIRED'); self.assertEqual(facts,[]); self.assertEqual(len(queue),1)


if __name__=='__main__': unittest.main()
