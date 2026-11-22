import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.phase02 import run_phase02, append_phase02_shadow
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'


class Phase02Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ddl = Path(__file__).resolve().parents[1] / 'database' / 'registry.sql'
        self.policy = Path(__file__).resolve().parents[1] / 'policies' / 'structural_policy_v1.json'

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, text: str):
        inp = self.root / 'input.csv'
        inp.write_text(text, encoding='utf-8-sig')
        runtime = self.root / 'runtime'
        result = run_phase02(inp, runtime, self.ddl, policy_path=self.policy)
        return runtime, result

    def _assessments(self, runtime, result):
        run_id = result['phase02']['run_id']
        path = runtime/'runs'/run_id/'02_structural_validation_shadow'/'attempt_001'/'outputs'/'structural_shadow_assessment.csv'
        with path.open(encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))

    def _findings(self, runtime, result):
        run_id = result['phase02']['run_id']
        path = runtime/'runs'/run_id/'02_structural_validation_shadow'/'attempt_001'/'outputs'/'structural_findings.csv'
        with path.open(encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))

    def test_clean_row_stays_shadow_pass_and_run_status_unchanged(self):
        text = HEADER + 'S,I,A,C,OOO C,1234567890,R,,,D,https://example.org,official site\n'
        runtime, result = self._run(text)
        self.assertEqual(result['phase01']['run_status'], 'SUCCEEDED')
        self.assertEqual(result['phase02']['run_status'], 'SUCCEEDED')
        self.assertEqual(result['phase02']['structural']['shadow_outcomes'], {'PASS': 1, 'REVIEW': 0, 'FAIL': 0})
        self.assertEqual(self._assessments(runtime, result)[0]['structural_outcome_shadow'], 'PASS')

    def test_invalid_inn_is_shadow_fail_but_does_not_gate_run(self):
        text = HEADER + 'S,I,A,C,OOO C,12345,R,,,D,,official site\n'
        runtime, result = self._run(text)
        self.assertEqual(result['phase01']['parsing']['pass_rows'], 1)
        self.assertEqual(result['phase02']['structural']['shadow_outcomes']['FAIL'], 1)
        self.assertEqual(result['phase02']['run_status'], 'SUCCEEDED')
        rules = {r['rule_id'] for r in self._findings(runtime, result)}
        self.assertIn('INN_INVALID_LEXICAL_FORM', rules)

    def test_missing_hq_and_operation_are_not_findings(self):
        text = HEADER + 'S,I,A,C,OOO C,1234567890,R,,,D,,official site\n'
        runtime, result = self._run(text)
        fields = {r['field'] for r in self._findings(runtime, result)}
        self.assertNotIn('RegionHeadOffice', fields)
        self.assertNotIn('RegionOperation', fields)

    def test_markdown_csv_spill_in_source_is_shadow_review(self):
        text = HEADER + 'S,I,A,C,OOO C,1234567890,R,R,R,D,https://example.org,"official(https://example.org/%22,%22official) site"\n'
        runtime, result = self._run(text)
        self.assertEqual(result['phase02']['structural']['shadow_outcomes']['REVIEW'], 1)
        rules = {r['rule_id'] for r in self._findings(runtime, result)}
        self.assertIn('SOURCE_POSSIBLE_MARKDOWN_CSV_CONTAMINATION', rules)

    def test_duplicate_inn_different_taxonomy_is_not_deduplicated_or_flagged_as_duplicate(self):
        text = HEADER + (
            'S,I,A,C,OOO C,1234567890,R,,,D,,src\n'
            'S,I,B,C,OOO C,1234567890,R,,,D,,src\n'
        )
        runtime, result = self._run(text)
        self.assertEqual(result['phase02']['structural']['records'], 2)
        self.assertEqual(len(self._assessments(runtime, result)), 2)
        rules = {r['rule_id'] for r in self._findings(runtime, result)}
        self.assertFalse(any('DUPLICATE_INN' in x for x in rules))

    def test_phase02_does_not_modify_phase01_artifacts(self):
        text = HEADER + 'S,I,A,C,OOO C,1234567890,R,,,D,,src\n'
        runtime, result = self._run(text)
        run_id = result['phase02']['run_id']
        p = runtime/'runs'/run_id/'01_parsing'/'attempt_001'/'outputs'/'parsed_pass.csv'
        before = file_sha256(p)
        append_phase02_shadow(run_id, runtime, self.ddl, policy_path=self.policy)
        after = file_sha256(p)
        self.assertEqual(before, after)
        self.assertTrue((runtime/'runs'/run_id/'02_structural_validation_shadow'/'attempt_002'/'stage_manifest.json').exists())

    def test_upstream_parser_review_stays_review_in_shadow(self):
        # 9-column short form: parser repairs it and explicitly marks REVIEW.
        text = HEADER + 'Company Short,OOO Company Short,1234567890,Region A,,,Description,,Source\n'
        runtime, result = self._run(text)
        self.assertEqual(result['phase01']['parsing']['review_rows'], 1)
        row = self._assessments(runtime, result)[0]
        self.assertEqual(row['processing_outcome'], 'REVIEW')
        self.assertIn(row['structural_outcome_shadow'], {'REVIEW', 'FAIL'})
        self.assertEqual(result['phase02']['run_status'], 'SUCCEEDED_WITH_REVIEW')

    def test_non_exact_header_is_reported_in_shadow_summary(self):
        bad_header = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,HQ,Operation,Description,URL,Source\n'
        text = bad_header + 'S,I,A,C,OOO C,1234567890,R,,,D,,src\n'
        runtime, result = self._run(text)
        status = result['phase02']['structural']['source_header']['status']
        self.assertIn(status, {'HEADER_LIKE_NON_EXACT', 'MISSING_OR_UNRECOGNIZED'})
        self.assertEqual(result['phase02']['run_status'], 'SUCCEEDED')


if __name__ == '__main__':
    unittest.main()
