from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.phase10 import run_phase10, append_phase10_shadow
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'


def success_payload(inn='1234567890', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', lat='59.0', lon='39.0'):
    return {"suggestions":[{"value":"ООО Тест","data":{"inn":inn,"name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":lat,"geo_lon":lon},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}


class Phase10Tests(unittest.TestCase):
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
        self.p10=base/'policies'/'spark_geo_completion_policy_v1.json'

    def tearDown(self): self.tmp.cleanup()

    def inp(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); return p

    def dadata_bundle(self, objs):
        p=self.root/'dadata.jsonl'; p.write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in objs)+'\n',encoding='utf-8'); return p

    def spark_bundle(self, rows):
        p=self.root/'spark.csv'
        fields=['INN','SparkID','SparkSourceFile','SparkReportActualDate','SparkExtractionStatus','SparkExtractionConfidence','SparkRegion','SparkRegionCode','SparkCity','SparkAddress','SparkLatitude','SparkLongitude']
        with p.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
        return p

    def spark(self, inn='1234567890', region='Вологодская область', code='35', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', status='ok', lat='59.0', lon='39.0', sid='SP1'):
        return {'INN':inn,'SparkID':sid,'SparkSourceFile':'report.xml','SparkReportActualDate':'2026-09-30','SparkExtractionStatus':status,'SparkExtractionConfidence':'high','SparkRegion':region,'SparkRegionCode':code,'SparkCity':'Вологда','SparkAddress':address,'SparkLatitude':lat,'SparkLongitude':lon}

    def run_case(self, body, dadata=None, spark=None):
        runtime=self.root/'runtime'
        result=run_phase10(
            self.inp(body),runtime,self.ddl,
            structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.tref,
            dadata_policy_path=self.dp,response_bundle_path=dadata,company_resolution_policy_path=self.cp,
            geo_evidence_policy_path=self.gp,geo_normalization_policy_path=self.gnp,region_reference_path=self.rref,
            geo_semantic_policy_path=self.gsp,geo_gate_policy_path=self.ggate,
            spark_geo_bundle_path=spark,spark_geo_completion_policy_path=self.p10,
        )
        return runtime,result

    def outputs(self,runtime,result):
        run_id=result['phase10']['run_id']; base=runtime/'runs'/run_id/'10_verified_geo_evidence_completion_shadow'/'attempt_001'/'outputs'
        def read(name):
            with (base/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        return read('spark_geo_evidence.csv'),read('geo_verified_completion_gate.csv'),read('geo_verified_candidate_snapshot.csv'),read('geo_verified_completion_queue.csv'),read('geo_verified_completion_findings.csv'),json.loads((base/'geo_verified_completion_summary.json').read_text(encoding='utf-8'))

    def role(self,gates,role): return next(r for r in gates if r['semantic_role']==role)

    def test_source_only_registration_completed_by_spark(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'
        runtime,result=self.run_case(body,spark=self.spark_bundle([self.spark()]))
        evidence,gates,snapshot,queue,findings,summary=self.outputs(runtime,result)
        self.assertEqual(evidence[0]['evidence_status'],'ACCEPTED')
        reg=self.role(gates,'REGISTRATION'); self.assertEqual(reg['completion_status'],'VERIFIED_SPARK_ONLY')
        self.assertEqual(reg['verified_candidate_included'],'1'); self.assertEqual(len(snapshot),1)
        self.assertEqual(snapshot[0]['support_providers_json'],'["SPARK"]')
        self.assertEqual(self.role(gates,'HEADQUARTERS')['completion_status'],'PRESERVE_UNKNOWN')
        self.assertEqual(self.role(gates,'OPERATION')['completion_status'],'PRESERVE_UNKNOWN')
        self.assertEqual(queue,[]); self.assertEqual(summary['spark_to_headquarters_promotions'],0); self.assertEqual(summary['spark_to_operation_promotions'],0)

    def test_dadata_spark_same_region_same_address_agree(self):
        addr='160000, Вологодская обл., г Вологда, ул Тестовая, д 1'
        d=self.dadata_bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(address=addr)}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',d,self.spark_bundle([self.spark(address=addr)]))
        _,gates,snapshot,queue,_,_=self.outputs(runtime,result)
        reg=self.role(gates,'REGISTRATION'); self.assertEqual(reg['completion_status'],'VERIFIED_PROVIDER_AGREEMENT')
        self.assertEqual(snapshot[0]['verification_scope'],'LEGAL_ADDRESS'); self.assertEqual(snapshot[0]['address_consistency_status'],'AGREED'); self.assertEqual(queue,[])

    def test_dadata_spark_same_region_different_address_reduces_to_region(self):
        d=self.dadata_bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(address='160000, Вологодская обл., г Вологда, ул А, д 1')}])
        sp=self.spark_bundle([self.spark(address='160000, Вологодская обл., г Вологда, ул Б, д 2')])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',d,sp)
        _,gates,snapshot,queue,findings,_=self.outputs(runtime,result)
        reg=self.role(gates,'REGISTRATION'); self.assertEqual(reg['completion_status'],'VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW')
        self.assertEqual(snapshot[0]['verification_scope'],'REGION'); self.assertEqual(snapshot[0]['normalized_address'],'')
        self.assertTrue(any(f['rule_id']=='VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW' for f in findings)); self.assertEqual(queue,[])

    def test_dadata_spark_region_conflict_is_manual(self):
        d=self.dadata_bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        sp=self.spark_bundle([self.spark(region='г. Санкт-Петербург',code='78',address='190000, г Санкт-Петербург, Невский пр-кт, д 1',lat='59.9',lon='30.3')])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',d,sp)
        _,gates,snapshot,queue,findings,summary=self.outputs(runtime,result)
        reg=self.role(gates,'REGISTRATION'); self.assertEqual(reg['completion_status'],'VERIFIED_PROVIDER_CONFLICT'); self.assertEqual(reg['verified_candidate_included'],'0')
        self.assertEqual(snapshot,[]); self.assertEqual(len(queue),1); self.assertEqual(queue[0]['required_action'],'MANUAL_ADJUDICATION')
        self.assertTrue(any(f['rule_id']=='VERIFIED_PROVIDER_REGION_CONFLICT' for f in findings)); self.assertEqual(summary['verified_provider_conflicts'],1)

    def test_spark_does_not_fill_hq_or_operation(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'
        runtime,result=self.run_case(body,spark=self.spark_bundle([self.spark()]))
        _,gates,snapshot,_,_,_=self.outputs(runtime,result)
        self.assertFalse(any(r['semantic_role']!='REGISTRATION' for r in snapshot))
        self.assertEqual(self.role(gates,'HEADQUARTERS')['accepted_spark_evidence_count'],'0')
        self.assertEqual(self.role(gates,'OPERATION')['accepted_spark_evidence_count'],'0')

    def test_unmatched_spark_inn_is_not_used(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([self.spark(inn='9999999999')]))
        evidence,gates,snapshot,queue,findings,_=self.outputs(runtime,result)
        self.assertEqual(evidence[0]['evidence_status'],'UNMATCHED'); self.assertEqual(snapshot,[])
        self.assertEqual(self.role(gates,'REGISTRATION')['completion_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertTrue(any(f['rule_id']=='SPARK_INN_NOT_IN_COMPANY_CANDIDATES' for f in findings))

    def test_duplicate_spark_rows_are_retained_but_not_double_counted(self):
        row=self.spark()
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([row,row]))
        evidence,gates,snapshot,_,_,_=self.outputs(runtime,result)
        self.assertEqual([r['evidence_status'] for r in evidence],['ACCEPTED','DUPLICATE_REDUNDANT'])
        self.assertEqual(self.role(gates,'REGISTRATION')['accepted_spark_evidence_count'],'1'); self.assertEqual(len(snapshot),1)

    def test_bad_extraction_status_goes_review(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([self.spark(status='error')]))
        evidence,gates,snapshot,queue,findings,_=self.outputs(runtime,result)
        self.assertEqual(evidence[0]['evidence_status'],'REVIEW'); self.assertEqual(snapshot,[])
        self.assertEqual(self.role(gates,'REGISTRATION')['completion_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertTrue(any(f['rule_id']=='SPARK_EXTRACTION_STATUS_NOT_ACCEPTED' for f in findings))

    def test_region_name_code_mismatch_goes_review(self):
        row=self.spark(region='Вологодская область',code='78')
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([row]))
        evidence,_,snapshot,_,findings,_=self.outputs(runtime,result)
        self.assertEqual(evidence[0]['evidence_status'],'REVIEW'); self.assertEqual(snapshot,[])
        self.assertTrue(any(f['rule_id']=='SPARK_REGION_NAME_CODE_MISMATCH' for f in findings))

    def test_partial_coordinates_do_not_create_role_or_block_region(self):
        row=self.spark(lat='59.0',lon='')
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([row]))
        evidence,gates,snapshot,_,findings,_=self.outputs(runtime,result)
        self.assertEqual(evidence[0]['evidence_status'],'ACCEPTED'); self.assertEqual(evidence[0]['coordinate_status'],'PARTIAL')
        self.assertEqual(self.role(gates,'REGISTRATION')['completion_status'],'VERIFIED_SPARK_ONLY'); self.assertEqual(len(snapshot),1)
        self.assertTrue(any(f['rule_id']=='SPARK_COORDINATE_PAIR_INVALID' for f in findings))

    def test_empty_spark_bundle_preserves_phase09_states(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        evidence,gates,snapshot,queue,_,_=self.outputs(runtime,result)
        self.assertEqual(evidence,[]); self.assertEqual(snapshot,[]); self.assertEqual(len(queue),1)
        self.assertEqual(self.role(gates,'REGISTRATION')['completion_status'],'MANUAL_VERIFICATION_REQUIRED')
        self.assertEqual(self.role(gates,'HEADQUARTERS')['completion_status'],'PRESERVE_UNKNOWN')

    def test_phase09_upstream_artifacts_immutable_on_append(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        run_id=result['phase10']['run_id']; p9=runtime/'runs'/run_id/'09_geo_candidate_gate_adjudication_shadow'/'attempt_001'/'outputs'
        paths=[p9/'geo_candidate_gate.csv',p9/'geo_candidate_snapshot.csv',p9/'geo_adjudication_queue.csv']
        before={p:file_sha256(p) for p in paths}
        append_phase10_shadow(run_id,runtime,self.ddl,policy_path=self.p10,region_reference_path=self.rref)
        self.assertEqual(before,{p:file_sha256(p) for p in paths})

    def test_policy_cannot_promote_spark_to_hq(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        bad=self.root/'bad.json'; obj=json.loads(self.p10.read_text(encoding='utf-8')); obj['spark_legal_address_supports_headquarters']=True; bad.write_text(json.dumps(obj),encoding='utf-8')
        with self.assertRaises(ValueError): append_phase10_shadow(result['phase10']['run_id'],runtime,self.ddl,policy_path=bad,region_reference_path=self.rref)

    def test_quality_gates_pass(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',spark=self.spark_bundle([self.spark()]))
        self.assertTrue(result['phase10']['quality_checks']); self.assertTrue(all(q['status']=='PASS' for q in result['phase10']['quality_checks']))
        names={q['check_name'] for q in result['phase10']['quality_checks']}
        for name in ['SPARK_LEGAL_ADDRESS_REGISTRATION_ONLY','VERIFIED_PROVIDER_CONFLICT_NOT_AUTO_SELECTED','UNAPPROVED_GEO_NOT_EXPOSED_TO_DESCRIPTION','BUDIBASE_WRITES_ZERO']:
            self.assertIn(name,names)


if __name__=='__main__': unittest.main()
