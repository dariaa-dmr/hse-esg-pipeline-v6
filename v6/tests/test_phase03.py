import csv, tempfile, unittest
from pathlib import Path
from esg_pipeline.phase03 import run_phase03, append_phase03_shadow
from esg_pipeline.util import file_sha256

HEADER='Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'; U2='Животноводство'
class Phase03Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        base=Path(__file__).resolve().parents[1]
        self.ddl=base/'database'/'registry.sql'; self.sp=base/'policies'/'structural_policy_v1.json'; self.tp=base/'policies'/'taxonomy_policy_v1.json'; self.ref=base/'references'/'taxonomy_current_prod_20260930'/'taxonomy_reference_v1.csv'
    def tearDown(self): self.tmp.cleanup()
    def _run_case(self, body):
        p=self.root/'input.csv'; p.write_text(HEADER+body,encoding='utf-8-sig'); rt=self.root/'runtime'
        return rt,run_phase03(p,rt,self.ddl,structural_policy_path=self.sp,taxonomy_policy_path=self.tp,reference_path=self.ref)
    def findings(self,rt,res):
        rid=res['phase03']['run_id']; p=rt/'runs'/rid/'03_taxonomy_validation_shadow'/'attempt_001'/'outputs'/'taxonomy_findings.csv'
        with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
    def test_exact_valid_taxonomy_passes(self):
        rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        self.assertEqual(r['phase03']['taxonomy']['shadow_outcomes'],{'PASS':1,'REVIEW':0,'FAIL':0}); self.assertEqual(r['phase03']['run_status'],'SUCCEEDED')
    def test_unknown_subindustry_is_shadow_fail_non_gating(self):
        rt,r=self._run_case(f'{S},{I},Несуществующая подотрасль,C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        self.assertEqual(r['phase03']['taxonomy']['shadow_outcomes']['FAIL'],1); self.assertEqual(r['phase03']['run_status'],'SUCCEEDED')
        self.assertIn('SUBINDUSTRY_UNKNOWN',{x['rule_id'] for x in self.findings(rt,r)})
    def test_hierarchy_mismatch_is_shadow_fail(self):
        rt,r=self._run_case(f'Инфраструктура,{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        rules={x['rule_id'] for x in self.findings(rt,r)}; self.assertIn('INDUSTRY_SECTOR_MISMATCH',rules); self.assertIn('SUBINDUSTRY_SECTOR_MISMATCH',rules)
    def test_normalized_equivalent_is_review_not_autocorrect(self):
        rt,r=self._run_case(f'  АГРОПРОДОВОЛЬСТВЕННЫЙ СЕКТОР  ,{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        self.assertEqual(r['phase03']['taxonomy']['shadow_outcomes']['REVIEW'],1); fs=self.findings(rt,r); self.assertIn('SECTOR_NONCANONICAL_FORMATTING',{x['rule_id'] for x in fs}); self.assertEqual(fs[0]['canonical_value'],S)
    def test_multi_label_same_inn_is_allowed(self):
        body=(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n'+f'{S},{I},{U2},C,ООО C,1234567890,Вологодская область,,,D,,src\n')
        rt,r=self._run_case(body); self.assertEqual(r['phase03']['taxonomy']['shadow_outcomes']['PASS'],2); self.assertEqual(r['phase03']['taxonomy']['observed_inn_with_multiple_subindustries'],1); self.assertFalse(r['phase03']['taxonomy']['multi_label_is_error'])
    def test_reference_integrity_is_confirmed(self):
        rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n'); ri=r['phase03']['taxonomy']['reference_integrity']; self.assertEqual((ri['sectors'],ri['industries'],ri['subindustries']),(5,23,105)); self.assertEqual(ri['subindustries_with_not_one_parent'],0)
    def test_append_does_not_modify_upstream_assessment(self):
        rt,r=self._run_case(f'{S},{I},{U},C,ООО C,1234567890,Вологодская область,,,D,,src\n'); rid=r['phase03']['run_id']; p=rt/'runs'/rid/'02_structural_validation_shadow'/'attempt_001'/'outputs'/'structural_shadow_assessment.csv'; h=file_sha256(p); append_phase03_shadow(rid,rt,self.ddl,policy_path=self.tp,reference_path=self.ref); self.assertEqual(h,file_sha256(p))
if __name__=='__main__':unittest.main()
