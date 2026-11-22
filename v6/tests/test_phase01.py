import csv
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.phase01 import run_phase01
from esg_pipeline.parser_core import make_source_record_id


HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'


class Phase01Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ddl = Path(__file__).resolve().parents[1] / 'database' / 'registry.sql'

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, text: str):
        inp = self.root / 'input.csv'
        inp.write_text(text, encoding='utf-8-sig')
        runtime = self.root / 'runtime'
        summary = run_phase01(inp, runtime, self.ddl)
        return runtime, summary

    def test_clean_rows_and_duplicate_inn_are_preserved_as_distinct_source_records(self):
        text = HEADER + (
            'S,I,A,Company X,OOO Company X,1234567890,Region A,,,Desc,,src\n'
            'S,I,B,Company X,OOO Company X,1234567890,Region A,,,Desc,,src\n'
        )
        runtime, summary = self._run(text)
        self.assertEqual(summary['parsing']['data_records_total'], 2)
        self.assertEqual(summary['parsing']['pass_rows'], 2)
        run_dir = runtime/'runs'/summary['run_id']/'01_parsing'/'attempt_001'/'outputs'
        with (run_dir/'parsed_pass.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r['INN'] for r in rows], ['1234567890','1234567890'])
        self.assertNotEqual(rows[0]['source_record_id'], rows[1]['source_record_id'])
        self.assertNotEqual(rows[0]['legacy_record_id'], rows[1]['legacy_record_id'])

    def test_short_repaired_row_is_review_not_pass(self):
        # 9-column old/short shape with INN anchor; v5.5 repair marks needs_review.
        text = HEADER + 'Company Short,OOO Company Short,1234567890,Region A,,,Description,,Source\n'
        runtime, summary = self._run(text)
        self.assertEqual(summary['parsing']['review_rows'], 1)
        self.assertEqual(summary['parsing']['pass_rows'], 0)
        out = runtime/'runs'/summary['run_id']/'01_parsing'/'attempt_001'/'outputs'/'parsed_review.csv'
        with out.open(encoding='utf-8-sig', newline='') as f:
            row = next(csv.DictReader(f))
        self.assertEqual(row['processing_outcome'], 'REVIEW')
        self.assertEqual(row['parse_status'], 'clean_repaired_needs_review')

    def test_source_record_id_is_deterministic_for_same_artifact_hash_and_record_no(self):
        h='a'*64
        self.assertEqual(make_source_record_id(h,2), make_source_record_id(h,2))
        self.assertNotEqual(make_source_record_id(h,2), make_source_record_id(h,3))

    def test_quality_gate_passes_and_manifests_exist(self):
        runtime, summary = self._run(HEADER + 'S,I,A,C,OOO C,1234567890,R,,,D,,src\n')
        self.assertEqual(summary['quality_gate'], 'PASS')
        run_dir = runtime/'runs'/summary['run_id']
        self.assertTrue((run_dir/'run_manifest.json').exists())
        self.assertTrue((run_dir/'00_intake'/'attempt_001'/'stage_manifest.json').exists())
        self.assertTrue((run_dir/'01_parsing'/'attempt_001'/'stage_manifest.json').exists())


if __name__ == '__main__':
    unittest.main()
