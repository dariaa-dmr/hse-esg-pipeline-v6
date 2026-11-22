import csv, json, tempfile, unittest
from pathlib import Path
from esg_pipeline.dadata_evidence import parse_dadata_payload, infer_provider_status, load_response_bundle
from esg_pipeline.phase04 import run_phase04, append_phase04_shadow
from esg_pipeline.util import file_sha256

HEADER='Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'; U2='Животноводство'

def success_payload(inn='1234567890', legal='ACTIVE'):
    return {"suggestions":[{"value":"ООО Test","data":{"inn":inn,"name":{"full_with_opf":"ООО Test"},"address":{"unrestricted_value":"Addr","geo_lat":"1","geo_lon":"2"},"state":{"status":legal},"okved":"01.47"}}]}

class Phase04Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); base=Path(__file__).resolve().parents[1]
        self.ddl=base/'database'/'registry.sql'; self.sp=base/'policies'/'structural_policy_v1.json'; self.tp=base/'policies'/'taxonomy_policy_v1.json'; self.ref=base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'; self.dp=base/'policies'/'dadata_policy_v1.json'
    def tearDown(self): self.tmp.cleanup()
    def inp(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); return p
    def bundle(self, objs):
        p=self.root/'bundle.jsonl'; p.write_text('\n'.join(json.dumps(x,ensure_ascii=False) for x in objs)+'\n',encoding='utf-8'); return p
    def _run_case(self,body,bundle=None):
        rt=self.root/'runtime'; r=run_phase04(self.inp(body),rt,self.ddl,structural_policy_path=self.sp,taxonomy_policy_path=self.tp,taxonomy_reference_path=self.ref,dadata_policy_path=self.dp,response_bundle_path=bundle); return rt,r
    def evidence(self,rt,r):
        rid=r['phase04']['run_id']; p=rt/'runs'/rid/'04_dadata_evidence_shadow'/'attempt_001'/'outputs'/'dadata_evidence.csv'
        with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
    def test_no_bundle_means_not_checked_not_inactive(self):
        rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        e=self.evidence(rt,r)[0]; self.assertEqual(e['provider_status'],'NOT_CHECKED'); self.assertEqual(e['company_legal_status_dadata'],''); self.assertEqual(e['dadata_outcome_shadow'],'REVIEW'); self.assertEqual(r['phase04']['run_status'],'SUCCEEDED')
    def test_success_keeps_provider_and_legal_status_separate(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload()}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); e=self.evidence(rt,r)[0]
        self.assertEqual((e['provider_status'],e['company_legal_status_dadata']),('SUCCESS','ACTIVE')); self.assertEqual(e['dadata_outcome_shadow'],'PASS')
    def test_not_found_is_not_legal_inactive(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"NOT_FOUND","payload":{"suggestions":[]}}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); e=self.evidence(rt,r)[0]
        self.assertEqual(e['provider_status'],'NOT_FOUND'); self.assertEqual(e['company_legal_status_dadata'],''); self.assertNotEqual(e['company_legal_status_dadata'],'LIQUIDATED')
    def test_transient_error_has_no_company_status(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"TRANSIENT_ERROR","http_status":503,"error":"x","payload":{"suggestions":[]}}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); e=self.evidence(rt,r)[0]
        self.assertEqual(e['provider_status'],'TRANSIENT_ERROR'); self.assertEqual(e['company_legal_status_dadata'],''); self.assertEqual(e['dadata_outcome_shadow'],'REVIEW')
    def test_permanent_error_has_no_company_status(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"PERMANENT_ERROR","http_status":403,"error":"x","payload":{"suggestions":[]}}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); e=self.evidence(rt,r)[0]
        self.assertEqual(e['provider_status'],'PERMANENT_ERROR'); self.assertEqual(e['company_legal_status_dadata'],'')
    def test_inn_mismatch_is_review(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload('9999999999')}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); e=self.evidence(rt,r)[0]
        self.assertIn('DADATA_INN_MISMATCH',e['dadata_rule_ids']); self.assertEqual(e['dadata_outcome_shadow'],'REVIEW')
    def test_multi_label_same_inn_reuses_one_response(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload()}]); body=f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n{S},{I},{U2},C,ООО C,1234567890,Вологодская область,,,D,,src2\n'; rt,r=self._run_case(body,b)
        es=self.evidence(rt,r); self.assertEqual(len(es),2); self.assertEqual(es[0]['dadata_response_id'],es[1]['dadata_response_id']); self.assertEqual(r['phase04']['dadata']['materialized_response_records'],1)
    def test_upstream_immutable(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload()}]); rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n',b); rid=r['phase04']['run_id']; p=rt/'runs'/rid/'03_taxonomy_validation_shadow'/'attempt_001'/'outputs'/'taxonomy_shadow_assessment.csv'; h=file_sha256(p); append_phase04_shadow(rid,rt,self.ddl,policy_path=self.dp,response_bundle_path=b); self.assertEqual(h,file_sha256(p))
    def test_legacy_parse_fields_match_contract(self):
        p=success_payload(); x=parse_dadata_payload(p); self.assertEqual(x,{"INN_dadata":"1234567890","CompanyName_dadata":"ООО Test","Address_dadata":"Addr","lat_dadata":"1","lon_dadata":"2","status_dadata":"ACTIVE","OKVED_dadata":"01.47"})

    def test_inconsistent_bundle_status_is_rejected(self):
        b=self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":{"suggestions":[]}}])
        with self.assertRaises(ValueError): load_response_bundle(b)
    def test_status_inference(self):
        self.assertEqual(infer_provider_status({"inn":"1234567890","payload":success_payload()}),'SUCCESS'); self.assertEqual(infer_provider_status({"inn":"1234567890","payload":{"suggestions":[]}}),'NOT_FOUND'); self.assertEqual(infer_provider_status({"inn":"1234567890","http_status":503,"payload":{}}),'TRANSIENT_ERROR'); self.assertEqual(infer_provider_status({"inn":"1234567890","http_status":403,"payload":{}}),'PERMANENT_ERROR')
if __name__=='__main__': unittest.main()
