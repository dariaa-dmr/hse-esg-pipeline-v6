from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_semantics import resolve_geo_semantics
from esg_pipeline.phase08 import append_phase08_shadow, run_phase08
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'; U2='Животноводство'


def success_payload(inn='1234567890', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', lat='59.0', lon='39.0'):
    return {"suggestions":[{"value":"ООО Тест","data":{"inn":inn,"name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":lat,"geo_lon":lon},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}


class Phase08Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        base=Path(__file__).resolve().parents[1]
        self.ddl=base/'database'/'registry.sql'
        self.sp=base/'policies'/'structural_policy_v1.json'; self.tp=base/'policies'/'taxonomy_policy_v1.json'
        self.tref=base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
        self.dp=base/'policies'/'dadata_policy_v1.json'; self.cp=base/'policies'/'company_resolution_policy_v1.json'
        self.gp=base/'policies'/'geo_evidence_policy_v1.json'; self.gnp=base/'policies'/'geo_location_normalization_policy_v1.json'
        self.rref=base/'references'/'regions_current_20260930'/'regions_reference_v1.csv'
        self.gsp=base/'policies'/'geo_semantic_resolution_policy_v1.json'

    def tearDown(self): self.tmp.cleanup()

    def inp(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); return p

    def bundle(self, objs):
        p=self.root/'bundle.jsonl'; p.write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in objs)+'\n',encoding='utf-8'); return p

    def run_case(self, body, bundle=None):
        runtime=self.root/'runtime'
        result=run_phase08(
            self.inp(body),runtime,self.ddl,
            structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.tref,
            dadata_policy_path=self.dp,response_bundle_path=bundle,company_resolution_policy_path=self.cp,
            geo_evidence_policy_path=self.gp,geo_normalization_policy_path=self.gnp,region_reference_path=self.rref,
            geo_semantic_policy_path=self.gsp,
        )
        return runtime,result

    def outputs(self,runtime,result):
        run_id=result['phase08']['run_id']; base=runtime/'runs'/run_id/'08_geo_semantic_resolution_shadow'/'attempt_001'/'outputs'
        def read(name):
            with (base/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        return read('company_location_fact_candidates.csv'),read('company_geo_role_resolution.csv'),read('geo_semantic_findings.csv'),json.loads((base/'geo_semantic_summary.json').read_text(encoding='utf-8'))

    def role(self,resolutions,role):
        return next(r for r in resolutions if r['semantic_role']==role)

    def test_missing_hq_and_operation_are_unknown(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        facts,res,_,_=self.outputs(runtime,result)
        self.assertEqual(self.role(res,'REGISTRATION')['resolution_status'],'RESOLVED')
        self.assertEqual(self.role(res,'HEADQUARTERS')['resolution_status'],'UNKNOWN')
        self.assertEqual(self.role(res,'OPERATION')['resolution_status'],'UNKNOWN')
        self.assertFalse(any(f['semantic_role'] in {'HEADQUARTERS','OPERATION'} for f in facts))

    def test_dadata_legal_address_supports_registration_only(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,,,,D,,src\n',b)
        facts,res,_,_=self.outputs(runtime,result)
        reg=[f for f in facts if f['semantic_role']=='REGISTRATION']
        self.assertEqual(len(reg),1); self.assertEqual(reg[0]['location_candidate_type'],'LEGAL_ADDRESS')
        self.assertEqual(reg[0]['support_rule'],'DADATA_LEGAL_ADDRESS_DIRECT')
        self.assertEqual(self.role(res,'REGISTRATION')['resolution_status'],'RESOLVED')
        self.assertEqual(self.role(res,'HEADQUARTERS')['resolution_status'],'UNKNOWN')
        self.assertEqual(self.role(res,'OPERATION')['resolution_status'],'UNKNOWN')

    def test_registration_source_and_dadata_same_region_are_consistent(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        facts,res,_,_=self.outputs(runtime,result)
        rr=self.role(res,'REGISTRATION')
        self.assertEqual(rr['resolution_status'],'RESOLVED'); self.assertEqual(rr['logical_location_count'],'1')
        self.assertEqual(rr['resolution_reason'],'SOURCE_REGION_AND_DADATA_LEGAL_ADDRESS_CONSISTENT')
        self.assertEqual(len([f for f in facts if f['semantic_role']=='REGISTRATION']),2)

    def test_registration_source_and_dadata_region_conflict(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(address='190000, г. Санкт-Петербург, Невский пр-кт, д 1',lat='59.9',lon='30.3')}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        _,res,findings,_=self.outputs(runtime,result)
        rr=self.role(res,'REGISTRATION')
        self.assertEqual(rr['resolution_status'],'CONFLICT')
        self.assertTrue(any(f['rule_id']=='GEO_REGISTRATION_CONFLICT' for f in findings))

    def test_multiple_distinct_headquarters_claims_are_conflict(self):
        body=(
            f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,Вологодская область,,D,,src1\n'
            f'{S},{I},{U2},Test,ООО «Тест»,1234567890,Вологодская область,Ленинградская область,,D,,src2\n'
        )
        runtime,result=self.run_case(body)
        _,res,findings,_=self.outputs(runtime,result)
        self.assertEqual(self.role(res,'HEADQUARTERS')['resolution_status'],'CONFLICT')
        self.assertTrue(any(f['rule_id']=='GEO_HEADQUARTERS_CONFLICT' for f in findings))

    def test_multiple_operation_locations_are_resolved_not_conflict(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,"Ленинградская область, г. Санкт-Петербург",D,,src\n'
        runtime,result=self.run_case(body)
        facts,res,_,_=self.outputs(runtime,result)
        op=self.role(res,'OPERATION')
        self.assertEqual(op['resolution_status'],'RESOLVED'); self.assertEqual(op['logical_location_count'],'2')
        self.assertEqual(len([f for f in facts if f['semantic_role']=='OPERATION']),2)

    def test_same_location_all_roles_requires_independent_support(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,Вологодская область,Вологодская область,D,,src\n'
        runtime,result=self.run_case(body)
        facts,res,findings,_=self.outputs(runtime,result)
        self.assertEqual({r['resolution_status'] for r in res},{'RESOLVED'})
        self.assertEqual({f['semantic_role'] for f in facts},{'REGISTRATION','HEADQUARTERS','OPERATION'})
        self.assertTrue(any(f['rule_id']=='GEO_ROLES_SHARE_LOCATION_INDEPENDENTLY_SUPPORTED' for f in findings))

    def test_unresolved_operation_is_review_not_fallback(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,Ленинградская область / неизвестная площадка,D,,src\n'
        runtime,result=self.run_case(body)
        _,res,findings,_=self.outputs(runtime,result)
        op=self.role(res,'OPERATION')
        self.assertEqual(op['resolution_status'],'REVIEW'); self.assertEqual(op['logical_location_count'],'0')
        self.assertTrue(any(f['rule_id']=='GEO_ROLE_EVIDENCE_UNRESOLVED' for f in findings))

    def test_multilabel_same_company_dedupes_fact_candidate_support(self):
        body=(
            f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src1\n'
            f'{S},{I},{U2},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src2\n'
        )
        runtime,result=self.run_case(body)
        facts,res,_,_=self.outputs(runtime,result)
        reg=[f for f in facts if f['semantic_role']=='REGISTRATION']
        self.assertEqual(len(reg),1); self.assertEqual(reg[0]['support_count'],'2')
        self.assertEqual(self.role(res,'REGISTRATION')['fact_candidate_count'],'1')

    def test_coordinates_alone_never_create_role(self):
        companies=[{'company_candidate_id':'C1'}]
        locations=[{'location_candidate_id':'L1','company_candidate_id':'C1','candidate_type':'LEGAL_ADDRESS','precision':'ADDRESS','normalized_region':'Вологодская область','normalized_address':'x','normalization_status':'NORMALIZED','coordinate_status':'VALID'}]
        links=[{'location_candidate_id':'L1','company_candidate_id':'C1','geo_evidence_id':'E1','provider':'DADATA','evidence_type':'DADATA_LEGAL_ADDRESS_COORDINATES','evidence_role_claim':'','relationship_type':'COORDINATES_FOR_LEGAL_ADDRESS'}]
        policy=json.loads(self.gsp.read_text(encoding='utf-8'))
        facts,res,findings=resolve_geo_semantics(companies,locations,links,policy)
        self.assertEqual(facts,[]); self.assertEqual(next(r for r in res if r['semantic_role']=='REGISTRATION')['resolution_status'],'UNKNOWN')
        self.assertEqual(findings,[])

    def test_phase07_upstream_artifacts_immutable_on_append(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        run_id=result['phase08']['run_id']; base=runtime/'runs'/run_id/'07_geo_location_normalization_shadow'/'attempt_001'/'outputs'
        paths=[base/'locations_candidate.csv',base/'location_evidence_links.csv']
        before={p:file_sha256(p) for p in paths}
        append_phase08_shadow(run_id,runtime,self.ddl,policy_path=self.gsp)
        self.assertEqual(before,{p:file_sha256(p) for p in paths})

    def test_policy_cannot_enable_legacy_fallback(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        bad=self.root/'bad.json'; obj=json.loads(self.gsp.read_text(encoding='utf-8')); obj['infer_headquarters_from_registration']=True; bad.write_text(json.dumps(obj),encoding='utf-8')
        with self.assertRaises(ValueError): append_phase08_shadow(result['phase08']['run_id'],runtime,self.ddl,policy_path=bad)


if __name__=='__main__': unittest.main()
