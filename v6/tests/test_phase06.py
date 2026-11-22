import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_evidence import collect_geo_evidence, stable_geo_evidence_id
from esg_pipeline.phase06 import append_phase06_shadow, run_phase06
from esg_pipeline.util import file_sha256

HEADER = 'Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'
S = 'Агропродовольственный сектор'
I = 'Сельское хозяйство'
U = 'Птицеводство и яичное производство'
U2 = 'Животноводство'


def success_payload(inn='1234567890', address='160000, Вологодская область, тестовый адрес', lat='59.0', lon='39.0'):
    return {"suggestions": [{"value": 'ООО Тест', "data": {"inn": inn, "name": {"full_with_opf": 'ООО Тест'}, "address": {"unrestricted_value": address, "geo_lat": lat, "geo_lon": lon}, "state": {"status": 'ACTIVE'}, "okved": '01.47'}}]}


class Phase06Tests(unittest.TestCase):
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
        self.gp = base / 'policies' / 'geo_evidence_policy_v1.json'

    def tearDown(self):
        self.tmp.cleanup()

    def inp(self, body):
        p = self.root / 'input.csv'
        p.write_text(HEADER + body, encoding='utf-8-sig')
        return p

    def bundle(self, objs):
        p = self.root / 'bundle.jsonl'
        p.write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in objs) + '\n', encoding='utf-8')
        return p

    def run_case(self, body, bundle=None):
        runtime = self.root / 'runtime'
        result = run_phase06(
            self.inp(body), runtime, self.ddl,
            structural_policy_path=self.sp,
            taxonomy_policy_path=self.tp,
            taxonomy_reference_path=self.ref,
            dadata_policy_path=self.dp,
            response_bundle_path=bundle,
            company_resolution_policy_path=self.cp,
            geo_evidence_policy_path=self.gp,
        )
        return runtime, result

    def outputs(self, runtime, result):
        run_id = result['phase06']['run_id']
        base = runtime / 'runs' / run_id / '06_geo_evidence_shadow' / 'attempt_001' / 'outputs'
        with (base / 'geo_evidence.csv').open(encoding='utf-8-sig', newline='') as f:
            evidence = list(csv.DictReader(f))
        with (base / 'geo_source_coverage.csv').open(encoding='utf-8-sig', newline='') as f:
            coverage = list(csv.DictReader(f))
        with (base / 'geo_evidence_findings.csv').open(encoding='utf-8-sig', newline='') as f:
            findings = list(csv.DictReader(f))
        summary = json.loads((base / 'geo_evidence_summary.json').read_text(encoding='utf-8'))
        return evidence, coverage, findings, summary

    def test_missing_headquarters_and_operation_remain_unknown(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        evidence, coverage, _, summary = self.outputs(runtime, result)
        src = [e for e in evidence if e['provider'] == 'SOURCE_RECORD']
        self.assertEqual(len(src), 1)
        self.assertEqual(src[0]['semantic_role_claim'], 'REGISTRATION')
        self.assertEqual(coverage[0]['headquarters_coverage'], 'UNKNOWN')
        self.assertEqual(coverage[0]['operation_coverage'], 'UNKNOWN')
        self.assertEqual(summary['forbidden_inference_counts']['hq_from_registration'], 0)
        self.assertEqual(summary['forbidden_inference_counts']['operation_from_registration'], 0)
        self.assertEqual(summary['forbidden_inference_counts']['operation_from_inn'], 0)

    def test_same_three_source_values_are_preserved_as_three_independent_claims(self):
        body = f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,Вологодская область,Вологодская область,D,,src\n'
        runtime, result = self.run_case(body)
        evidence, coverage, findings, _ = self.outputs(runtime, result)
        src = [e for e in evidence if e['provider'] == 'SOURCE_RECORD']
        self.assertEqual(len(src), 3)
        self.assertEqual({e['semantic_role_claim'] for e in src}, {'REGISTRATION','HEADQUARTERS','OPERATION'})
        self.assertEqual(coverage[0]['source_roles_all_same'], '1')
        self.assertTrue(any(f['rule_id'] == 'GEO_SOURCE_ALL_ROLES_SAME' and f['severity'] == 'INFO' for f in findings))

    def test_dadata_legal_address_and_coordinates_have_no_company_role_claim(self):
        b = self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload()}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', b)
        evidence, _, _, _ = self.outputs(runtime, result)
        d = [e for e in evidence if e['provider'] == 'DADATA']
        self.assertEqual({e['evidence_type'] for e in d}, {'DADATA_LEGAL_ADDRESS','DADATA_LEGAL_ADDRESS_COORDINATES'})
        self.assertTrue(all(e['semantic_role_claim'] == '' for e in d))
        self.assertTrue(all(e['source_field'] != 'RegionHeadOffice' for e in d))
        self.assertTrue(all(e['source_field'] != 'RegionOperation' for e in d))

    def test_not_checked_creates_no_dadata_geo_evidence(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        evidence, coverage, _, _ = self.outputs(runtime, result)
        self.assertFalse(any(e['provider'] == 'DADATA' for e in evidence))
        self.assertEqual(coverage[0]['legal_address_coverage'], 'UNKNOWN_NOT_CHECKED')
        self.assertEqual(coverage[0]['coordinate_coverage'], 'UNKNOWN_NOT_CHECKED')

    def test_partial_coordinates_are_preserved_and_reviewed(self):
        b = self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload(lon='')}])
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n', b)
        evidence, coverage, findings, _ = self.outputs(runtime, result)
        coords = [e for e in evidence if e['evidence_type'] == 'DADATA_LEGAL_ADDRESS_COORDINATES']
        self.assertEqual(len(coords), 1)
        self.assertEqual(coords[0]['latitude'], '59.0')
        self.assertEqual(coords[0]['longitude'], '')
        self.assertEqual(coverage[0]['coordinate_coverage'], 'PARTIAL')
        self.assertTrue(any(f['rule_id'] == 'GEO_DADATA_PARTIAL_COORDINATES' for f in findings))

    def test_multi_label_preserves_source_claims_but_deduplicates_dadata_evidence(self):
        b = self.bundle([{"inn":"1234567890","provider_status":"SUCCESS","payload":success_payload()}])
        body = (
            f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n'
            f'{S},{I},{U2},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src2\n'
        )
        runtime, result = self.run_case(body, b)
        evidence, coverage, _, _ = self.outputs(runtime, result)
        self.assertEqual(len(coverage), 2)
        self.assertEqual(len([e for e in evidence if e['provider'] == 'SOURCE_RECORD']), 2)
        self.assertEqual(len([e for e in evidence if e['provider'] == 'DADATA']), 2)

    def test_inn_never_becomes_geo_evidence(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,7812345678,,,,D,,src\n')
        evidence, coverage, _, summary = self.outputs(runtime, result)
        self.assertFalse(any(e['source_field'] == 'INN' or e['evidence_type'] == 'INFERRED_FROM_INN' for e in evidence))
        self.assertEqual(coverage[0]['registration_coverage'], 'UNKNOWN')
        self.assertEqual(coverage[0]['operation_coverage'], 'UNKNOWN')
        self.assertEqual(summary['forbidden_inference_counts']['operation_from_inn'], 0)

    def test_operation_raw_multivalue_text_is_not_split_or_normalized(self):
        row = {
            'source_record_id':'SR_X','company_candidate_id':'CMP_X','identifier_type':'INN','identifier_value':'1234567890',
            'RegionRegistration':'Вологодская область','RegionHeadOffice':'','RegionOperation':'Ленинградская область; г. Санкт-Петербург',
            'provider_status':'NOT_CHECKED','Source':'src'
        }
        policy = json.loads(self.gp.read_text(encoding='utf-8'))
        evidence, _, _ = collect_geo_evidence([row], policy)
        op = [e for e in evidence if e['semantic_role_claim'] == 'OPERATION']
        self.assertEqual(len(op), 1)
        self.assertEqual(op[0]['raw_region_text'], 'Ленинградская область; г. Санкт-Петербург')

    def test_geo_evidence_id_is_stable(self):
        a = stable_geo_evidence_id('SOURCE_REGION_CLAIM','SR_1','RegionRegistration','Вологодская область')
        b = stable_geo_evidence_id('SOURCE_REGION_CLAIM','SR_1','RegionRegistration','Вологодская область')
        self.assertEqual(a, b)

    def test_upstream_artifact_is_immutable_on_append(self):
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        run_id = result['phase06']['run_id']
        upstream = runtime / 'runs' / run_id / '05_company_resolution_shadow' / 'attempt_001' / 'outputs' / 'company_source_links.csv'
        before = file_sha256(upstream)
        append_phase06_shadow(run_id, runtime, self.ddl, policy_path=self.gp)
        self.assertEqual(before, file_sha256(upstream))

    def test_policy_cannot_enable_legacy_role_inference(self):
        bad = self.root / 'bad_geo_policy.json'
        obj = json.loads(self.gp.read_text(encoding='utf-8'))
        obj['infer_operation_from_inn'] = True
        bad.write_text(json.dumps(obj), encoding='utf-8')
        # Build only through phase05 first so append can be called with the bad policy.
        runtime, result = self.run_case(f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n')
        with self.assertRaises(ValueError):
            append_phase06_shadow(result['phase06']['run_id'], runtime, self.ddl, policy_path=bad)


if __name__ == '__main__':
    unittest.main()
