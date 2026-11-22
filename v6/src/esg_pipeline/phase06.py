from __future__ import annotations

import csv
import json
from pathlib import Path

from .foundation import Foundation
from .geo_evidence import collect_geo_evidence, summarize, write_csv, GEO_EVIDENCE_FIELDS, COVERAGE_FIELDS, FINDING_FIELDS
from .manifests import stage_manifest, write_json
from .phase05 import run_phase05
from .util import file_sha256, stable_json_hash

PHASE06_CODE_VERSION = "v6-phase06-1.0.0"
PHASE06_POLICY_VERSION = "GEO_EVIDENCE_SHADOW_V1"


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


def append_phase06_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    code_version: str = PHASE06_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "geo_evidence_policy_v1.json"
    policy = _load_policy(policy_path)
    forbidden = [
        "infer_headquarters_from_registration", "infer_operation_from_registration",
        "infer_operation_from_inn", "promote_legal_address_to_headquarters",
        "promote_legal_address_to_operation", "normalize_region_names",
        "split_operation_values",
    ]
    if policy.get("mode") != "shadow" or policy.get("gating") is not False or policy.get("network_enabled") is not False:
        raise ValueError("Phase06 requires offline shadow non-gating policy")
    if any(policy.get(key) is not False for key in forbidden):
        raise ValueError("Phase06 policy enables forbidden inference/normalization")

    config_hash = stable_json_hash({"phase06": "geo_evidence", "policy": policy})
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        upstream = _artifact(foundation, run_id, "05_company_resolution_shadow", "source_links")
        upstream_path = _artifact_path(runtime, upstream)
        upstream_sha = file_sha256(upstream_path)
        rows = _read_csv(upstream_path)

        stage_run_id = foundation.start_stage(
            run_id, "06_geo_evidence_shadow", code_version=code_version,
            config_hash=config_hash, policy_version=PHASE06_POLICY_VERSION,
        )
        foundation.attach_input(stage_run_id, upstream["artifact_id"], "company_source_links")
        stage_dir = foundation.stage_dir(stage_run_id)

        evidence, coverage, findings = collect_geo_evidence(rows, policy)
        summary = summarize(evidence, coverage, findings, policy)
        summary.update({"run_id": run_id, "stage_name": "06_geo_evidence_shadow", "shadow_only": True})

        outputs_dir = stage_dir / "outputs"
        evidence_path = outputs_dir / "geo_evidence.csv"
        coverage_path = outputs_dir / "geo_source_coverage.csv"
        findings_path = outputs_dir / "geo_evidence_findings.csv"
        summary_path = outputs_dir / "geo_evidence_summary.json"
        write_csv(evidence_path, evidence, GEO_EVIDENCE_FIELDS)
        write_csv(coverage_path, coverage, COVERAGE_FIELDS)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (evidence_path, "GEO_EVIDENCE", len(evidence), "evidence", "geo_evidence", "1"),
            (coverage_path, "GEO_SOURCE_COVERAGE", len(coverage), "coverage", "geo_source_coverage", "1"),
            (findings_path, "GEO_EVIDENCE_FINDINGS", len(findings), "findings", "geo_evidence_findings", "1"),
            (summary_path, "GEO_EVIDENCE_SUMMARY", None, "summary", "geo_evidence_summary", "1"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(
                path, artifact_type, stage_run_id=stage_run_id, row_count=row_count,
                schema_name=schema_name, schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        source_claims = [e for e in evidence if e.get("provider") == "SOURCE_RECORD"]
        dadata_claims = [e for e in evidence if e.get("provider") == "DADATA"]
        no_forbidden_source = all(e.get("source_field") in {"RegionRegistration", "RegionHeadOffice", "RegionOperation"} for e in source_claims)
        no_dadata_roles = all(not e.get("semantic_role_claim") for e in dadata_claims)
        no_inn_geo = all(e.get("source_field") != "INN" and e.get("evidence_type") != "INFERRED_FROM_INN" for e in evidence)
        source_ids = [e.get("geo_evidence_id") for e in source_claims]
        source_ids_unique = len(source_ids) == len(set(source_ids))
        dadata_ids = [e.get("geo_evidence_id") for e in dadata_claims]
        dadata_ids_unique = len(dadata_ids) == len(set(dadata_ids))

        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_ARTIFACT_IMMUTABLE", upstream_sha == file_sha256(upstream_path), {"sha256": upstream_sha}))
        quality_checks.append(_quality(foundation, stage_run_id, "SOURCE_RECORD_COVERAGE_CONSERVATION", len(rows) == len(coverage), {"input_rows": len(rows), "coverage_rows": len(coverage)}))
        quality_checks.append(_quality(foundation, stage_run_id, "SOURCE_GEO_FIELDS_ONLY", no_forbidden_source, {"allowed_fields": ["RegionRegistration", "RegionHeadOffice", "RegionOperation"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_DADATA_ROLE_PROMOTION", no_dadata_roles, {"dadata_evidence_rows": len(dadata_claims)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_INN_GEO_INFERENCE", no_inn_geo, {"rule": "INN never creates geographic evidence"}))
        quality_checks.append(_quality(foundation, stage_run_id, "SOURCE_EVIDENCE_IDS_UNIQUE", source_ids_unique, {"rows": len(source_ids), "unique": len(set(source_ids))}))
        quality_checks.append(_quality(foundation, stage_run_id, "DADATA_EVIDENCE_DEDUPLICATED", dadata_ids_unique, {"rows": len(dadata_ids), "unique": len(set(dadata_ids))}))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": summary["network_calls"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": summary["routing_changes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")}))
        quality_checks.append(_quality(foundation, stage_run_id, "FORBIDDEN_INFERENCE_COUNTS_ZERO", all(v == 0 for v in summary["forbidden_inference_counts"].values()), summary["forbidden_inference_counts"]))

        infrastructure_failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase06 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        write_json(
            stage_dir / "stage_manifest.json",
            stage_manifest(
                stage_run_id=stage_run_id, run_id=run_id, stage_name="06_geo_evidence_shadow",
                attempt=stage_row["attempt"], status=stage_status, code_version=code_version,
                config_hash=config_hash, policy_version=PHASE06_POLICY_VERSION,
                inputs=[upstream], outputs=output_artifacts, stats=summary,
                quality_checks=quality_checks,
                error_summary=None if not infrastructure_failed else "infrastructure QG failed",
            ),
        )
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "geo_evidence": summary,
            "quality_checks": quality_checks,
        }
    finally:
        foundation.registry.close()


def run_phase06(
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
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase05 = run_phase05(
        input_file, runtime, ddl_path,
        structural_policy_path=structural_policy_path,
        taxonomy_policy_path=taxonomy_policy_path,
        taxonomy_reference_path=taxonomy_reference_path,
        dadata_policy_path=dadata_policy_path,
        response_bundle_path=response_bundle_path,
        company_resolution_policy_path=company_resolution_policy_path,
        parent_run_id=parent_run_id,
        notes=notes,
    )
    phase06 = append_phase06_shadow(
        phase05["phase05"]["run_id"], runtime, ddl_path, policy_path=geo_evidence_policy_path,
    )
    return {**phase05, "phase06": phase06}
