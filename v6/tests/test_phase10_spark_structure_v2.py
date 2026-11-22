from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.phase10 import run_phase10
from esg_pipeline.spark_structure import canonicalize_structure_input, parse_structure_bundle


S = "Агропродовольственный сектор"
I = "Сельское хозяйство"
U = "Птицеводство и яичное производство"
HEADER = [
    "Sector", "Industry", "Subindustry", "CompanyName", "CompanyNameOfficial",
    "INN", "RegionRegistration", "RegionHeadOffice", "RegionOperation",
    "Description", "URL", "Source",
]

V1_EXPECTED_HASHES = {
    "completion_gate": "f44cbfb0086bacc986e98fe2c15b3506a7ff5b29457fa91906565df974964ce5",
    "completion_queue": "893d24be449f5c91155ca3f2c6aea8730f1d3f196fe35ae2b40433986aed53a7",
    "findings": "f89a77acde265ed3bb00fb84d3df55ad15260084396e5b4741588b06d151343e",
    "spark_geo_evidence": "2d95a1db68506268aeeeb071502b0475364f622505683ebce4dfbe109b2e42af",
    "verified_candidate_snapshot": "074347e613f4f5493b248826bacc421035debbdc07d3b5934bfc5dfeef71594f",
}


class Phase10SparkStructureV2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = Path(__file__).resolve().parents[1]
        self.fixtures = self.base / "tests" / "fixtures" / "spark_structure"
        self.ddl = self.base / "database" / "registry.sql"
        self.sp = self.base / "policies" / "structural_policy_v1.json"
        self.tp = self.base / "policies" / "taxonomy_policy_v1.json"
        self.tref = self.base / "references" / "taxonomy_current_prod_20260930" / "taxonomy_reference_v1.csv"
        self.dp = self.base / "policies" / "dadata_policy_v1.json"
        self.cp = self.base / "policies" / "company_resolution_policy_v1.json"
        self.gp = self.base / "policies" / "geo_evidence_policy_v1.json"
        self.gnp = self.base / "policies" / "geo_location_normalization_policy_v1.json"
        self.rref = self.base / "references" / "regions_current_20260930" / "regions_reference_v1.csv"
        self.gsp = self.base / "policies" / "geo_semantic_resolution_policy_v1.json"
        self.ggate = self.base / "policies" / "geo_candidate_gate_policy_v2.json"
        self.p10v1 = self.base / "policies" / "spark_geo_completion_policy_v1.json"
        self.p10v2 = self.base / "policies" / "spark_geo_completion_policy_v2.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _common(self) -> dict:
        return {
            "structural_policy_path": self.sp,
            "taxonomy_policy_path": self.tp,
            "taxonomy_reference_path": self.tref,
            "dadata_policy_path": self.dp,
            "company_resolution_policy_path": self.cp,
            "geo_evidence_policy_path": self.gp,
            "geo_normalization_policy_path": self.gnp,
            "region_reference_path": self.rref,
            "geo_semantic_policy_path": self.gsp,
            "geo_gate_policy_path": self.ggate,
        }

    def _input_for_inns(self, inns: list[str], name: str = "input.csv") -> Path:
        path = self.root / name
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            for index, inn in enumerate(inns):
                writer.writerow([
                    S, I, U, f"Company {index}", f"ООО Company {index}", inn,
                    "", "", "", "D", "", "src",
                ])
        return path

    def _all_fixture_inns(self) -> list[str]:
        parsed = parse_structure_bundle(self.fixtures)
        return sorted({
            row.parent_inn for row in parsed.observations if row.parent_inn
        })

    def _legacy_spark_bundle(self) -> Path:
        path = self.root / "spark.csv"
        fields = [
            "INN", "SparkID", "SparkSourceFile", "SparkReportActualDate",
            "SparkExtractionStatus", "SparkExtractionConfidence", "SparkRegion",
            "SparkRegionCode", "SparkCity", "SparkAddress", "SparkLatitude",
            "SparkLongitude",
        ]
        row = {
            "INN": "1234567890",
            "SparkID": "SP1",
            "SparkSourceFile": "report.xml",
            "SparkReportActualDate": "2026-09-30",
            "SparkExtractionStatus": "ok",
            "SparkExtractionConfidence": "high",
            "SparkRegion": "Вологодская область",
            "SparkRegionCode": "35",
            "SparkCity": "Вологда",
            "SparkAddress": "160000, Вологодская обл., г Вологда, ул Тестовая, д 1",
            "SparkLatitude": "59.0",
            "SparkLongitude": "39.0",
        }
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerow(row)
        return path

    def test_old_invocation_remains_byte_compatible_v1(self) -> None:
        inp = self.root / "input_v1.csv"
        with inp.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            writer.writerow([
                S, I, U, "Test", "ООО «Тест»", "1234567890",
                "Вологодская область", "", "", "D", "", "src",
            ])
        result = run_phase10(
            inp,
            self.root / "runtime_v1",
            self.ddl,
            **self._common(),
            spark_geo_bundle_path=self._legacy_spark_bundle(),
            spark_geo_completion_policy_path=self.p10v1,
        )
        self.assertNotIn("contract_version", result["phase10"])
        actual = {}
        for role, value in result["phase10"]["outputs"].items():
            path = Path(value)
            if path.suffix == ".csv":
                actual[role] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(actual, V1_EXPECTED_HASHES)

    def test_structural_input_explicitly_routes_to_v2(self) -> None:
        inp = self._input_for_inns(self._all_fixture_inns())
        result = run_phase10(
            inp,
            self.root / "runtime_v2",
            self.ddl,
            **self._common(),
            spark_structure_bundle_path=self.fixtures,
            spark_geo_completion_policy_v2_path=self.p10v2,
        )
        phase10 = result["phase10"]
        self.assertEqual(phase10["contract_version"], "V2")
        self.assertEqual(phase10["stage_status"], "SUCCEEDED")
        self.assertTrue(all(
            item["status"] == "PASS" for item in phase10["quality_checks"]
        ))
        summary = phase10["geo_verified_completion"]
        self.assertEqual(summary["structural_observation_rows"], 542)
        self.assertEqual(summary["normalized_structure_nodes"], 524)
        self.assertEqual(summary["structural_operation_evidence_rows"], 393)
        self.assertEqual(summary["accepted_structural_operation_evidence_rows"], 389)
        self.assertEqual(summary["structural_manual_review_rows"], 4)
        self.assertEqual(summary["structural_operation_verified_snapshot_rows"], 389)
        self.assertEqual(summary["subsidiary_observations"], 119)
        self.assertEqual(summary["prevented_subsidiary_leakage"], 119)
        self.assertEqual(summary["count_mismatches"], 8)
        self.assertEqual(summary["legal_address_projection_from_structure_input"], 0)

    def test_one_operation_gate_can_emit_many_verified_locations(self) -> None:
        inp = self._input_for_inns(self._all_fixture_inns())
        result = run_phase10(
            inp,
            self.root / "runtime_cardinality",
            self.ddl,
            **self._common(),
            spark_structure_bundle_path=self.fixtures,
            spark_geo_completion_policy_v2_path=self.p10v2,
        )
        gates = list(csv.DictReader(Path(result["phase10"]["outputs"]["completion_gate"]).open(encoding="utf-8-sig")))
        snapshot = list(csv.DictReader(Path(result["phase10"]["outputs"]["verified_candidate_snapshot"]).open(encoding="utf-8-sig")))
        operation_gates = [row for row in gates if row["semantic_role"] == "OPERATION"]
        operation_snapshot = [row for row in snapshot if row["semantic_role"] == "OPERATION"]
        self.assertEqual(len(operation_gates), 7)
        self.assertEqual(len(operation_snapshot), 389)
        self.assertTrue(all(
            "SPARK_STRUCTURAL_OPERATION_LOCATION"
            in row["support_evidence_contracts_json"]
            for row in operation_snapshot
        ))
        self.assertFalse(any(
            "SPARK_LEGAL_ADDRESS" in row["support_evidence_contracts_json"]
            for row in operation_snapshot
        ))

    def test_folder_and_zip_phase10_semantic_outputs_match(self) -> None:
        inns = self._all_fixture_inns()
        inp1 = self._input_for_inns(inns, "input1.csv")
        inp2 = self._input_for_inns(inns, "input2.csv")
        archive = self.root / "structure.zip"
        canonicalize_structure_input(self.fixtures, archive)
        left = run_phase10(
            inp1, self.root / "runtime_folder", self.ddl,
            **self._common(), spark_structure_bundle_path=self.fixtures,
            spark_geo_completion_policy_v2_path=self.p10v2,
        )["phase10"]
        right = run_phase10(
            inp2, self.root / "runtime_zip", self.ddl,
            **self._common(), spark_structure_bundle_path=archive,
            spark_geo_completion_policy_v2_path=self.p10v2,
        )["phase10"]
        for role in (
            "spark_geo_evidence", "completion_gate",
            "verified_candidate_snapshot", "completion_queue", "findings",
            "spark_structure_observations", "spark_structure_normalized_nodes",
        ):
            self.assertEqual(
                hashlib.sha256(Path(left["outputs"][role]).read_bytes()).hexdigest(),
                hashlib.sha256(Path(right["outputs"][role]).read_bytes()).hexdigest(),
                role,
            )

    def test_structural_review_is_queued_with_accepted_locations(self) -> None:
        result = run_phase10(
            self._input_for_inns(self._all_fixture_inns()), self.root / "review_runtime", self.ddl,
            **self._common(), spark_structure_bundle_path=self.fixtures,
            spark_geo_completion_policy_v2_path=self.p10v2,
        )["phase10"]
        evidence = list(csv.DictReader(Path(result["outputs"]["spark_geo_evidence"]).open(encoding="utf-8-sig")))
        queue = list(csv.DictReader(Path(result["outputs"]["completion_queue"]).open(encoding="utf-8-sig")))
        review_ids = {r["spark_geo_evidence_id"] for r in evidence if r["evidence_status"] == "REVIEW"}
        queued = {i for r in queue for i in json.loads(r["spark_structure_evidence_ids_json"])}
        self.assertEqual(len(review_ids), 4)
        self.assertEqual(review_ids, queued)
        self.assertEqual(result["geo_verified_completion"]["structural_operation_verified_snapshot_rows"], 389)
        self.assertEqual(result["stage_status"], "SUCCEEDED")

    def test_structural_errors_fail_stage_and_prevent_phase11_append(self) -> None:
        from esg_pipeline.geo_approval import append_phase11_shadow
        for defect in ("malformed", "missing_pair", "duplicate", "parent_mismatch"):
            with self.subTest(defect=defect):
                bundle = self.root / defect
                shutil.copytree(self.fixtures, bundle)
                if defect == "malformed":
                    (bundle / "malformed.xml").write_text("<Response><Data><Report><ShortName>broken")
                elif defect == "missing_pair":
                    next(bundle.glob("extendedReport_*.xml")).unlink()
                elif defect == "duplicate":
                    source = sorted(bundle.glob("0*.xml"))[0]
                    shutil.copy2(source, bundle / ("duplicate_" + source.name))
                else:
                    import xml.etree.ElementTree as ET
                    source = next(bundle.glob("extendedReport_*.xml"))
                    tree = ET.parse(source)
                    tree.find("./Data/Report/INN").text = "1234567890"
                    tree.write(source, encoding="utf-8")
                runtime = self.root / (defect + "_runtime")
                result = run_phase10(
                    self._input_for_inns(self._all_fixture_inns()), runtime, self.ddl,
                    **self._common(), spark_structure_bundle_path=bundle,
                    spark_geo_completion_policy_v2_path=self.p10v2,
                )["phase10"]
                self.assertEqual(result["stage_status"], "FAILED")
                check = next(q for q in result["quality_checks"] if q["check_name"] == "STRUCTURAL_ERROR_DIAGNOSTICS_ZERO")
                self.assertEqual(check["status"], "FAIL")
                self.assertGreater(result["geo_verified_completion"]["structural_error_count"], 0)
                self.assertTrue(Path(result["outputs"]["spark_structure_diagnostics"]).is_file())
                with self.assertRaisesRegex(RuntimeError, "cannot append to failed run"):
                    append_phase11_shadow(result["run_id"], runtime, self.ddl)
                with sqlite3.connect(runtime / "pipeline_registry.sqlite") as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM stage_runs WHERE stage_name='11_geo_approval_shadow'").fetchone()[0], 0)



if __name__ == "__main__":
    unittest.main()
