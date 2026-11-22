from __future__ import annotations

import csv
import hashlib
import inspect
import json
import shutil
from dataclasses import asdict
from pathlib import Path

from .foundation import Foundation
from .geo_normalization import RegionReference
from .manifests import stage_manifest, write_json
from .phase09 import run_phase09
from .spark_geo_completion import (
    SPARK_EVIDENCE_FIELDS, COMPLETION_GATE_FIELDS, VERIFIED_SNAPSHOT_FIELDS,
    QUEUE_FIELDS, FINDING_FIELDS,
    read_spark_bundle, normalize_spark_geo_evidence, complete_verified_geo,
    summarize, write_csv,
)
from .spark_geo_completion_v2 import (
    COMPLETION_GATE_FIELDS_V2,
    QUEUE_FIELDS_V2,
    SPARK_EVIDENCE_FIELDS_V2,
    VERIFIED_SNAPSHOT_FIELDS_V2,
    complete_verified_geo_v2,
    legal_evidence_to_v2,
    normalize_structural_operation_evidence,
    summarize_v2,
)
from .spark_structure import (
    ProjectionEligibility,
    RelationClass,
    canonicalize_structure_input,
    observation_fingerprint,
    parse_structure_bundle,
    structure_content_manifest_sha256,
    write_jsonl,
)
from .util import file_sha256, stable_json_hash

PHASE10_CODE_VERSION = "v6-phase10-1.0.0"
PHASE10_POLICY_VERSION = "SPARK_GEO_EVIDENCE_COMPLETION_V1"
STAGE_NAME = "10_verified_geo_evidence_completion_shadow"
PHASE10_V1_APPEND_SOURCE_SHA256 = "71797d44a51803f63feb9d26f7af12d8869a9ea2d01728bc9de141946198b75f"


def _artifact(foundation: Foundation, run_id: str, stage_name: str, output_role: str) -> dict:
    row = foundation.registry.query_one(
        """SELECT a.* FROM artifacts a
        JOIN stage_outputs so ON so.artifact_id=a.artifact_id
        JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
        WHERE sr.run_id=? AND sr.stage_name=? AND so.output_role=?
        ORDER BY sr.attempt DESC LIMIT 1""",
        (run_id, stage_name, output_role),
    )
    if not row:
        raise RuntimeError((run_id, stage_name, output_role))
    return dict(row)


def _artifact_path(runtime: Path, artifact: dict) -> Path:
    path = Path(artifact["path"])
    return path if path.is_absolute() else runtime / path


