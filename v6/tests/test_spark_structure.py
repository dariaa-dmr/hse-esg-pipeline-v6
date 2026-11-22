from __future__ import annotations

import shutil
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from esg_pipeline.spark_structure import (
    ProjectionEligibility,
    RelationClass,
    canonicalize_structure_input,
    parse_structure_bundle,
    structure_content_manifest_sha256,
)


class SparkStructureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parents[1]
        self.fixtures = self.base / "tests" / "fixtures" / "spark_structure"

    def test_fixture_contract_metrics(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        self.assertEqual(result.metrics["company_structure_reports"], 7)
        self.assertEqual(result.metrics["extended_report_reports"], 7)
        self.assertEqual(result.metrics["paired_company_keys"], 7)
        self.assertEqual(result.metrics["structure_observations"], 542)
        self.assertEqual(result.metrics["normalized_structure_nodes"], 524)
        self.assertEqual(result.metrics["branch_observations"], 393)
        self.assertEqual(result.metrics["auto_eligible_operation_observations"], 389)
        self.assertEqual(result.metrics["manual_review_operation_observations"], 4)
        self.assertEqual(result.metrics["subsidiary_observations"], 119)
        self.assertEqual(result.metrics["prevented_subsidiary_leakage"], 119)
        self.assertEqual(result.metrics["count_mismatches"], 8)
        self.assertTrue(result.metrics["provenance_complete"])
        self.assertEqual(
            result.metrics["xsd_validation_status"],
            "BLOCKED_MISSING_COMMON_TYPES_XSD",
        )
        self.assertEqual(result.metrics["legal_address_projection_from_structure_input"], 0)

    def test_observation_ids_are_unique_and_provenance_is_complete(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        ids = [row.structure_observation_id for row in result.observations]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(row.raw_artifact_ref for row in result.observations))
        self.assertTrue(all(row.raw_artifact_sha256 for row in result.observations))

    def test_okopf_30001_through_30004_are_mapped(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        mapping = {
            row.raw_okopf_code: row.normalized_relation_class
            for row in result.observations
            if row.raw_okopf_code in {"30001", "30002", "30003", "30004"}
        }
        self.assertEqual(mapping["30001"], RelationClass.REPRESENTATIVE_OFFICE.value)
        self.assertEqual(mapping["30002"], RelationClass.BRANCH.value)
        self.assertEqual(mapping["30003"], RelationClass.SEPARATE_SUBDIVISION.value)
        self.assertEqual(mapping["30004"], RelationClass.SUBDIVISION_OF_SUBDIVISION.value)

    def test_leading_zero_kpp_and_tosp_are_preserved(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        self.assertIn("027443001", {row.kpp for row in result.observations})
        self.assertIn("00135645800143", {row.tosp for row in result.observations})

    def test_subsidiaries_and_coowners_never_become_parent_operation(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        blocked = [
            row for row in result.observations
            if row.normalized_relation_class
            in {RelationClass.SUBSIDIARY.value, RelationClass.COOWNER.value}
        ]
        self.assertTrue(blocked)
        self.assertTrue(all(
            row.projection_eligibility
            == ProjectionEligibility.NOT_TARGET_COMPANY_LOCATION.value
            for row in blocked
        ))

    def test_unknown_structural_type_is_never_auto_eligible(self) -> None:
        result = parse_structure_bundle(self.fixtures)
        unknown = [
            row for row in result.observations
            if row.normalized_relation_class == RelationClass.UNKNOWN.value
        ]
        self.assertEqual(len(unknown), 4)
        self.assertTrue(all(
            row.projection_eligibility
            == ProjectionEligibility.MANUAL_REVIEW_REQUIRED.value
            for row in unknown
        ))

    def test_folder_and_deterministic_zip_have_identical_semantics(self) -> None:
        folder_result = parse_structure_bundle(self.fixtures)
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "fixture.zip"
            canonicalize_structure_input(self.fixtures, archive)
            zip_result = parse_structure_bundle(archive)
        self.assertEqual(
            [asdict(row) for row in folder_result.observations],
            [asdict(row) for row in zip_result.observations],
        )
        self.assertEqual(
            [asdict(row) for row in folder_result.normalized_nodes],
            [asdict(row) for row in zip_result.normalized_nodes],
        )
        self.assertEqual(folder_result.metrics, zip_result.metrics)

    def test_missing_pair_duplicate_malformed_and_unexpected_schema_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_xml = sorted(self.fixtures.glob("0*.xml"))[0]
            shutil.copy2(source_xml, root / source_xml.name)
            shutil.copy2(source_xml, root / ("duplicate_" + source_xml.name))
            (root / "malformed.xml").write_text("<Response><Data><Report><ShortName>broken", encoding="utf-8")
            (root / "unexpected.xml").write_text("<Foo><Bar/></Foo>", encoding="utf-8")
            result = parse_structure_bundle(root)
        codes = {item.code for item in result.diagnostics}
        self.assertIn("DUPLICATE_COMPANY_STRUCTURE", codes)
        self.assertIn("MISSING_METHOD_PAIR_EXTENDED_REPORT", codes)
        self.assertIn("MALFORMED_OR_UNEXPECTED_XML", codes)
        self.assertIn("UNEXPECTED_SCHEMA", codes)

    def test_folder_and_deterministic_zip_share_content_manifest_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "fixtures.zip"
            canonicalize_structure_input(self.fixtures, zip_path)
            self.assertEqual(
                structure_content_manifest_sha256(self.fixtures),
                structure_content_manifest_sha256(zip_path),
            )


if __name__ == "__main__":
    unittest.main()
