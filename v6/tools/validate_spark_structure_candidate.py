from __future__ import annotations

import csv
import json
import sqlite3
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, validate

from esg_pipeline.geo_approval import run_phase11
from esg_pipeline.spark_structure import parse_structure_bundle
from esg_pipeline.util import file_sha256

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT.parent
FIXTURES = ROOT / "tests" / "fixtures" / "spark_structure"
DDL = ROOT / "database" / "registry.sql"

SECTOR = "Агропродовольственный сектор"
INDUSTRY = "Сельское хозяйство"
SUBINDUSTRY = "Птицеводство и яичное производство"
INPUT_HEADER = [
    "Sector", "Industry", "Subindustry", "CompanyName", "CompanyNameOfficial",
    "INN", "RegionRegistration", "RegionHeadOffice", "RegionOperation",
    "Description", "URL", "Source",
]

PHASE10_SCHEMAS = {
    "spark_geo_evidence": "spark_geo_evidence_v2.schema.json",
    "spark_structure_observations": "spark_structure_observation_v1.schema.json",
    "spark_structure_normalized_nodes": "spark_structure_normalized_node_v1.schema.json",
    "completion_gate": "geo_verified_completion_gate_v2.schema.json",
    "verified_candidate_snapshot": "geo_verified_candidate_snapshot_v2.schema.json",
    "completion_queue": "geo_verified_completion_queue_v2.schema.json",
    "findings": "geo_verified_completion_finding_v2.schema.json",
    "summary": "geo_verified_completion_summary_v2.schema.json",
}
PHASE11_SCHEMAS = {
    "approval_decisions": "geo_approval_decision_v2.schema.json",
    "approved_fact_snapshot": "geo_approved_fact_v2.schema.json",
    "review_queue": "geo_approval_queue_v2.schema.json",
    "findings": "geo_approval_finding_v2.schema.json",
    "summary": "geo_approval_summary_v2.schema.json",
}


def _schema(name: str) -> dict:
    data = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(data)
    return data


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _validate_path(path: Path, schema: dict) -> int:
    if path.suffix == ".csv":
        rows = _rows(path)
        for row in rows:
            validate(row, schema)
        return len(rows)
    if path.suffix == ".jsonl":
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        for row in rows:
            validate(row, schema)
        return len(rows)
    if path.suffix == ".json":
        validate(json.loads(path.read_text(encoding="utf-8")), schema)
        return 1
    raise ValueError(path)


def _write_input(path: Path) -> tuple[list[str], dict[str, object]]:
    parsed = parse_structure_bundle(FIXTURES)
    inns = sorted({row.parent_inn for row in parsed.observations if row.parent_inn})
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(INPUT_HEADER)
        for index, inn in enumerate(inns):
            writer.writerow([
                SECTOR, INDUSTRY, SUBINDUSTRY,
                f"Company {index}", f"ООО Company {index}", inn,
                "", "", "", "D", "", "spark-structure-candidate-validator",
            ])
    return inns, parsed.metrics


