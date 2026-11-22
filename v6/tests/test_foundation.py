import tempfile
import unittest
from pathlib import Path

from esg_pipeline.foundation import Foundation


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        ddl = Path(__file__).resolve().parents[1] / 'database' / 'registry.sql'
        self.f = Foundation(self.root/'runtime', ddl)

    def tearDown(self):
        self.f.registry.close()
        self.tmp.cleanup()

    def test_stage_attempts_are_append_only(self):
        run = self.f.create_run(code_version='x', config_hash='h')
        s1 = self.f.start_stage(run,'01_parsing',code_version='x',config_hash='h')
        self.f.fail_stage(s1,'boom')
        s2 = self.f.start_stage(run,'01_parsing',code_version='x',config_hash='h')
        rows = self.f.registry.query_all('SELECT attempt,status FROM stage_runs WHERE run_id=? ORDER BY attempt',(run,))
        self.assertEqual([(r['attempt'],r['status']) for r in rows],[(1,'FAILED'),(2,'RUNNING')])

    def test_artifact_is_hashed_and_path_cannot_be_registered_twice(self):
        run = self.f.create_run(code_version='x', config_hash='h')
        s = self.f.start_stage(run,'01_parsing',code_version='x',config_hash='h')
        p = self.f.stage_dir(s)/'outputs'/'x.csv'
        p.write_text('a\n1\n',encoding='utf-8')
        art = self.f.register_existing_artifact(p,'TEST',stage_run_id=s,row_count=1)
        self.assertTrue(art.startswith('ART_'))
        with self.assertRaises(ValueError):
            self.f.register_existing_artifact(p,'TEST',stage_run_id=s,row_count=1)

    def test_release_approval_requires_qg_pass_and_rollback_pointer(self):
        r1 = self.f.create_run(code_version='x',config_hash='h')
        m1 = self.root/'m1.json'; m1.write_text('{}')
        rel1 = self.f.create_release(r1,quality_gate_status='PASS',manifest_path=m1)
        self.f.approve_release(rel1)
        self.assertEqual((self.f.runtime/'CURRENT_RELEASE.txt').read_text().strip(),rel1)
        r2 = self.f.create_run(code_version='x',config_hash='h')
        m2 = self.root/'m2.json'; m2.write_text('{}')
        rel2 = self.f.create_release(r2,quality_gate_status='PASS',manifest_path=m2)
        self.f.approve_release(rel2)
        self.assertEqual((self.f.runtime/'CURRENT_RELEASE.txt').read_text().strip(),rel2)
        self.f.rollback_to_release(rel1)
        self.assertEqual((self.f.runtime/'CURRENT_RELEASE.txt').read_text().strip(),rel1)

    def test_failed_qg_release_cannot_be_approved(self):
        r = self.f.create_run(code_version='x',config_hash='h')
        m = self.root/'m.json'; m.write_text('{}')
        rel = self.f.create_release(r,quality_gate_status='FAIL',manifest_path=m)
        with self.assertRaises(ValueError):
            self.f.approve_release(rel)


if __name__ == '__main__':
    unittest.main()