def _read_csv(path: Path) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _load_policy(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _quality(foundation: Foundation, stage_run_id: str, name: str, ok: bool, details: dict) -> dict:
    status = "PASS" if ok else "FAIL"
    check_id = foundation.add_quality_check("STAGE_RUN", stage_run_id, name, status, details)
    return {"check_id": check_id, "check_name": name, "status": status, "details": details}


def _copy_input(source: Path | None, destination: Path, header: list[str] | None = None) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source is not None:
        shutil.copy2(Path(source), destination)
    else:
        with destination.open("w", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle).writerow(header or [])
    return destination


def append_phase10_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    spark_geo_bundle_path: Path | None = None,
    policy_path: Path | None = None,
    region_reference_path: Path | None = None,
    code_version: str = PHASE10_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "spark_geo_completion_policy_v1.json"
    region_reference_path = Path(region_reference_path).resolve() if region_reference_path else base / "references" / "regions_current_20260930" / "regions_reference_v1.csv"
    spark_geo_bundle_path = Path(spark_geo_bundle_path).resolve() if spark_geo_bundle_path else None
    policy = _load_policy(policy_path)

    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase10 requires shadow/non-routing mode")
    forbidden = ["network_enabled", "budibase_writes", "routing_changes", "write_final_facts", "approved_geo_output_enabled", "description_consumption_enabled"]
    if any(policy.get(k) is not False for k in forbidden):
        raise ValueError("Phase10 policy enables forbidden downstream/final behavior")
    if policy.get("spark_legal_address_supports_registration") is not True:
        raise ValueError("SPARK legal address must explicitly support REGISTRATION")
    if policy.get("spark_legal_address_supports_headquarters") is not False or policy.get("spark_legal_address_supports_operation") is not False:
        raise ValueError("SPARK legal address must not imply HQ or OPERATION")
    if policy.get("exact_inn_match_required") is not True:
        raise ValueError("Phase10 requires exact INN company matching")
    if policy.get("verified_provider_conflict_requires_manual") is not True:
        raise ValueError("Verified-provider conflicts must remain manual")

    config_hash = stable_json_hash({"phase10": "verified_geo_evidence_completion", "policy": policy, "region_reference_sha256": file_sha256(region_reference_path)})
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        company_art = _artifact(foundation, run_id, "05_company_resolution_shadow", "candidates")
        p9_gate_art = _artifact(foundation, run_id, "09_geo_candidate_gate_adjudication_shadow", "gate")
        p9_snapshot_art = _artifact(foundation, run_id, "09_geo_candidate_gate_adjudication_shadow", "candidate_snapshot")
        p9_queue_art = _artifact(foundation, run_id, "09_geo_candidate_gate_adjudication_shadow", "adjudication_queue")
        company_path = _artifact_path(runtime, company_art)
        p9_gate_path = _artifact_path(runtime, p9_gate_art)
        p9_snapshot_path = _artifact_path(runtime, p9_snapshot_art)
        p9_queue_path = _artifact_path(runtime, p9_queue_art)
        upstream_hashes = {k: file_sha256(v) for k, v in {
            "companies": company_path,
            "phase09_gate": p9_gate_path,
            "phase09_snapshot": p9_snapshot_path,
            "phase09_queue": p9_queue_path,
        }.items()}

        companies = _read_csv(company_path)
        p9_gates = _read_csv(p9_gate_path)
        p9_snapshot = _read_csv(p9_snapshot_path)
        p9_queue = _read_csv(p9_queue_path)

        stage_run_id = foundation.start_stage(
            run_id, STAGE_NAME, code_version=code_version,
            config_hash=config_hash, policy_version=PHASE10_POLICY_VERSION,
        )
        stage_dir = foundation.stage_dir(stage_run_id)
        inputs_dir = stage_dir / "inputs"
        spark_input_path = _copy_input(
            spark_geo_bundle_path,
            inputs_dir / "spark_geo_bundle.csv",
            header=["INN", "SparkID", "SparkSourceFile", "SparkReportActualDate", "SparkExtractionStatus", "SparkExtractionConfidence", "SparkRegion", "SparkRegionCode", "SparkCity", "SparkAddress", "SparkLatitude", "SparkLongitude"],
        )
        region_input_path = _copy_input(region_reference_path, inputs_dir / "regions_reference_v1.csv")
        spark_input_art_id = foundation.register_existing_artifact(spark_input_path, "SPARK_GEO_BUNDLE_INPUT", stage_run_id=stage_run_id, row_count=foundation.count_csv_rows(spark_input_path), schema_name="spark_geo_bundle", schema_version="1")
        region_input_art_id = foundation.register_existing_artifact(region_input_path, "REGION_REFERENCE", stage_run_id=stage_run_id, row_count=foundation.count_csv_rows(region_input_path), schema_name="region_reference", schema_version="1")
        spark_input_art = dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (spark_input_art_id,)))
        region_input_art = dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (region_input_art_id,)))

        for art, role in [
            (company_art, "company_candidates"),
            (p9_gate_art, "phase09_gate"),
            (p9_snapshot_art, "phase09_candidate_snapshot"),
            (p9_queue_art, "phase09_manual_queue"),
            (spark_input_art, "spark_geo_bundle"),
            (region_input_art, "region_reference"),
        ]:
            foundation.attach_input(stage_run_id, art["artifact_id"], role)

        spark_rows = read_spark_bundle(spark_input_path)
        ref = RegionReference.load(region_input_path)
        spark_evidence, spark_findings = normalize_spark_geo_evidence(spark_rows, companies, ref, policy)
        completion_gates, verified_snapshot, queue, completion_findings = complete_verified_geo(p9_gates, p9_snapshot, spark_evidence, policy)
        findings = spark_findings + completion_findings
        summary = summarize(spark_evidence, completion_gates, verified_snapshot, queue, findings, policy)
        summary.update({
            "run_id": run_id,
            "stage_name": STAGE_NAME,
            "shadow_only": True,
            "input_company_candidates": len(companies),
            "input_phase09_gate_rows": len(p9_gates),
            "input_phase09_snapshot_rows": len(p9_snapshot),
            "input_phase09_queue_rows": len(p9_queue),
            "spark_bundle_sha256": file_sha256(spark_input_path),
            "region_reference_sha256": file_sha256(region_input_path),
        })

        outputs_dir = stage_dir / "outputs"
        evidence_path = outputs_dir / "spark_geo_evidence.csv"
        gate_path = outputs_dir / "geo_verified_completion_gate.csv"
        snapshot_path = outputs_dir / "geo_verified_candidate_snapshot.csv"
        queue_path = outputs_dir / "geo_verified_completion_queue.csv"
        findings_path = outputs_dir / "geo_verified_completion_findings.csv"
        summary_path = outputs_dir / "geo_verified_completion_summary.json"
        write_csv(evidence_path, spark_evidence, SPARK_EVIDENCE_FIELDS)
        write_csv(gate_path, completion_gates, COMPLETION_GATE_FIELDS)
        write_csv(snapshot_path, verified_snapshot, VERIFIED_SNAPSHOT_FIELDS)
        write_csv(queue_path, queue, QUEUE_FIELDS)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (evidence_path, "SPARK_GEO_EVIDENCE", len(spark_evidence), "spark_geo_evidence", "spark_geo_evidence", "1"),
            (gate_path, "GEO_VERIFIED_COMPLETION_GATE", len(completion_gates), "completion_gate", "geo_verified_completion_gate", "1"),
            (snapshot_path, "GEO_VERIFIED_CANDIDATE_SNAPSHOT", len(verified_snapshot), "verified_candidate_snapshot", "geo_verified_candidate_snapshot", "1"),
            (queue_path, "GEO_VERIFIED_COMPLETION_QUEUE", len(queue), "completion_queue", "geo_verified_completion_queue", "1"),
            (findings_path, "GEO_VERIFIED_COMPLETION_FINDINGS", len(findings), "findings", "geo_verified_completion_finding", "1"),
            (summary_path, "GEO_VERIFIED_COMPLETION_SUMMARY", None, "summary", "geo_verified_completion_summary", "1"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(path, artifact_type, stage_run_id=stage_run_id, row_count=row_count, schema_name=schema_name, schema_version=schema_version)
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        phase09_keys = {(r.get("company_candidate_id", ""), r.get("semantic_role", "")) for r in p9_gates}
        completion_keys = {(r.get("company_candidate_id", ""), r.get("semantic_role", "")) for r in completion_gates}
        accepted_spark = [r for r in spark_evidence if r.get("evidence_status") == "ACCEPTED"]
        accepted_spark_roles_ok = all(r.get("semantic_role_claim") == "REGISTRATION" for r in accepted_spark)
        accepted_spark_company_ok = all(r.get("company_candidate_id") for r in accepted_spark)
        accepted_fingerprints = [r.get("evidence_fingerprint", "") for r in accepted_spark]
        no_conflict_snapshot = all(r.get("completion_status") != "VERIFIED_PROVIDER_CONFLICT" or r.get("verified_candidate_included") == "0" for r in completion_gates)
        snapshot_candidate_only = all(r.get("approval_status") == "CANDIDATE_ONLY" for r in verified_snapshot)
        no_hq_op_spark = all(not r.get("spark_geo_evidence_ids_json", "[]") or r.get("semantic_role") == "REGISTRATION" for r in verified_snapshot)
        unknown_preserved = all(
            not (r.get("phase09_gate_status") == "PRESERVE_UNKNOWN" and r.get("accepted_spark_evidence_count") == "0" and r.get("completion_status") != "PRESERVE_UNKNOWN")
            for r in completion_gates
        )
        manual_statuses = {"MANUAL_VERIFICATION_REQUIRED": "MANUAL_VERIFICATION", "MANUAL_REVIEW_REQUIRED": "MANUAL_REVIEW", "MANUAL_ADJUDICATION_REQUIRED": "MANUAL_ADJUDICATION", "VERIFIED_PROVIDER_CONFLICT": "MANUAL_ADJUDICATION"}
        queue_keys = {(r.get("company_candidate_id", ""), r.get("semantic_role", ""), r.get("required_action", "")) for r in queue}
        expected_queue_keys = {(r.get("company_candidate_id", ""), r.get("semantic_role", ""), manual_statuses[r.get("completion_status")]) for r in completion_gates if r.get("completion_status") in manual_statuses}
        no_fail_findings = all(r.get("severity") != "FAIL" for r in findings)

        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_COMPANY_ARTIFACT_IMMUTABLE", upstream_hashes["companies"] == file_sha256(company_path), {"sha256": upstream_hashes["companies"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE09_GATE_IMMUTABLE", upstream_hashes["phase09_gate"] == file_sha256(p9_gate_path), {"sha256": upstream_hashes["phase09_gate"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE09_SNAPSHOT_IMMUTABLE", upstream_hashes["phase09_snapshot"] == file_sha256(p9_snapshot_path), {"sha256": upstream_hashes["phase09_snapshot"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE09_QUEUE_IMMUTABLE", upstream_hashes["phase09_queue"] == file_sha256(p9_queue_path), {"sha256": upstream_hashes["phase09_queue"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "SPARK_INPUT_IMMUTABLE", summary["spark_bundle_sha256"] == file_sha256(spark_input_path), {"sha256": summary["spark_bundle_sha256"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "REGION_REFERENCE_IMMUTABLE", summary["region_reference_sha256"] == file_sha256(region_input_path), {"sha256": summary["region_reference_sha256"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ONE_COMPLETION_GATE_PER_PHASE09_ROLE", completion_keys == phase09_keys and len(completion_gates) == len(p9_gates), {"phase09": len(p9_gates), "phase10": len(completion_gates)}))
        quality_checks.append(_quality(foundation, stage_run_id, "SPARK_EVIDENCE_IDS_UNIQUE", len({r.get('spark_geo_evidence_id') for r in spark_evidence}) == len(spark_evidence), {"rows": len(spark_evidence)}))
        quality_checks.append(_quality(foundation, stage_run_id, "ACCEPTED_SPARK_FINGERPRINTS_UNIQUE", len(set(accepted_fingerprints)) == len(accepted_fingerprints), {"accepted": len(accepted_spark)}))
        quality_checks.append(_quality(foundation, stage_run_id, "ACCEPTED_SPARK_EXACT_INN_MATCH", accepted_spark_company_ok, {"accepted": len(accepted_spark)}))
        quality_checks.append(_quality(foundation, stage_run_id, "SPARK_LEGAL_ADDRESS_REGISTRATION_ONLY", accepted_spark_roles_ok and summary["spark_to_headquarters_promotions"] == 0 and summary["spark_to_operation_promotions"] == 0, {"accepted": len(accepted_spark)}))
        quality_checks.append(_quality(foundation, stage_run_id, "VERIFIED_PROVIDER_CONFLICT_NOT_AUTO_SELECTED", no_conflict_snapshot, {"conflicts": summary["verified_provider_conflicts"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNKNOWN_REMAINS_UNKNOWN_WITHOUT_VERIFIED_EVIDENCE", unknown_preserved, {"unknown_preserved": summary["unknown_preserved"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "VERIFIED_SNAPSHOT_CANDIDATE_ONLY", snapshot_candidate_only, {"rows": len(verified_snapshot)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_SPARK_HQ_OPERATION_PROMOTION", no_hq_op_spark, {"rows": len(verified_snapshot)}))
        quality_checks.append(_quality(foundation, stage_run_id, "MANUAL_QUEUE_COMPLETE", queue_keys == expected_queue_keys, {"queue": len(queue), "expected": len(expected_queue_keys)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_SOURCE_RECORD_PROMOTIONS", summary["source_record_promotions"] == 0, {"count": summary["source_record_promotions"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_FAIL_FINDINGS", no_fail_findings, {"findings": len(findings)}))
        quality_checks.append(_quality(foundation, stage_run_id, "APPROVED_GEO_OUTPUTS_ZERO", summary["approved_geo_outputs"] == 0, {"approved_geo_outputs": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNAPPROVED_GEO_NOT_EXPOSED_TO_DESCRIPTION", summary["description_inputs_emitted"] == 0, {"description_inputs_emitted": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "BUDIBASE_WRITES_ZERO", summary["budibase_writes"] == 0, {"budibase_writes": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "FINAL_GEO_WRITES_ZERO", summary["final_geo_writes"] == 0, {"final_geo_writes": 0}))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")}))

        infrastructure_failed = any(q["status"] != "PASS" for q in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase10 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        write_json(stage_dir / "stage_manifest.json", stage_manifest(
            stage_run_id=stage_run_id, run_id=run_id, stage_name=STAGE_NAME,
            attempt=stage_row["attempt"], status=stage_status, code_version=code_version,
            config_hash=config_hash, policy_version=PHASE10_POLICY_VERSION,
            inputs=[company_art, p9_gate_art, p9_snapshot_art, p9_queue_art, spark_input_art, region_input_art],
            outputs=output_artifacts, stats=summary, quality_checks=quality_checks,
            error_summary=None if not infrastructure_failed else "infrastructure QG failed",
        ))
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "geo_verified_completion": summary,
            "quality_checks": quality_checks,
            "outputs": {role: str(path) for path, _, _, role, _, _ in specs},
        }
    finally:
        foundation.registry.close()



def append_phase10_shadow_v2(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    spark_geo_bundle_path: Path | None = None,
    spark_structure_bundle_path: Path,
    policy_path: Path | None = None,
    region_reference_path: Path | None = None,
    code_version: str = "v6-phase10-2.0.1-candidate-r1",
) -> dict:
    """Append the typed SPARK Structure V2 shadow contour.

    The frozen V1 append function above is intentionally not called or mutated.
    V2 preserves V1 LegalAddress -> REGISTRATION behavior and adds a separate
    immutable structural input whose eligible branch/subdivision records can
    yield OPERATION evidence only.
    """
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = (
        Path(policy_path).resolve()
        if policy_path else base / "policies" / "spark_geo_completion_policy_v2.json"
    )
    region_reference_path = (
        Path(region_reference_path).resolve()
        if region_reference_path
        else base / "references" / "regions_current_20260930" / "regions_reference_v1.csv"
    )
    spark_geo_bundle_path = (
        Path(spark_geo_bundle_path).resolve() if spark_geo_bundle_path else None
    )
    spark_structure_bundle_path = Path(spark_structure_bundle_path).resolve()
    policy = _load_policy(policy_path)

    if policy.get("policy_id") != "SPARK_GEO_EVIDENCE_COMPLETION_V2":
        raise ValueError("Phase10 V2 requires SPARK_GEO_EVIDENCE_COMPLETION_V2")
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase10 V2 requires shadow/non-routing mode")
    forbidden = [
        "network_enabled", "budibase_writes", "routing_changes",
        "write_final_facts", "approved_geo_output_enabled",
        "description_consumption_enabled",
    ]
    if any(policy.get(key) is not False for key in forbidden):
        raise ValueError("Phase10 V2 policy enables forbidden downstream behavior")
    if policy.get("spark_legal_address_supports_registration") is not True:
        raise ValueError("V2 must preserve LegalAddress -> REGISTRATION")
    if policy.get("spark_legal_address_supports_operation") is not False:
        raise ValueError("V2 must forbid LegalAddress -> OPERATION")
    if policy.get("spark_structural_operation_supports_operation") is not True:
        raise ValueError("V2 must explicitly permit structural -> OPERATION")

    structural_content_manifest_sha256 = structure_content_manifest_sha256(
        spark_structure_bundle_path
    )
    config_hash = stable_json_hash({
        "phase10": "verified_geo_evidence_completion_v2",
        "policy": policy,
        "region_reference_sha256": file_sha256(region_reference_path),
        "structural_content_manifest_sha256": structural_content_manifest_sha256,
    })
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one(
            "SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)
        )
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        company_art = _artifact(
            foundation, run_id, "05_company_resolution_shadow", "candidates"
        )
        p9_gate_art = _artifact(
            foundation, run_id, "09_geo_candidate_gate_adjudication_shadow", "gate"
        )
        p9_snapshot_art = _artifact(
            foundation, run_id, "09_geo_candidate_gate_adjudication_shadow",
            "candidate_snapshot",
        )
        p9_queue_art = _artifact(
            foundation, run_id, "09_geo_candidate_gate_adjudication_shadow",
            "adjudication_queue",
        )
        company_path = _artifact_path(runtime, company_art)
        p9_gate_path = _artifact_path(runtime, p9_gate_art)
        p9_snapshot_path = _artifact_path(runtime, p9_snapshot_art)
        p9_queue_path = _artifact_path(runtime, p9_queue_art)
        upstream_hashes = {
            "companies": file_sha256(company_path),
            "phase09_gate": file_sha256(p9_gate_path),
            "phase09_snapshot": file_sha256(p9_snapshot_path),
            "phase09_queue": file_sha256(p9_queue_path),
        }

        companies = _read_csv(company_path)
        p9_gates = _read_csv(p9_gate_path)
        p9_snapshot = _read_csv(p9_snapshot_path)
        p9_queue = _read_csv(p9_queue_path)

        stage_run_id = foundation.start_stage(
            run_id,
            STAGE_NAME,
            code_version=code_version,
            config_hash=config_hash,
            policy_version="SPARK_GEO_EVIDENCE_COMPLETION_V2",
        )
        stage_dir = foundation.stage_dir(stage_run_id)
        inputs_dir = stage_dir / "inputs"
        spark_input_path = _copy_input(
            spark_geo_bundle_path,
            inputs_dir / "spark_geo_bundle.csv",
            header=[
                "INN", "SparkID", "SparkSourceFile", "SparkReportActualDate",
                "SparkExtractionStatus", "SparkExtractionConfidence", "SparkRegion",
                "SparkRegionCode", "SparkCity", "SparkAddress", "SparkLatitude",
                "SparkLongitude",
            ],
        )
        structure_input_path = canonicalize_structure_input(
            spark_structure_bundle_path,
            inputs_dir / "spark_structure_bundle.zip",
        )
        region_input_path = _copy_input(
            region_reference_path,
            inputs_dir / "regions_reference_v1.csv",
        )

        spark_input_art_id = foundation.register_existing_artifact(
            spark_input_path,
            "SPARK_GEO_BUNDLE_INPUT",
            stage_run_id=stage_run_id,
            row_count=foundation.count_csv_rows(spark_input_path),
            schema_name="spark_geo_bundle",
            schema_version="1",
        )
        structure_input_art_id = foundation.register_existing_artifact(
            structure_input_path,
            "SPARK_STRUCTURE_BUNDLE_INPUT",
            stage_run_id=stage_run_id,
            row_count=None,
            schema_name="spark_structure_bundle",
            schema_version="1",
        )
        region_input_art_id = foundation.register_existing_artifact(
            region_input_path,
            "REGION_REFERENCE",
            stage_run_id=stage_run_id,
            row_count=foundation.count_csv_rows(region_input_path),
            schema_name="region_reference",
            schema_version="1",
        )
        spark_input_art = dict(foundation.registry.query_one(
            "SELECT * FROM artifacts WHERE artifact_id=?", (spark_input_art_id,)
        ))
        structure_input_art = dict(foundation.registry.query_one(
            "SELECT * FROM artifacts WHERE artifact_id=?", (structure_input_art_id,)
        ))
        region_input_art = dict(foundation.registry.query_one(
            "SELECT * FROM artifacts WHERE artifact_id=?", (region_input_art_id,)
        ))

        input_pairs = [
            (company_art, "company_candidates"),
            (p9_gate_art, "phase09_gate"),
            (p9_snapshot_art, "phase09_candidate_snapshot"),
            (p9_queue_art, "phase09_manual_queue"),
            (spark_input_art, "spark_geo_bundle"),
            (structure_input_art, "spark_structure_bundle"),
            (region_input_art, "region_reference"),
        ]
        for art, role in input_pairs:
            foundation.attach_input(stage_run_id, art["artifact_id"], role)

        spark_rows = read_spark_bundle(spark_input_path)
        ref = RegionReference.load(region_input_path)
        legal_evidence, legal_findings = normalize_spark_geo_evidence(
            spark_rows, companies, ref, policy
        )
        structure_bundle = parse_structure_bundle(structure_input_path)
        structural_evidence, structural_findings = (
            normalize_structural_operation_evidence(
                structure_bundle, companies, policy
            )
        )
        completion_gates, verified_snapshot, queue, completion_findings = (
            complete_verified_geo_v2(
                p9_gates,
                p9_snapshot,
                legal_evidence,
                structural_evidence,
                policy,
            )
        )
        findings = legal_findings + structural_findings + completion_findings
        combined_evidence = legal_evidence_to_v2(legal_evidence) + structural_evidence
        combined_evidence.sort(key=lambda row: (
            row.get("company_candidate_id", ""),
            row.get("semantic_role_claim", ""),
            row.get("spark_geo_evidence_id", ""),
        ))
        summary = summarize_v2(
            legal_evidence,
            structural_evidence,
            completion_gates,
            verified_snapshot,
            queue,
            findings,
            policy,
            structure_bundle.metrics,
        )
        structural_errors = [
            item for item in structure_bundle.diagnostics
            if item.severity == "ERROR"
        ]
        summary.update({
            "structural_error_count": len(structural_errors),
            "structural_error_policy": "FAIL_STAGE_PRESERVE_DIAGNOSTICS",
            "run_id": run_id,
            "stage_name": STAGE_NAME,
            "shadow_only": True,
            "input_company_candidates": len(companies),
            "input_phase09_gate_rows": len(p9_gates),
            "input_phase09_snapshot_rows": len(p9_snapshot),
            "input_phase09_queue_rows": len(p9_queue),
            "spark_bundle_sha256": file_sha256(spark_input_path),
            "spark_structure_bundle_sha256": file_sha256(structure_input_path),
            "spark_structure_content_manifest_sha256": (
                structural_content_manifest_sha256
            ),
            "region_reference_sha256": file_sha256(region_input_path),
        })

        outputs_dir = stage_dir / "outputs"
        evidence_path = outputs_dir / "spark_geo_evidence_v2.csv"
        structure_obs_path = outputs_dir / "spark_structure_observations.jsonl"
        structure_nodes_path = outputs_dir / "spark_structure_normalized_nodes.jsonl"
        structure_diag_path = outputs_dir / "spark_structure_diagnostics.json"
        structure_count_diag_path = outputs_dir / "spark_structure_count_mismatches.json"
        gate_path = outputs_dir / "geo_verified_completion_gate.csv"
        snapshot_path = outputs_dir / "geo_verified_candidate_snapshot.csv"
        queue_path = outputs_dir / "geo_verified_completion_queue.csv"
        findings_path = outputs_dir / "geo_verified_completion_findings.csv"
        summary_path = outputs_dir / "geo_verified_completion_summary.json"

        write_csv(evidence_path, combined_evidence, SPARK_EVIDENCE_FIELDS_V2)
        write_jsonl(structure_obs_path, structure_bundle.observations)
        write_jsonl(structure_nodes_path, structure_bundle.normalized_nodes)
        write_json(
            structure_diag_path,
            [asdict(item) for item in structure_bundle.diagnostics],
        )
        write_json(
            structure_count_diag_path,
            [asdict(item) for item in structure_bundle.count_diagnostics],
        )
        write_csv(gate_path, completion_gates, COMPLETION_GATE_FIELDS_V2)
        write_csv(snapshot_path, verified_snapshot, VERIFIED_SNAPSHOT_FIELDS_V2)
        write_csv(queue_path, queue, QUEUE_FIELDS_V2)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (evidence_path, "SPARK_GEO_EVIDENCE_V2", len(combined_evidence), "spark_geo_evidence", "spark_geo_evidence", "2"),
            (structure_obs_path, "SPARK_STRUCTURE_OBSERVATIONS", len(structure_bundle.observations), "spark_structure_observations", "spark_structure_observation", "1"),
            (structure_nodes_path, "SPARK_STRUCTURE_NORMALIZED_NODES", len(structure_bundle.normalized_nodes), "spark_structure_normalized_nodes", "spark_structure_normalized_node", "1"),
            (structure_diag_path, "SPARK_STRUCTURE_DIAGNOSTICS", None, "spark_structure_diagnostics", None, None),
            (structure_count_diag_path, "SPARK_STRUCTURE_COUNT_MISMATCHES", None, "spark_structure_count_mismatches", None, None),
            (gate_path, "GEO_VERIFIED_COMPLETION_GATE", len(completion_gates), "completion_gate", "geo_verified_completion_gate", "2"),
            (snapshot_path, "GEO_VERIFIED_CANDIDATE_SNAPSHOT", len(verified_snapshot), "verified_candidate_snapshot", "geo_verified_candidate_snapshot", "2"),
            (queue_path, "GEO_VERIFIED_COMPLETION_QUEUE", len(queue), "completion_queue", "geo_verified_completion_queue", "2"),
            (findings_path, "GEO_VERIFIED_COMPLETION_FINDINGS", len(findings), "findings", "geo_verified_completion_finding", "2"),
            (summary_path, "GEO_VERIFIED_COMPLETION_SUMMARY", None, "summary", "geo_verified_completion_summary", "2"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(
                path,
                artifact_type,
                stage_run_id=stage_run_id,
                row_count=row_count,
                schema_name=schema_name,
                schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one(
                "SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)
            )))

        phase09_keys = {
            (row.get("company_candidate_id", ""), row.get("semantic_role", ""))
            for row in p9_gates
        }
        completion_keys = {
            (row.get("company_candidate_id", ""), row.get("semantic_role", ""))
            for row in completion_gates
        }
        accepted_legal = [
            row for row in legal_evidence if row.get("evidence_status") == "ACCEPTED"
        ]
        accepted_structural = [
            row for row in structural_evidence
            if row.get("evidence_status") == "ACCEPTED"
        ]
        structural_snapshot_rows = [
            row for row in verified_snapshot
            if "SPARK_STRUCTURAL_OPERATION_LOCATION"
            in row.get("support_evidence_contracts_json", "")
        ]
        legal_to_operation = [
            row for row in verified_snapshot
            if row.get("semantic_role") == "OPERATION"
            and "SPARK_LEGAL_ADDRESS"
            in row.get("support_evidence_contracts_json", "")
        ]
        structural_to_hq = [
            row for row in verified_snapshot
            if row.get("semantic_role") == "HEADQUARTERS"
            and "SPARK_STRUCTURAL_OPERATION_LOCATION"
            in row.get("support_evidence_contracts_json", "")
        ]
        subsidiary_leaks = [
            row for row in structure_bundle.observations
            if row.normalized_relation_class == RelationClass.SUBSIDIARY.value
            and row.projection_eligibility
            != ProjectionEligibility.NOT_TARGET_COMPANY_LOCATION.value
        ]
        coowner_leaks = [
            row for row in structure_bundle.observations
            if row.normalized_relation_class == RelationClass.COOWNER.value
            and row.projection_eligibility
            != ProjectionEligibility.NOT_TARGET_COMPANY_LOCATION.value
        ]
        unknown_auto = [
            row for row in structure_bundle.observations
            if row.normalized_relation_class == RelationClass.UNKNOWN.value
            and row.projection_eligibility
            == ProjectionEligibility.AUTO_ELIGIBLE_CANDIDATE.value
        ]
        observation_ids = [
            row.structure_observation_id for row in structure_bundle.observations
        ]
        source_hash = hashlib.sha256(
            inspect.getsource(append_phase10_shadow).encode("utf-8")
        ).hexdigest()

        quality_checks = []
        def q(name: str, ok: bool, details: dict) -> None:
            quality_checks.append(
                _quality(foundation, stage_run_id, name, ok, details)
            )

        q("UPSTREAM_COMPANY_ARTIFACT_IMMUTABLE", upstream_hashes["companies"] == file_sha256(company_path), {"sha256": upstream_hashes["companies"]})
        q("UPSTREAM_PHASE09_GATE_IMMUTABLE", upstream_hashes["phase09_gate"] == file_sha256(p9_gate_path), {"sha256": upstream_hashes["phase09_gate"]})
        q("UPSTREAM_PHASE09_SNAPSHOT_IMMUTABLE", upstream_hashes["phase09_snapshot"] == file_sha256(p9_snapshot_path), {"sha256": upstream_hashes["phase09_snapshot"]})
        q("UPSTREAM_PHASE09_QUEUE_IMMUTABLE", upstream_hashes["phase09_queue"] == file_sha256(p9_queue_path), {"sha256": upstream_hashes["phase09_queue"]})
        q("STRUCTURAL_INPUT_IMMUTABLE", summary["spark_structure_bundle_sha256"] == file_sha256(structure_input_path), {"sha256": summary["spark_structure_bundle_sha256"]})
        q(
            "STRUCTURAL_CONTENT_MANIFEST_HASH_BOUND",
            summary["spark_structure_content_manifest_sha256"]
            == structure_content_manifest_sha256(structure_input_path),
            {"sha256": summary["spark_structure_content_manifest_sha256"]},
        )
        q("STRUCTURAL_ERROR_DIAGNOSTICS_ZERO", not structural_errors, {
            "error_count": len(structural_errors),
            "error_codes": sorted({item.code for item in structural_errors}),
            "policy": "FAIL_STAGE_PRESERVE_DIAGNOSTICS",
        })
        review_ids = {
            row["spark_geo_evidence_id"] for row in structural_evidence
            if row.get("evidence_status") == "REVIEW"
        }
        queued_review_ids = {
            value for row in queue
            for value in json.loads(row.get("spark_structure_evidence_ids_json") or "[]")
        }
        q("STRUCTURAL_REVIEW_QUEUE_COMPLETE", review_ids <= queued_review_ids, {
            "review_evidence_ids": len(review_ids),
            "queued_review_evidence_ids": len(queued_review_ids),
        })
        q("STRUCTURAL_OBSERVATION_IDS_UNIQUE", len(observation_ids) == len(set(observation_ids)), {"rows": len(observation_ids)})
        q("STRUCTURAL_PROVENANCE_COMPLETE", bool(summary["structural_provenance_complete"]), {"rows": summary["structural_observation_rows"]})
        q("ONE_COMPLETION_GATE_PER_PHASE09_ROLE", completion_keys == phase09_keys and len(completion_gates) == len(p9_gates), {"phase09": len(p9_gates), "phase10": len(completion_gates)})
        q("SPARK_LEGAL_ADDRESS_REGISTRATION_ONLY", all(row.get("semantic_role_claim") == "REGISTRATION" and row.get("evidence_type") == "SPARK_LEGAL_ADDRESS" for row in accepted_legal), {"accepted": len(accepted_legal)})
        q("SPARK_STRUCTURAL_OPERATION_LOCATION_OPERATION_ONLY", all(row.get("semantic_role_claim") == "OPERATION" and row.get("evidence_type") == "SPARK_STRUCTURAL_OPERATION_LOCATION" for row in accepted_structural), {"accepted": len(accepted_structural)})
        q("SPARK_LEGAL_ADDRESS_TO_OPERATION_ZERO", not legal_to_operation, {"rows": len(legal_to_operation)})
        q("SPARK_STRUCTURAL_TO_HEADQUARTERS_ZERO", not structural_to_hq, {"rows": len(structural_to_hq)})
        q("SUBSIDIARY_TO_PARENT_OPERATION_ZERO", not subsidiary_leaks and summary["prevented_subsidiary_leakage"] == summary["subsidiary_observations"], {"subsidiaries": summary["subsidiary_observations"]})
        q("COOWNER_TO_PARENT_OPERATION_ZERO", not coowner_leaks, {"coowners": summary["coowner_observations"]})
        q("UNKNOWN_STRUCTURAL_TYPE_AUTO_ELIGIBLE_ZERO", not unknown_auto, {"rows": len(unknown_auto)})
        q("OPERATION_VERIFIED_SNAPSHOT_CARDINALITY_PRESERVED", len(structural_snapshot_rows) == len(accepted_structural), {"accepted_evidence": len(accepted_structural), "snapshot_rows": len(structural_snapshot_rows)})
        q("EVIDENCE_TYPE_ROLE_CAPABILITY_ENFORCED", not legal_to_operation and not structural_to_hq, {})
        q("OLD_PHASE10_OUTPUT_REGRESSION_PASS", source_hash == PHASE10_V1_APPEND_SOURCE_SHA256, {"append_phase10_shadow_sha256": source_hash})
        q("HARD_XSD_EXTERNAL_DEPENDENCY_NON_BLOCKING", summary["xsd_validation_status"] in {"AVAILABLE", "BLOCKED_MISSING_COMMON_TYPES_XSD", "XSD_NOT_SUPPLIED"}, {"status": summary["xsd_validation_status"]})
        q("NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": 0})
        q("BUDIBASE_WRITES_ZERO", summary["budibase_writes"] == 0, {"budibase_writes": 0})
        q("FINAL_GEO_WRITES_ZERO", summary["final_geo_writes"] == 0, {"final_geo_writes": 0})
        q("ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": 0})
        q("SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")})

        failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if failed else "SUCCEEDED"
        foundation.finish_stage(
            stage_run_id,
            stage_status,
            None if not failed else "Phase10 V2 infrastructure QG failed",
        )
        foundation.set_run_status(
            run_id, "FAILED" if failed else prior_run_status
        )
        stage_row = dict(foundation.registry.query_one(
            "SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)
        ))
        write_json(stage_dir / "stage_manifest.json", stage_manifest(
            stage_run_id=stage_run_id,
            run_id=run_id,
            stage_name=STAGE_NAME,
            attempt=stage_row["attempt"],
            status=stage_status,
            code_version=code_version,
            config_hash=config_hash,
            policy_version="SPARK_GEO_EVIDENCE_COMPLETION_V2",
            inputs=[art for art, _ in input_pairs],
            outputs=output_artifacts,
            stats=summary,
            quality_checks=quality_checks,
            error_summary=None if not failed else "Phase10 V2 QG failed",
        ))
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one(
                "SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)
            ))["status"],
            "geo_verified_completion": summary,
            "quality_checks": quality_checks,
            "outputs": {
                role: str(path)
                for path, _, _, role, _, _ in specs
            },
            "contract_version": "V2",
        }
    finally:
        foundation.registry.close()

def run_phase10(
    input_file: Path,
    runtime: Path,
    ddl_path: Path,
    *,
    structural_policy_path: Path | None = None,
    taxonomy_policy_path: Path | None = None,
    taxonomy_reference_path: Path | None = None,
    dadata_policy_path: Path | None = None,
    response_bundle_path: Path | None = None,
    company_resolution_policy_path: Path | None = None,
    geo_evidence_policy_path: Path | None = None,
    geo_normalization_policy_path: Path | None = None,
    region_reference_path: Path | None = None,
    geo_semantic_policy_path: Path | None = None,
    geo_gate_policy_path: Path | None = None,
    spark_geo_bundle_path: Path | None = None,
    spark_geo_completion_policy_path: Path | None = None,
    spark_structure_bundle_path: Path | None = None,
    spark_geo_completion_policy_v2_path: Path | None = None,
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase09 = run_phase09(
        input_file, runtime, ddl_path,
        structural_policy_path=structural_policy_path,
        taxonomy_policy_path=taxonomy_policy_path,
        taxonomy_reference_path=taxonomy_reference_path,
        dadata_policy_path=dadata_policy_path,
        response_bundle_path=response_bundle_path,
        company_resolution_policy_path=company_resolution_policy_path,
        geo_evidence_policy_path=geo_evidence_policy_path,
        geo_normalization_policy_path=geo_normalization_policy_path,
        region_reference_path=region_reference_path,
        geo_semantic_policy_path=geo_semantic_policy_path,
        geo_gate_policy_path=geo_gate_policy_path,
        parent_run_id=parent_run_id,
        notes=notes,
    )
    if spark_structure_bundle_path is None:
        phase10 = append_phase10_shadow(
            phase09["phase09"]["run_id"], runtime, ddl_path,
            spark_geo_bundle_path=spark_geo_bundle_path,
            policy_path=spark_geo_completion_policy_path,
            region_reference_path=region_reference_path,
        )
    else:
        phase10 = append_phase10_shadow_v2(
            phase09["phase09"]["run_id"], runtime, ddl_path,
            spark_geo_bundle_path=spark_geo_bundle_path,
            spark_structure_bundle_path=spark_structure_bundle_path,
            policy_path=spark_geo_completion_policy_v2_path,
            region_reference_path=region_reference_path,
        )
    return {**phase09, "phase10": phase10}