def main() -> None:
    schemas = {
        name: _schema(name)
        for name in sorted(set(PHASE10_SCHEMAS.values()) | set(PHASE11_SCHEMAS.values()))
    }
    with tempfile.TemporaryDirectory(prefix="spark_structure_candidate_") as tmp:
        tmp_path = Path(tmp)
        runtime = tmp_path / "runtime"
        input_file = tmp_path / "input.csv"
        inns, fixture_metrics = _write_input(input_file)
        result = run_phase11(
            input_file,
            runtime,
            DDL,
            structural_policy_path=ROOT / "policies" / "structural_policy_v1.json",
            taxonomy_policy_path=ROOT / "policies" / "taxonomy_policy_v1.json",
            taxonomy_reference_path=ROOT / "references" / "taxonomy_current_prod_20260930" / "taxonomy_reference_v1.csv",
            dadata_policy_path=ROOT / "policies" / "dadata_policy_v1.json",
            company_resolution_policy_path=ROOT / "policies" / "company_resolution_policy_v1.json",
            geo_evidence_policy_path=ROOT / "policies" / "geo_evidence_policy_v1.json",
            geo_normalization_policy_path=ROOT / "policies" / "geo_location_normalization_policy_v1.json",
            region_reference_path=ROOT / "references" / "regions_current_20260930" / "regions_reference_v1.csv",
            geo_semantic_policy_path=ROOT / "policies" / "geo_semantic_resolution_policy_v1.json",
            geo_gate_policy_path=ROOT / "policies" / "geo_candidate_gate_policy_v2.json",
            spark_structure_bundle_path=FIXTURES,
            spark_geo_completion_policy_v2_path=ROOT / "policies" / "spark_geo_completion_policy_v2.json",
        )
        if result["phase10"]["stage_status"] != "SUCCEEDED":
            raise RuntimeError("Phase10 V2 did not succeed")
        if result["phase11"]["stage_status"] != "SUCCEEDED":
            raise RuntimeError("Phase11 V2 did not succeed")

        validated: dict[str, dict] = {}
        for role, schema_name in PHASE10_SCHEMAS.items():
            path = Path(result["phase10"]["outputs"][role])
            count = _validate_path(path, schemas[schema_name])
            validated[f"phase10:{role}"] = {"schema": schema_name, "rows": count, "sha256": file_sha256(path)}
        for role, schema_name in PHASE11_SCHEMAS.items():
            path = Path(result["phase11"]["outputs"][role])
            count = _validate_path(path, schemas[schema_name])
            validated[f"phase11:{role}"] = {"schema": schema_name, "rows": count, "sha256": file_sha256(path)}

        # JSON policy/registry syntax + pinned contract.
        policy = json.loads((ROOT / "policies" / "geo_approval_policy_v2.json").read_text(encoding="utf-8"))
        registry = json.loads((ROOT / "policies" / "geo_source_registry_v2.json").read_text(encoding="utf-8"))
        if policy.get("source_registry_version") != registry.get("registry_version"):
            raise AssertionError("approval policy does not pin V2 registry")

        run_id = result["phase10"]["run_id"]
        db = runtime / "pipeline_registry.sqlite"
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise AssertionError(f"SQLite integrity_check={integrity}")
            artifacts = conn.execute(
                """SELECT DISTINCT a.* FROM artifacts a
                   LEFT JOIN stage_outputs so ON so.artifact_id=a.artifact_id
                   LEFT JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
                   WHERE sr.run_id=? OR a.path LIKE ?""",
                (run_id, f"runs/{run_id}/%"),
            ).fetchall()
            artifact_failures = []
            for row in artifacts:
                p = Path(row["path"])
                p = p if p.is_absolute() else runtime / p
                if not p.exists() or file_sha256(p) != row["sha256"]:
                    artifact_failures.append(row["artifact_id"])
            if artifact_failures:
                raise AssertionError(f"artifact verification failed: {artifact_failures}")
            v2_outputs = conn.execute(
                """SELECT a.schema_name,a.schema_version,so.output_role
                   FROM artifacts a
                   JOIN stage_outputs so ON so.artifact_id=a.artifact_id
                   JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
                   WHERE sr.run_id=? AND sr.stage_name='11_geo_approval_shadow'""",
                (run_id,),
            ).fetchall()
            if not v2_outputs or any(row["schema_version"] != "2" for row in v2_outputs):
                raise AssertionError("Phase11 V2 output schema_version is not consistently 2")
        finally:
            conn.close()

        p10 = result["phase10"]["geo_verified_completion"]
        p11 = result["phase11"]["geo_approval"]
        expected_fixture = {
            "company_structure_reports": 7,
            "extended_report_reports": 7,
            "structure_observations": 542,
            "normalized_structure_nodes": 524,
            "branch_observations": 393,
            "manual_review_operation_observations": 4,
            "subsidiary_observations": 119,
            "prevented_subsidiary_leakage": 119,
            "count_mismatches": 8,
        }
        for key, value in expected_fixture.items():
            if fixture_metrics.get(key) != value:
                raise AssertionError(
                    f"fixture {key}: expected {value}, got {fixture_metrics.get(key)}"
                )
        expected_phase10 = {
            "structural_observation_rows": 542,
            "normalized_structure_nodes": 524,
            "accepted_structural_operation_evidence_rows": 389,
            "structural_manual_review_rows": 4,
            "subsidiary_observations": 119,
            "prevented_subsidiary_leakage": 119,
            "count_mismatches": 8,
        }
        for key, value in expected_phase10.items():
            if p10.get(key) != value:
                raise AssertionError(f"{key}: expected {value}, got {p10.get(key)}")
        evidence_rows = _rows(Path(result["phase10"]["outputs"]["spark_geo_evidence"]))
        review_ids = {row["spark_geo_evidence_id"] for row in evidence_rows if row["evidence_status"] == "REVIEW"}
        queue_rows = _rows(Path(result["phase10"]["outputs"]["completion_queue"]))
        queued_ids = {eid for row in queue_rows for eid in json.loads(row["spark_structure_evidence_ids_json"])}
        if len(review_ids) != 4 or review_ids != queued_ids:
            raise AssertionError("Structural review queue does not cover all four review observations")
        if p10.get("structural_error_count") != 0:
            raise AssertionError("Fixture has structural ERROR diagnostics")
        if p10.get("legal_address_projection_from_structure_input") != 0:
            raise AssertionError("structural input projected LegalAddress")
        if p11.get("approved_by_role", {}).get("OPERATION") != 389:
            raise AssertionError("unexpected approved OPERATION cardinality")
        if p11.get("approved_by_role", {}).get("REGISTRATION") != 0 or p11.get("approved_by_role", {}).get("HEADQUARTERS") != 0:
            raise AssertionError("structural input leaked into REGISTRATION/HEADQUARTERS")
        for key in ("final_fact_writes", "budibase_writes", "routing_changes", "network_calls"):
            if p11.get(key) != 0:
                raise AssertionError(f"{key} must remain zero")

        report = {
            "status": "PASS",
            "contract": "SPARK_STRUCTURE_V6_NATIVE_INTEGRATION_CANDIDATE",
            "fixture_companies": len(inns),
            "phase10_status": result["phase10"]["stage_status"],
            "phase11_status": result["phase11"]["stage_status"],
            "sqlite_integrity": integrity,
            "artifact_count_verified": len(artifacts),
            "schemas_checked": len(schemas),
            "outputs_validated": len(validated),
            "validated": validated,
            "fixture_metrics": fixture_metrics,
            "phase10_metrics": p10,
            "phase11_metrics": p11,
            "common_types_xsd_policy": "NON_BLOCKING_FOR_SEMANTIC_INTEGRATION",
            "budibase_writes": 0,
            "network_calls": 0,
        }
        out = PACKAGE_ROOT / "validation_logs" / "spark_structure_candidate_schema_qg.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({
            "status": report["status"],
            "fixture_companies": report["fixture_companies"],
            "schemas_checked": report["schemas_checked"],
            "outputs_validated": report["outputs_validated"],
            "artifact_count_verified": report["artifact_count_verified"],
            "sqlite_integrity": report["sqlite_integrity"],
            "approved_operation": p11.get("approved_by_role", {}).get("OPERATION"),
            "unknown_preserved": p11.get("unknown_preserved"),
            "report": str(out),
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
