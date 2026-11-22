from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_normalization import RegionReference, normalize_geo_evidence, stable_location_candidate_id
from esg_pipeline.phase07 import run_phase07, append_phase07_shadow
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'; U2='Животноводство'


def success_payload(inn='1234567890', address='160000, Вологодская обл., г Вологда, ул Тестовая, д 1', lat='59.0', lon='39.0'):
    return {"suggestions":[{"value":"ООО Тест","data":{"inn":inn,"name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":lat,"geo_lon":lon},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}


class Phase07Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        base=Path(__file__).resolve().parents[1]
        self.ddl=base/'database'/'registry.sql'
        self.sp=base/'policies'/'structural_policy_v1.json'; self.tp=base/'policies'/'taxonomy_policy_v1.json'
        self.tref=base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
        self.dp=base/'policies'/'dadata_policy_v1.json'; self.cp=base/'policies'/'company_resolution_policy_v1.json'
        self.gp=base/'policies'/'geo_evidence_policy_v1.json'; self.gnp=base/'policies'/'geo_location_normalization_policy_v1.json'
        self.rref=base/'references'/'regions_current_20260930'/'regions_reference_v1.csv'
        self.ref=RegionReference.load(self.rref)

    def tearDown(self): self.tmp.cleanup()

    def inp(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); return p

    def bundle(self, objs):
        p=self.root/'bundle.jsonl'; p.write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in objs)+'\n',encoding='utf-8'); return p

    def run_case(self, body, bundle=None):
        runtime=self.root/'runtime'
        result=run_phase07(self.inp(body),runtime,self.ddl,structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.tref,dadata_policy_path=self.dp,response_bundle_path=bundle,company_resolution_policy_path=self.cp,geo_evidence_policy_path=self.gp,geo_normalization_policy_path=self.gnp,region_reference_path=self.rref)
        return runtime,result

    def outputs(self,runtime,result):
        run_id=result['phase07']['run_id']; base=runtime/'runs'/run_id/'07_geo_location_normalization_shadow'/'attempt_001'/'outputs'
        def read(name):
            with (base/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
        return read('locations_candidate.csv'),read('location_evidence_links.csv'),read('geo_normalization_findings.csv'),json.loads((base/'geo_normalization_summary.json').read_text(encoding='utf-8'))

    def test_current_reference_canonicalizes_federal_city(self):
        m=self.ref.exact('Санкт-Петербург')
        self.assertIsNotNone(m); self.assertEqual(m.region_name,'г. Санкт-Петербург'); self.assertEqual(m.region_code,'78')
        self.assertEqual(self.ref.exact('г. Санкт-Петербург').region_name,'г. Санкт-Петербург')

    def test_source_region_normalizes_without_final_role_fact(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская обл.,,,D,,src\n')
        candidates,links,findings,_=self.outputs(runtime,result)
        self.assertEqual(len(candidates),1); self.assertEqual(candidates[0]['normalized_region'],'Вологодская область')
        self.assertEqual(links[0]['evidence_role_claim'],'REGISTRATION')
        self.assertFalse(any('role' in k.lower() for k in candidates[0]))
        self.assertFalse(any(f['severity']=='FAIL' for f in findings))

    def test_same_three_roles_dedupe_location_but_keep_three_evidence_links(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,Вологодская область,Вологодская область,D,,src\n'
        runtime,result=self.run_case(body); candidates,links,_,_=self.outputs(runtime,result)
        self.assertEqual(len(candidates),1); self.assertEqual(len(links),3)
        self.assertEqual({l['evidence_role_claim'] for l in links},{'REGISTRATION','HEADQUARTERS','OPERATION'})

    def test_operation_comma_split_only_when_every_token_is_known(self):
        body=f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,"Ленинградская область, г. Санкт-Петербург",D,,src\n'
        runtime,result=self.run_case(body); candidates,links,findings,_=self.outputs(runtime,result)
        regs={c['normalized_region'] for c in candidates if c['candidate_type']=='REGION'}
        self.assertEqual(regs,{'Вологодская область','Ленинградская область','г. Санкт-Петербург'})
        op_links=[l for l in links if l['evidence_role_claim']=='OPERATION']; self.assertEqual(len(op_links),2)
        self.assertTrue(any(f['rule_id']=='GEO_OPERATION_MULTI_VALUE_SPLIT' for f in findings))

    def test_operation_mixed_comma_text_is_not_partially_guessed(self):
        row={'geo_evidence_id':'G1','company_candidate_id':'C1','source_record_id':'S1','provider':'SOURCE_RECORD','evidence_type':'SOURCE_REGION_CLAIM','semantic_role_claim':'OPERATION','raw_region_text':'Ленинградская область, Всеволожский район'}
        policy=json.loads(self.gnp.read_text(encoding='utf-8'))
        candidates,links,findings=normalize_geo_evidence([row],self.ref,policy)
        self.assertEqual(len(candidates),1); self.assertEqual(candidates[0]['normalization_status'],'UNRECOGNIZED_REGION')
        self.assertEqual(links[0]['segment_raw_value'],'Ленинградская область, Всеволожский район')
        self.assertTrue(any(f['rule_id']=='GEO_REGION_UNRECOGNIZED' for f in findings))

    def test_dadata_address_and_valid_coordinates_form_one_address_candidate(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload()}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        candidates,links,_,_=self.outputs(runtime,result)
        addr=[c for c in candidates if c['candidate_type']=='LEGAL_ADDRESS']; self.assertEqual(len(addr),1)
        self.assertEqual(addr[0]['normalized_region'],'Вологодская область'); self.assertEqual(addr[0]['coordinate_status'],'VALID')
        self.assertEqual(addr[0]['coordinate_provider'],'DADATA'); self.assertEqual(addr[0]['latitude'],'59'); self.assertEqual(addr[0]['longitude'],'39')
        self.assertEqual(len([l for l in links if l['location_candidate_id']==addr[0]['location_candidate_id']]),2)

    def test_partial_coordinates_are_not_attached(self):
        b=self.bundle([{'inn':'1234567890','provider_status':'SUCCESS','payload':success_payload(lon='')}])
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',b)
        candidates,_,findings,_=self.outputs(runtime,result); addr=[c for c in candidates if c['candidate_type']=='LEGAL_ADDRESS'][0]
        self.assertEqual(addr['coordinate_status'],'PARTIAL'); self.assertEqual(addr['latitude'],''); self.assertEqual(addr['longitude'],'')
        self.assertTrue(any(f['rule_id']=='GEO_PARTIAL_COORDINATE_PAIR' for f in findings))

    def test_ambiguous_address_does_not_choose_region(self):
        evidence=[{'geo_evidence_id':'D1','company_candidate_id':'C1','provider':'DADATA','evidence_type':'DADATA_LEGAL_ADDRESS','address_text':'г. Санкт-Петербург, Ленинградская область, тестовый адрес','dadata_response_id':'R1'}]
        policy=json.loads(self.gnp.read_text(encoding='utf-8'))
        candidates,_,findings=normalize_geo_evidence(evidence,self.ref,policy)
        self.assertEqual(candidates[0]['normalization_status'],'ADDRESS_REGION_AMBIGUOUS'); self.assertEqual(candidates[0]['normalized_region'],'')
        self.assertTrue(any(f['rule_id']=='GEO_ADDRESS_REGION_AMBIGUOUS' for f in findings))

    def test_coordinates_without_address_do_not_create_location_candidate(self):
        evidence=[{'geo_evidence_id':'D2','company_candidate_id':'C1','provider':'DADATA','evidence_type':'DADATA_LEGAL_ADDRESS_COORDINATES','latitude':'59','longitude':'39','dadata_response_id':'R1'}]
        policy=json.loads(self.gnp.read_text(encoding='utf-8'))
        candidates,links,findings=normalize_geo_evidence(evidence,self.ref,policy)
        self.assertEqual(candidates,[]); self.assertEqual(links,[])
        self.assertTrue(any(f['rule_id']=='GEO_COORDINATES_WITHOUT_ADDRESS_CANDIDATE' for f in findings))

    def test_multilabel_same_company_dedupes_region_candidate_and_preserves_links(self):
        body=(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'+f'{S},{I},{U2},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src2\n')
        runtime,result=self.run_case(body); candidates,links,_,_=self.outputs(runtime,result)
        regions=[c for c in candidates if c['candidate_type']=='REGION']; self.assertEqual(len(regions),1)
        self.assertEqual(len([l for l in links if l['location_candidate_id']==regions[0]['location_candidate_id']]),2)

    def test_no_inn_inference_when_all_source_geo_missing(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,7812345678,,,,D,,src\n')
        candidates,_,_,summary=self.outputs(runtime,result)
        self.assertEqual(candidates,[]); self.assertEqual(summary['forbidden_inference_counts']['region_from_inn'],0)

    def test_location_candidate_id_is_stable(self):
        self.assertEqual(stable_location_candidate_id('C','REGION','35'),stable_location_candidate_id('C','REGION','35'))

    def test_upstream_phase06_artifact_immutable_on_append(self):
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        run_id=result['phase07']['run_id']; upstream=runtime/'runs'/run_id/'06_geo_evidence_shadow'/'attempt_001'/'outputs'/'geo_evidence.csv'
        before=file_sha256(upstream); append_phase07_shadow(run_id,runtime,self.ddl,policy_path=self.gnp,region_reference_path=self.rref); self.assertEqual(before,file_sha256(upstream))

    def test_policy_cannot_enable_fuzzy_or_role_inference(self):
        bad=self.root/'bad.json'; obj=json.loads(self.gnp.read_text(encoding='utf-8')); obj['fuzzy_matching']=True; bad.write_text(json.dumps(obj),encoding='utf-8')
        runtime,result=self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        with self.assertRaises(ValueError): append_phase07_shadow(result['phase07']['run_id'],runtime,self.ddl,policy_path=bad,region_reference_path=self.rref)


if __name__=='__main__': unittest.main()
