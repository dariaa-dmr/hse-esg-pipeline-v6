from __future__ import annotations

import csv
import json
from pathlib import Path

from .foundation import Foundation
from .geo_semantics import (
    FACT_FIELDS, FINDING_FIELDS, RESOLUTION_FIELDS,
    resolve_geo_semantics, summarize, write_csv,
)
from .manifests import stage_manifest, write_json
from .phase07 import run_phase07
from .util import file_sha256, stable_json_hash

PHASE08_CODE_VERSION = "v6-phase08-1.0.0"
PHASE08_POLICY_VERSION = "GEO_SEMANTIC_RESOLUTION_SHADOW_V1"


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


def append_phase08_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    code_version: str = PHASE08_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "geo_semantic_resolution_policy_v1.json"
    policy = _load_policy(policy_path)

    forbidden_true = [
        "dadata_legal_address_supports_headquarters",
        "dadata_legal_address_supports_operation",
        "coordinates_create_roles",
        "infer_headquarters_from_registration",
        "infer_operation_from_registration",
        "infer_region_from_inn",
        "write_final_facts",
        "routing_changes",
    ]
    if policy.get("mode") != "shadow" or policy.get("gating") is not False or policy.get("network_enabled") is not False:
        raise ValueError("Phase08 requires offline shadow non-gating policy")
    if policy.get("dadata_legal_address_supports_registration") is not True:
        raise ValueError("Phase08 requires explicit direct Dadata legal-address -> registration semantics")
    if policy.get("allow_multiple_operation_locations") is not True or policy.get("unknown_is_preserved") is not True:
        raise ValueError("Phase08 requires multiple operation support and UNKNOWN preservation")
    if any(policy.get(key) is not False for key in forbidden_true):
        raise ValueError("Phase08 policy enables forbidden inference/write behavior")

    config_hash = stable_json_hash({"phase08": "geo_semantic_resolution", "policy": policy})
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        company_art = _artifact(foundation, run_id, "05_company_resolution_shadow", "candidates")
        location_art = _artifact(foundation, run_id, "07_geo_location_normalization_shadow", "location_candidates")
        link_art = _artifact(foundation, run_id, "07_geo_location_normalization_shadow", "evidence_links")
        company_path = _artifact_path(runtime, company_art)
        location_path = _artifact_path(runtime, location_art)
        link_path = _artifact_path(runtime, link_art)
        upstream_hashes = {
            "companies": file_sha256(company_path),
            "locations": file_sha256(location_path),
            "links": file_sha256(link_path),
        }
        companies = _read_csv(company_path)
        locations = _read_csv(location_path)
        links = _read_csv(link_path)

        stage_run_id = foundation.start_stage(
            run_id, "08_geo_semantic_resolution_shadow", code_version=code_version,
            config_hash=config_hash, policy_version=PHASE08_POLICY_VERSION,
        )
        foundation.attach_input(stage_run_id, company_art["artifact_id"], "company_candidates")
        foundation.attach_input(stage_run_id, location_art["artifact_id"], "location_candidates")
        foundation.attach_input(stage_run_id, link_art["artifact_id"], "location_evidence_links")
        stage_dir = foundation.stage_dir(stage_run_id)

        facts, resolutions, findings = resolve_geo_semantics(companies, locations, links, policy)
        summary = summarize(facts, resolutions, findings, policy)
        summary.update({
            "run_id": run_id,
            "stage_name": "08_geo_semantic_resolution_shadow",
            "shadow_only": True,
            "input_company_candidates": len(companies),
            "input_location_candidates": len(locations),
            "input_location_evidence_links": len(links),
        })

        outputs_dir = stage_dir / "outputs"
        facts_path = outputs_dir / "company_location_fact_candidates.csv"
        resolution_path = outputs_dir / "company_geo_role_resolution.csv"
        findings_path = outputs_dir / "geo_semantic_findings.csv"
        summary_path = outputs_dir / "geo_semantic_summary.json"
        write_csv(facts_path, facts, FACT_FIELDS)
        write_csv(resolution_path, resolutions, RESOLUTION_FIELDS)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (facts_path, "GEO_FACT_CANDIDATES", len(facts), "fact_candidates", "geo_fact_candidates", "1"),
            (resolution_path, "GEO_ROLE_RESOLUTION", len(resolutions), "role_resolution", "geo_role_resolution", "1"),
            (findings_path, "GEO_SEMANTIC_FINDINGS", len(findings), "findings", "geo_semantic_findings", "1"),
            (summary_path, "GEO_SEMANTIC_SUMMARY", None, "summary", "geo_semantic_summary", "1"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(
                path, artifact_type, stage_run_id=stage_run_id, row_count=row_count,
                schema_name=schema_name, schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        company_ids = {_s(r.get("company_candidate_id")) for r in companies if _s(r.get("company_candidate_id"))}
        fact_location_ids = {_s(r.get("location_candidate_id")) for r in facts}
        input_location_ids = {_s(r.get("location_candidate_id")) for r in locations}
        fact_ids = [_s(r.get("geo_fact_candidate_id")) for r in facts]
        resolution_keys = [(_s(r.get("company_candidate_id")), _s(r.get("semantic_role"))) for r in resolutions]
        expected_keys = {(cid, role) for cid in company_ids for role in ("REGISTRATION", "HEADQUARTERS", "OPERATION")}
        support_nonempty = all(json.loads(r.get("support_evidence_ids_json") or "[]") for r in facts)
        no_bad_dadata_roles = all(
            not (
                r.get("support_rule") == "DADATA_LEGAL_ADDRESS_DIRECT"
                and r.get("semantic_role") in {"HEADQUARTERS", "OPERATION"}
            ) for r in facts
        )
        no_coordinate_role_creation = all(r.get("support_rule") != "DADATA_COORDINATES_DIRECT" for r in facts)
        unknown_clean = all(
            not json.loads(r.get("fact_candidate_ids_json") or "[]")
            for r in resolutions if r.get("resolution_status") == "UNKNOWN"
        )
        operation_multi_not_conflict = all(
            not (r.get("semantic_role") == "OPERATION" and int(r.get("logical_location_count") or 0) > 1 and r.get("resolution_status") == "CONFLICT")
            for r in resolutions
        )

        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_COMPANY_ARTIFACT_IMMUTABLE", upstream_hashes["companies"] == file_sha256(company_path), {"sha256": upstream_hashes["companies"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_LOCATION_ARTIFACT_IMMUTABLE", upstream_hashes["locations"] == file_sha256(location_path), {"sha256": upstream_hashes["locations"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_LINK_ARTIFACT_IMMUTABLE", upstream_hashes["links"] == file_sha256(link_path), {"sha256": upstream_hashes["links"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "FACT_IDS_UNIQUE", len(fact_ids) == len(set(fact_ids)), {"rows": len(fact_ids), "unique": len(set(fact_ids))}))
        quality_checks.append(_quality(foundation, stage_run_id, "FACT_LOCATIONS_RESOLVE", fact_location_ids.issubset(input_location_ids), {"fact_locations": len(fact_location_ids), "input_locations": len(input_location_ids)}))
        quality_checks.append(_quality(foundation, stage_run_id, "FACTS_HAVE_DIRECT_EVIDENCE", support_nonempty, {"fact_candidates": len(facts)}))
        quality_checks.append(_quality(foundation, stage_run_id, "ONE_ROLE_RESOLUTION_PER_COMPANY", set(resolution_keys) == expected_keys and len(resolution_keys) == len(expected_keys), {"rows": len(resolution_keys), "expected": len(expected_keys)}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNKNOWN_HAS_NO_FACT_CANDIDATES", unknown_clean, {"unknown_rows": sum(1 for r in resolutions if r.get('resolution_status') == 'UNKNOWN')}))
        quality_checks.append(_quality(foundation, stage_run_id, "MULTIPLE_OPERATION_ALLOWED", operation_multi_not_conflict, {"multi_operation_rows": sum(1 for r in resolutions if r.get('semantic_role') == 'OPERATION' and int(r.get('logical_location_count') or 0) > 1)}))
        quality_checks.append(_quality(foundation, stage_run_id, "DADATA_LEGAL_ADDRESS_NOT_HQ_OR_OPERATION", no_bad_dadata_roles, {"rule": "Dadata legal address may directly support REGISTRATION only"}))
        quality_checks.append(_quality(foundation, stage_run_id, "COORDINATES_NEVER_CREATE_ROLE", no_coordinate_role_creation, {"rule": "coordinate evidence is contextual only"}))
        quality_checks.append(_quality(foundation, stage_run_id, "FORBIDDEN_INFERENCE_COUNTS_ZERO", all(v == 0 for v in summary["forbidden_inference_counts"].values()), summary["forbidden_inference_counts"]))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": summary["network_calls"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": summary["routing_changes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "FINAL_ROLE_WRITES_ZERO", summary["final_role_writes"] == 0, {"final_role_writes": summary["final_role_writes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")}))

        infrastructure_failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase08 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        write_json(
            stage_dir / "stage_manifest.json",
            stage_manifest(
                stage_run_id=stage_run_id, run_id=run_id, stage_name="08_geo_semantic_resolution_shadow",
                attempt=stage_row["attempt"], status=stage_status, code_version=code_version,
                config_hash=config_hash, policy_version=PHASE08_POLICY_VERSION,
                inputs=[company_art, location_art, link_art], outputs=output_artifacts, stats=summary,
                quality_checks=quality_checks,
                error_summary=None if not infrastructure_failed else "infrastructure QG failed",
            ),
        )
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "geo_semantics": summary,
            "quality_checks": quality_checks,
        }
    finally:
        foundation.registry.close()


def _s(value: object) -> str:
    return str(value or "").strip()


def run_phase08(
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
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase07 = run_phase07(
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
        parent_run_id=parent_run_id,
        notes=notes,
    )
    phase08 = append_phase08_shadow(
        phase07["phase07"]["run_id"], runtime, ddl_path,
        policy_path=geo_semantic_policy_path,
    )
    return {**phase07, "phase08": phase08}
