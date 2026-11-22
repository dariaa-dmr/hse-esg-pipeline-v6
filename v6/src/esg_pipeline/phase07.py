from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

from .foundation import Foundation
from .geo_normalization import (
    FINDING_FIELDS, LINK_FIELDS, LOCATION_FIELDS,
    RegionReference, normalize_geo_evidence, summarize, write_csv,
)
from .manifests import stage_manifest, write_json
from .phase06 import run_phase06
from .util import file_sha256, stable_json_hash

PHASE07_CODE_VERSION = "v6-phase07-1.0.0"
PHASE07_POLICY_VERSION = "GEO_LOCATION_NORMALIZATION_SHADOW_V1"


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


def append_phase07_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    region_reference_path: Path | None = None,
    code_version: str = PHASE07_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "geo_location_normalization_policy_v1.json"
    region_reference_path = Path(region_reference_path).resolve() if region_reference_path else base / "references" / "regions_current_20260930" / "regions_reference_v1.csv"
    policy = _load_policy(policy_path)

    forbidden_true = [
        "fuzzy_matching", "infer_region_from_inn", "infer_headquarters_from_registration",
        "infer_operation_from_registration", "promote_legal_address_to_headquarters",
        "promote_legal_address_to_operation", "assign_final_roles", "merge_region_and_address_candidates",
    ]
    if policy.get("mode") != "shadow" or policy.get("gating") is not False or policy.get("network_enabled") is not False:
        raise ValueError("Phase07 requires offline shadow non-gating policy")
    if any(policy.get(key) is not False for key in forbidden_true):
        raise ValueError("Phase07 policy enables forbidden inference/fuzzy/role behavior")
    if not region_reference_path.exists():
        raise FileNotFoundError(region_reference_path)

    config_hash = stable_json_hash({
        "phase07": "geo_location_normalization",
        "policy": policy,
        "region_reference_sha256": file_sha256(region_reference_path),
    })
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        upstream = _artifact(foundation, run_id, "06_geo_evidence_shadow", "evidence")
        upstream_path = _artifact_path(runtime, upstream)
        upstream_sha = file_sha256(upstream_path)
        evidence_rows = _read_csv(upstream_path)

        stage_run_id = foundation.start_stage(
            run_id, "07_geo_location_normalization_shadow", code_version=code_version,
            config_hash=config_hash, policy_version=PHASE07_POLICY_VERSION,
        )
        foundation.attach_input(stage_run_id, upstream["artifact_id"], "geo_evidence")
        stage_dir = foundation.stage_dir(stage_run_id)

        # Snapshot the explicit reference into the immutable run so the normalization can be reproduced later.
        inputs_dir = stage_dir / "inputs"
        inputs_dir.mkdir(exist_ok=True)
        ref_snapshot = inputs_dir / "regions_reference_v1.csv"
        shutil.copy2(region_reference_path, ref_snapshot)
        ref_artifact_id = foundation.register_existing_artifact(
            ref_snapshot, "REGION_REFERENCE_SNAPSHOT", stage_run_id=stage_run_id,
            row_count=Foundation.count_csv_rows(ref_snapshot), schema_name="region_reference", schema_version="1",
        )
        foundation.attach_input(stage_run_id, ref_artifact_id, "region_reference")
        ref_artifact = dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (ref_artifact_id,)))

        ref = RegionReference.load(ref_snapshot)
        candidates, links, findings = normalize_geo_evidence(evidence_rows, ref, policy)
        summary = summarize(candidates, links, findings, policy)
        summary.update({
            "run_id": run_id,
            "stage_name": "07_geo_location_normalization_shadow",
            "shadow_only": True,
            "input_geo_evidence_rows": len(evidence_rows),
            "region_reference_rows": len(ref.rows),
            "region_reference_sha256": file_sha256(ref_snapshot),
        })

        outputs_dir = stage_dir / "outputs"
        candidates_path = outputs_dir / "locations_candidate.csv"
        links_path = outputs_dir / "location_evidence_links.csv"
        findings_path = outputs_dir / "geo_normalization_findings.csv"
        summary_path = outputs_dir / "geo_normalization_summary.json"
        write_csv(candidates_path, candidates, LOCATION_FIELDS)
        write_csv(links_path, links, LINK_FIELDS)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (candidates_path, "GEO_LOCATION_CANDIDATES", len(candidates), "location_candidates", "geo_location_candidates", "1"),
            (links_path, "GEO_LOCATION_EVIDENCE_LINKS", len(links), "evidence_links", "geo_location_evidence_links", "1"),
            (findings_path, "GEO_NORMALIZATION_FINDINGS", len(findings), "findings", "geo_normalization_findings", "1"),
            (summary_path, "GEO_NORMALIZATION_SUMMARY", None, "summary", "geo_normalization_summary", "1"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(
                path, artifact_type, stage_run_id=stage_run_id, row_count=row_count,
                schema_name=schema_name, schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        canonical_regions = {r.region_name for r in ref.by_code.values()}
        normalized_regions_valid = all(
            (not c.get("normalized_region")) or c.get("normalized_region") in canonical_regions
            for c in candidates
        )
        candidate_ids = [c.get("location_candidate_id") for c in candidates]
        link_candidate_ids = {l.get("location_candidate_id") for l in links}
        all_links_resolve = all(cid in set(candidate_ids) for cid in link_candidate_ids)
        no_final_role_fields = all("semantic_role" not in c and "role" not in c for c in candidates)
        no_inn_derivation = all("INN" not in (l.get("relationship_type") or "") for l in links)
        valid_coords = True
        for c in candidates:
            if c.get("coordinate_status") == "VALID":
                try:
                    lat, lon = float(c["latitude"]), float(c["longitude"])
                    valid_coords = valid_coords and -90 <= lat <= 90 and -180 <= lon <= 180
                except Exception:
                    valid_coords = False
        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_ARTIFACT_IMMUTABLE", upstream_sha == file_sha256(upstream_path), {"sha256": upstream_sha}))
        quality_checks.append(_quality(foundation, stage_run_id, "REGION_REFERENCE_SNAPSHOT_HASHED", file_sha256(ref_snapshot) == ref_artifact["sha256"], {"sha256": ref_artifact["sha256"], "rows": len(ref.rows)}))
        quality_checks.append(_quality(foundation, stage_run_id, "LOCATION_CANDIDATE_IDS_UNIQUE", len(candidate_ids) == len(set(candidate_ids)), {"rows": len(candidate_ids), "unique": len(set(candidate_ids))}))
        quality_checks.append(_quality(foundation, stage_run_id, "EVIDENCE_LINKS_RESOLVE", all_links_resolve, {"links": len(links), "candidate_ids": len(candidate_ids)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NORMALIZED_REGIONS_IN_REFERENCE", normalized_regions_valid, {"normalized_candidates": sum(1 for c in candidates if c.get("normalized_region"))}))
        quality_checks.append(_quality(foundation, stage_run_id, "VALID_COORDINATES_IN_RANGE", valid_coords, {"valid_coordinate_candidates": summary["valid_coordinate_candidates"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_FINAL_ROLE_ASSIGNMENT", no_final_role_fields, {"rule": "Phase07 creates locations, not Company+Location+Role facts"}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_INN_GEO_INFERENCE", no_inn_derivation, {"rule": "INN never creates or normalizes a location"}))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": summary["network_calls"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": summary["routing_changes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")}))
        quality_checks.append(_quality(foundation, stage_run_id, "FORBIDDEN_INFERENCE_COUNTS_ZERO", all(v == 0 for v in summary["forbidden_inference_counts"].values()), summary["forbidden_inference_counts"]))

        infrastructure_failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase07 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        manifest_inputs = [upstream, ref_artifact]
        write_json(
            stage_dir / "stage_manifest.json",
            stage_manifest(
                stage_run_id=stage_run_id, run_id=run_id, stage_name="07_geo_location_normalization_shadow",
                attempt=stage_row["attempt"], status=stage_status, code_version=code_version,
                config_hash=config_hash, policy_version=PHASE07_POLICY_VERSION,
                inputs=manifest_inputs, outputs=output_artifacts, stats=summary,
                quality_checks=quality_checks,
                error_summary=None if not infrastructure_failed else "infrastructure QG failed",
            ),
        )
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "geo_normalization": summary,
            "quality_checks": quality_checks,
        }
    finally:
        foundation.registry.close()


def run_phase07(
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
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase06 = run_phase06(
        input_file, runtime, ddl_path,
        structural_policy_path=structural_policy_path,
        taxonomy_policy_path=taxonomy_policy_path,
        taxonomy_reference_path=taxonomy_reference_path,
        dadata_policy_path=dadata_policy_path,
        response_bundle_path=response_bundle_path,
        company_resolution_policy_path=company_resolution_policy_path,
        geo_evidence_policy_path=geo_evidence_policy_path,
        parent_run_id=parent_run_id,
        notes=notes,
    )
    phase07 = append_phase07_shadow(
        phase06["phase06"]["run_id"], runtime, ddl_path,
        policy_path=geo_normalization_policy_path, region_reference_path=region_reference_path,
    )
    return {**phase06, "phase07": phase07}
