from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from esg_pipeline.geo_approval import approve_verified_candidates, run_phase11
from esg_pipeline.spark_structure import parse_structure_bundle


S = "Агропродовольственный сектор"
I = "Сельское хозяйство"
U = "Птицеводство и яичное производство"
HEADER = [
    "Sector", "Industry", "Subindustry", "CompanyName", "CompanyNameOfficial",
    "INN", "RegionRegistration", "RegionHeadOffice", "RegionOperation",
    "Description", "URL", "Source",
]


class GeoApprovalV2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = Path(__file__).resolve().parents[1]
        self.fixtures = self.base / "tests" / "fixtures" / "spark_structure"
        self.registry = json.loads(
            (self.base / "policies" / "geo_source_registry_v2.json").read_text(encoding="utf-8")
        )
        self.policy = json.loads(
            (self.base / "policies" / "geo_approval_policy_v2.json").read_text(encoding="utf-8")
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def _contract(provider: str, evidence_type: str) -> str:
        return json.dumps([
            {"provider": provider, "evidence_type": evidence_type}
        ], ensure_ascii=False, sort_keys=True)

    def _snapshot(self, *, role: str, evidence_type: str, ident: str = "A", address: str = "A") -> dict:
        return {
            "geo_verified_candidate_id": ident,
            "company_candidate_id": "C1",
            "semantic_role": role,
            "verification_scope": "LEGAL_ADDRESS",
            "normalized_region": "",
            "normalized_address": address,
            "latitude": "",
            "longitude": "",
            "candidate_status": "VERIFIED",
            "support_providers_json": '["SPARK"]',
            "support_evidence_contracts_json": self._contract("SPARK", evidence_type),
            "support_evidence_ids_json": "[]",
            "support_source_record_ids_json": "[]",
            "spark_geo_evidence_ids_json": '["E1"]',
            "precision": "LEGAL_ADDRESS",
        }

    def test_spark_legal_address_cannot_approve_operation(self) -> None:
        gates = [{
            "company_candidate_id": "C1",
            "semantic_role": "OPERATION",
            "completion_status": "VERIFIED_SPARK_ONLY",
        }]
        snapshot = [self._snapshot(
            role="OPERATION", evidence_type="SPARK_LEGAL_ADDRESS"
        )]
        decisions, facts, queue, findings, _ = approve_verified_candidates(
            gates, snapshot, self.registry, self.policy, []
        )
        self.assertEqual(decisions[0]["approval_status"], "MANUAL_REVIEW_REQUIRED")
        self.assertEqual(facts, [])
        self.assertEqual(len(queue), 1)
        self.assertTrue(any(
            row["rule_id"] == "APPROVAL_ROLE_CAPABILITY_MISMATCH"
            for row in findings
        ))

    def test_spark_structural_operation_cannot_approve_headquarters(self) -> None:
        gates = [{
            "company_candidate_id": "C1",
            "semantic_role": "HEADQUARTERS",
            "completion_status": "VERIFIED_PHASE09_CARRY_FORWARD",
        }]
        snapshot = [self._snapshot(
            role="HEADQUARTERS",
            evidence_type="SPARK_STRUCTURAL_OPERATION_LOCATION",
        )]
        decisions, facts, queue, _, _ = approve_verified_candidates(
            gates, snapshot, self.registry, self.policy, []
        )
        self.assertEqual(decisions[0]["approval_status"], "MANUAL_REVIEW_REQUIRED")
        self.assertEqual(facts, [])
        self.assertEqual(len(queue), 1)

    def test_structural_operation_evidence_approves_multiple_locations(self) -> None:
        gates = [{
            "company_candidate_id": "C1",
            "semantic_role": "OPERATION",
            "completion_status": "VERIFIED_SPARK_STRUCTURAL_OPERATION",
        }]
        snapshot = [
            self._snapshot(
                role="OPERATION",
                evidence_type="SPARK_STRUCTURAL_OPERATION_LOCATION",
                ident="A",
                address="Москва, адрес 1",
            ),
            self._snapshot(
                role="OPERATION",
                evidence_type="SPARK_STRUCTURAL_OPERATION_LOCATION",
                ident="B",
                address="Калуга, адрес 2",
            ),
        ]
        decisions, facts, queue, _, summary = approve_verified_candidates(
            gates, snapshot, self.registry, self.policy, []
        )
        self.assertEqual(decisions[0]["approval_status"], "APPROVED")
        self.assertEqual(len(facts), 2)
        self.assertEqual(queue, [])
        self.assertEqual(summary["multiple_operation_approved"], 2)

    def test_v2_requires_typed_contract_for_each_provider(self) -> None:
        gates = [{
            "company_candidate_id": "C1",
            "semantic_role": "REGISTRATION",
            "completion_status": "VERIFIED_SPARK_ONLY",
        }]
        row = self._snapshot(
            role="REGISTRATION", evidence_type="SPARK_LEGAL_ADDRESS"
        )
        row["support_evidence_contracts_json"] = "[]"
        decisions, facts, queue, findings, _ = approve_verified_candidates(
            gates, [row], self.registry, self.policy, []
        )
        self.assertEqual(decisions[0]["approval_status"], "MANUAL_REVIEW_REQUIRED")
        self.assertEqual(facts, [])
        self.assertEqual(len(queue), 1)
        detail = next(
            json.loads(item["details_json"])
            for item in findings
            if item["rule_id"] == "APPROVAL_ROLE_CAPABILITY_MISMATCH"
        )
        self.assertEqual(detail["missing_contract_providers"], ["SPARK"])

    def test_end_to_end_v2_approves_fixture_operations_only(self) -> None:
        parsed = parse_structure_bundle(self.fixtures)
        inns = sorted({
            row.parent_inn for row in parsed.observations if row.parent_inn
        })
        inp = self.root / "input.csv"
        with inp.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            for index, inn in enumerate(inns):
                writer.writerow([
                    S, I, U, f"Company {index}", f"ООО Company {index}", inn,
                    "", "", "", "D", "", "src",
                ])
        result = run_phase11(
            inp,
            self.root / "runtime",
            self.base / "database" / "registry.sql",
            structural_policy_path=self.base / "policies" / "structural_policy_v1.json",
            taxonomy_policy_path=self.base / "policies" / "taxonomy_policy_v1.json",
            taxonomy_reference_path=self.base / "references" / "taxonomy_current_prod_20260930" / "taxonomy_reference_v1.csv",
            dadata_policy_path=self.base / "policies" / "dadata_policy_v1.json",
            company_resolution_policy_path=self.base / "policies" / "company_resolution_policy_v1.json",
            geo_evidence_policy_path=self.base / "policies" / "geo_evidence_policy_v1.json",
            geo_normalization_policy_path=self.base / "policies" / "geo_location_normalization_policy_v1.json",
            region_reference_path=self.base / "references" / "regions_current_20260930" / "regions_reference_v1.csv",
            geo_semantic_policy_path=self.base / "policies" / "geo_semantic_resolution_policy_v1.json",
            geo_gate_policy_path=self.base / "policies" / "geo_candidate_gate_policy_v2.json",
            spark_structure_bundle_path=self.fixtures,
            spark_geo_completion_policy_v2_path=self.base / "policies" / "spark_geo_completion_policy_v2.json",
        )
        self.assertEqual(result["phase10"]["stage_status"], "SUCCEEDED")
        self.assertEqual(result["phase11"]["stage_status"], "SUCCEEDED")
        summary = result["phase11"]["geo_approval"]
        self.assertEqual(summary["source_registry_version"], "GEO_SOURCE_REGISTRY_V2")
        self.assertEqual(summary["approved_by_role"]["REGISTRATION"], 0)
        self.assertEqual(summary["approved_by_role"]["HEADQUARTERS"], 0)
        self.assertEqual(summary["approved_by_role"]["OPERATION"], 389)
        self.assertEqual(summary["unknown_preserved"], 15)
        self.assertEqual(summary["budibase_writes"], 0)
        self.assertEqual(summary["network_calls"], 0)
        self.assertTrue(all(
            item["status"] == "PASS"
            for item in result["phase11"]["quality_checks"]
        ))

    def test_each_candidate_must_have_its_own_complete_typed_support(self) -> None:
        gates = [{"company_candidate_id": "C1", "semantic_role": "OPERATION",
                  "completion_status": "VERIFIED_SPARK_STRUCTURAL_OPERATION"}]
        valid = self._snapshot(role="OPERATION", evidence_type="SPARK_STRUCTURAL_OPERATION_LOCATION")
        mutations = [
            {"support_evidence_contracts_json": "[]"},
            {"support_evidence_contracts_json": "bad json"},
            {"support_providers_json": "[]", "support_evidence_contracts_json": "[]"},
            {"support_providers_json": "[]"},
            {"support_providers_json": '["SPARK", "DADATA"]'},
            {"support_evidence_contracts_json": '[{"provider":"SPARK","evidence_type":"SPARK_STRUCTURAL_OPERATION_LOCATION"},{}]'},
            {"support_evidence_contracts_json": self._contract("SPARK", "SPARK_LEGAL_ADDRESS")},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                invalid = dict(valid, geo_verified_candidate_id="B", normalized_address="B", **mutation)
                decisions, facts, queue, findings, _ = approve_verified_candidates(
                    gates, [valid, invalid], self.registry, self.policy, []
                )
                self.assertEqual(decisions[0]["approval_status"], "MANUAL_REVIEW_REQUIRED")
                self.assertEqual(facts, [])
                self.assertEqual(len(queue), 1)
                self.assertTrue(any(f["rule_id"] == "APPROVAL_ROLE_CAPABILITY_MISMATCH" for f in findings))



if __name__ == "__main__":
    unittest.main()
