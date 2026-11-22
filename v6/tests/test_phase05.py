import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.company_resolution import compare_names, stable_company_candidate_id
from esg_pipeline.phase05 import append_phase05_shadow, run_phase05
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S = 'Агропродовольственный сектор'
I = 'Сельское хозяйство'
U = 'Птицеводство и яичное производство'
U2 = 'Животноводство'


def success_payload(inn='1234567890', name='ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "ТЕСТ"', legal='ACTIVE'):
    return {"suggestions": [{"value": name, "data": {"inn": inn, "name": {"full_with_opf": name}, "address": {"unrestricted_value": "Addr", "geo_lat": "1", "geo_lon": "2"}, "state": {"status": legal}, "okved": "01.47"}}]}


class Phase05Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        base = Path(__file__).resolve().parents[1]
        self.ddl = base / 'database' / 'registry.sql'
        self.sp = base / 'policies' / 'structural_policy_v1.json'
        self.tp = base / 'policies' / 'taxonomy_policy_v1.json'
        self.ref = base / 'references' / 'taxonomy_current_prod_20260930' / 'taxonomy_reference_v1.csv'
        self.dp = base / 'policies' / 'dadata_policy_v1.json'
        self.cp = base / 'policies' / 'company_resolution_policy_v1.json'

    def tearDown(self):
        self.tmp.cleanup()

    def inp(self, body):
        path = self.root / 'input.csv'
        path.write_text(HEADER + body, encoding='utf-8-sig')
        return path

    def bundle(self, objs):
        path = self.root / 'bundle.jsonl'
        path.write_text('\n'.join(json.dumps(obj, ensure_ascii=False) for obj in objs) + '\n', encoding='utf-8')
        return path

    def run_case(self, body, bundle=None):
        runtime = self.root / 'runtime'
        result = run_phase05(
            self.inp(body), runtime, self.ddl,
            structural_policy_path=self.sp,
            taxonomy_policy_path=self.tp,
            taxonomy_reference_path=self.ref,
            dadata_policy_path=self.dp,
            response_bundle_path=bundle,
            company_resolution_policy_path=self.cp,
        )
        return runtime, result

    def outputs(self, runtime, result):
        run_id = result['phase05']['run_id']
        base = runtime / 'runs' / run_id / '05_company_resolution_shadow' / 'attempt_001' / 'outputs'
        with (base / 'company_candidates.csv').open(encoding='utf-8-sig', newline='') as f:
            candidates = list(csv.DictReader(f))
        with (base / 'company_source_links.csv').open(encoding='utf-8-sig', newline='') as f:
            links = list(csv.DictReader(f))
        with (base / 'company_resolution_findings.csv').open(encoding='utf-8-sig', newline='') as f:
            findings = list(csv.DictReader(f))
        return candidates, links, findings

    def test_not_checked_creates_unverified_candidate_not_inactive(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        candidates, links, _ = self.outputs(runtime, result)
        self.assertEqual(len(candidates), 1)
        c = candidates[0]
        self.assertEqual(c['verification_status'], 'UNVERIFIED_NOT_CHECKED')
        self.assertEqual(c['resolution_outcome_shadow'], 'REVIEW')
        self.assertEqual(c['company_legal_status_dadata'], '')
        self.assertEqual(result['phase05']['run_status'], 'SUCCEEDED')
        self.assertEqual(len(links), 1)

    def test_success_matching_inn_verifies_candidate(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "SUCCESS", "payload": success_payload()}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', bundle)
        candidates, _, _ = self.outputs(runtime, result)
        c = candidates[0]
        self.assertEqual(c['verification_status'], 'VERIFIED_DADATA_INN')
        self.assertEqual(c['resolution_outcome_shadow'], 'PASS')
        self.assertEqual(c['preferred_name_source'], 'DADATA')
        self.assertEqual(c['preferred_name_verified'], '1')

    def test_liquidated_legal_status_does_not_change_identity_resolution(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "SUCCESS", "payload": success_payload(legal='LIQUIDATED')}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', bundle)
        candidates, _, _ = self.outputs(runtime, result)
        c = candidates[0]
        self.assertEqual(c['company_legal_status_dadata'], 'LIQUIDATED')
        self.assertEqual(c['verification_status'], 'VERIFIED_DADATA_INN')
        self.assertEqual(c['resolution_outcome_shadow'], 'PASS')

    def test_dadata_inn_mismatch_is_conflict_review(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "SUCCESS", "payload": success_payload('9999999999')}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', bundle)
        candidates, _, findings = self.outputs(runtime, result)
        self.assertEqual(candidates[0]['verification_status'], 'CONFLICT_DADATA_INN')
        self.assertEqual(candidates[0]['resolution_outcome_shadow'], 'REVIEW')
        self.assertTrue(any(f['rule_id'] == 'IDENTITY_DADATA_INN_MISMATCH' for f in findings))

    def test_not_found_preserves_company_candidate(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "NOT_FOUND", "payload": {"suggestions": []}}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', bundle)
        candidates, _, _ = self.outputs(runtime, result)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]['verification_status'], 'UNVERIFIED_NOT_FOUND')

    def test_provider_error_preserves_company_candidate(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "TRANSIENT_ERROR", "http_status": 503, "error": "x", "payload": {"suggestions": []}}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', bundle)
        candidates, _, _ = self.outputs(runtime, result)
        self.assertEqual(candidates[0]['verification_status'], 'UNVERIFIED_PROVIDER_ERROR')
        self.assertEqual(candidates[0]['resolution_outcome_shadow'], 'REVIEW')

    def test_multi_label_same_inn_one_company_two_links(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "SUCCESS", "payload": success_payload()}])
        body = (
            f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'
            f'{S},{I},{U2},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src2\n'
        )
        runtime, result = self.run_case(body, bundle)
        candidates, links, _ = self.outputs(runtime, result)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(links), 2)
        self.assertEqual(candidates[0]['multi_label'], '1')
        self.assertEqual(candidates[0]['taxonomy_assignment_count'], '2')
        self.assertEqual(links[0]['company_candidate_id'], links[1]['company_candidate_id'])

    def test_same_name_different_inn_never_merge(self):
        body = (
            f'{S},{I},{U},Same,ООО «Same»,1234567890,Вологодская область,,,D,,src\n'
            f'{S},{I},{U},Same,ООО «Same»,1234567891,Вологодская область,,,D,,src2\n'
        )
        runtime, result = self.run_case(body)
        candidates, links, _ = self.outputs(runtime, result)
        self.assertEqual(len(candidates), 2)
        self.assertNotEqual(links[0]['company_candidate_id'], links[1]['company_candidate_id'])

    def test_source_name_variants_same_inn_are_preserved_for_review(self):
        bundle = self.bundle([{"inn": "1234567890", "provider_status": "SUCCESS", "payload": success_payload()}])
        body = (
            f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'
            f'{S},{I},{U2},Other,ООО «Другое имя»,1234567890,Вологодская область,,,D,,src2\n'
        )
        runtime, result = self.run_case(body, bundle)
        candidates, _, findings = self.outputs(runtime, result)
        self.assertEqual(candidates[0]['resolution_outcome_shadow'], 'REVIEW')
        self.assertTrue(any(f['rule_id'] == 'IDENTITY_SOURCE_NAME_VARIANTS' for f in findings))

    def test_opf_and_word_order_normalization_does_not_create_false_name_conflict(self):
        dadata_name = 'АКЦИОНЕРНОЕ ОБЩЕСТВО "ЦЕНТР СУДОРЕМОНТА "ЗВЕЗДОЧКА"'
        self.assertEqual(compare_names('АО ЗВЕЗДОЧКА «Центр Судоремонта»', dadata_name), 'SAME_CORE_TOKENS_DIFFERENT_ORDER')

    def test_company_id_is_stable_and_taxonomy_independent(self):
        expected = stable_company_candidate_id('INN', '1234567890')
        runtime1, result1 = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        candidates1, _, _ = self.outputs(runtime1, result1)
        # direct identity contract verifies taxonomy is not part of ID construction
        self.assertEqual(candidates1[0]['company_candidate_id'], expected)
        self.assertEqual(expected, stable_company_candidate_id('INN', '1234567890'))

    def test_invalid_inn_gets_no_company_candidate(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,bad,Вологодская область,,,D,,src\n')
        candidates, links, findings = self.outputs(runtime, result)
        self.assertEqual(len(candidates), 0)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]['verification_status'], 'INVALID_IDENTIFIER')
        self.assertEqual(links[0]['company_candidate_id'], '')
        self.assertTrue(any(f['rule_id'] == 'IDENTITY_INVALID_INN' for f in findings))
        self.assertEqual(result['phase05']['run_status'], 'SUCCEEDED')

    def test_upstream_artifact_is_immutable_on_append(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        run_id = result['phase05']['run_id']
        upstream = runtime / 'runs' / run_id / '04_dadata_evidence_shadow' / 'attempt_001' / 'outputs' / 'dadata_evidence.csv'
        before = file_sha256(upstream)
        append_phase05_shadow(run_id, runtime, self.ddl, policy_path=self.cp)
        self.assertEqual(before, file_sha256(upstream))


if __name__ == '__main__':
    unittest.main()
