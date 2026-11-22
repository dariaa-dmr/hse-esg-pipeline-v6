from __future__ import annotations

import csv
import json
from pathlib import Path

from .foundation import Foundation
from .geo_gate import (
    GATE_FIELDS, SNAPSHOT_FIELDS, QUEUE_FIELDS, ADJUDICATION_TEMPLATE_FIELDS, FINDING_FIELDS,
    gate_geo_candidates, summarize_gate, write_csv,
)
from .manifests import stage_manifest, write_json
from .phase08 import run_phase08
from .util import file_sha256, stable_json_hash

PHASE09_CODE_VERSION = "v6-phase09-1.1.0"
PHASE09_POLICY_VERSION = "GEO_CANDIDATE_GATE_ADJUDICATION_V2"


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


def append_phase09_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    code_version: str = PHASE09_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "geo_candidate_gate_policy_v2.json"
    policy = _load_policy(policy_path)

    forbidden_true = [
        "network_enabled", "budibase_writes", "routing_changes", "write_final_facts",
        "auto_resolve_conflicts", "auto_promote_review", "auto_fill_unknown",
    ]
    if policy.get("mode") != "shadow" or policy.get("gating") is not False or policy.get("candidate_gate") is not True:
        raise ValueError("Phase09 requires shadow candidate gate without pipeline routing")
    if policy.get("unknown_is_preserved") is not True or policy.get("allow_multiple_operation_candidates") is not True:
        raise ValueError("Phase09 requires UNKNOWN preservation and multiple operation support")
    if any(policy.get(key) is not False for key in forbidden_true):
        raise ValueError("Phase09 policy enables forbidden automatic/final behavior")
    if policy.get("description_consumption_enabled") is not False:
        raise ValueError("Phase09 candidate GEO must not be exposed to description consumption")
    if policy.get("description_requires_approved_geo") is not True:
        raise ValueError("Descriptions must require approved GEO facts")
    if policy.get("approved_geo_output_enabled") is not False:
        raise ValueError("Phase09 must not emit approved GEO outputs")
    if policy.get("verified_source_priority_enabled") is not True:
        raise ValueError("Phase09 V2 requires verified-source priority")
    if policy.get("unverified_source_auto_eligible") is not False:
        raise ValueError("Unverified source evidence must not be auto-eligible")
    if policy.get("unverified_cannot_create_conflict_against_trusted") is not True:
        raise ValueError("Unverified source evidence must not conflict against verified evidence")
    if policy.get("trusted_provider_conflict_requires_manual") is not True:
        raise ValueError("Conflicts among verified providers must remain manual")

    config_hash = stable_json_hash({"phase09": "geo_candidate_gate_adjudication", "policy": policy})
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        fact_art = _artifact(foundation, run_id, "08_geo_semantic_resolution_shadow", "fact_candidates")
        resolution_art = _artifact(foundation, run_id, "08_geo_semantic_resolution_shadow", "role_resolution")
        semantic_finding_art = _artifact(foundation, run_id, "08_geo_semantic_resolution_shadow", "findings")
        fact_path = _artifact_path(runtime, fact_art)
        resolution_path = _artifact_path(runtime, resolution_art)
        semantic_finding_path = _artifact_path(runtime, semantic_finding_art)
        upstream_hashes = {
            "facts": file_sha256(fact_path),
            "resolutions": file_sha256(resolution_path),
            "semantic_findings": file_sha256(semantic_finding_path),
        }
        facts = _read_csv(fact_path)
        resolutions = _read_csv(resolution_path)
        semantic_findings = _read_csv(semantic_finding_path)

        stage_run_id = foundation.start_stage(
            run_id, "09_geo_candidate_gate_adjudication_shadow", code_version=code_version,
            config_hash=config_hash, policy_version=PHASE09_POLICY_VERSION,
        )
        foundation.attach_input(stage_run_id, fact_art["artifact_id"], "phase08_fact_candidates")
        foundation.attach_input(stage_run_id, resolution_art["artifact_id"], "phase08_role_resolution")
        foundation.attach_input(stage_run_id, semantic_finding_art["artifact_id"], "phase08_semantic_findings")
        stage_dir = foundation.stage_dir(stage_run_id)

        gates, snapshot, queue, templates, findings = gate_geo_candidates(facts, resolutions, semantic_findings, policy)
        summary = summarize_gate(gates, snapshot, queue, findings, policy)
        summary.update({
            "run_id": run_id,
            "stage_name": "09_geo_candidate_gate_adjudication_shadow",
            "shadow_only": True,
            "input_phase08_fact_candidates": len(facts),
            "input_phase08_role_resolution_rows": len(resolutions),
            "input_phase08_semantic_findings": len(semantic_findings),
            "approved_geo_outputs": 0,
            "description_inputs_emitted": 0,
            "unapproved_geo_exposed_to_description": 0,
        })

        outputs_dir = stage_dir / "outputs"
        gate_path = outputs_dir / "geo_candidate_gate.csv"
        snapshot_path = outputs_dir / "geo_candidate_snapshot.csv"
        queue_path = outputs_dir / "geo_adjudication_queue.csv"
        template_path = outputs_dir / "geo_adjudication_decision_template.csv"
        findings_path = outputs_dir / "geo_gate_findings.csv"
        summary_path = outputs_dir / "geo_gate_summary.json"
        write_csv(gate_path, gates, GATE_FIELDS)
        write_csv(snapshot_path, snapshot, SNAPSHOT_FIELDS)
        write_csv(queue_path, queue, QUEUE_FIELDS)
        write_csv(template_path, templates, ADJUDICATION_TEMPLATE_FIELDS)
        write_csv(findings_path, findings, FINDING_FIELDS)
        write_json(summary_path, summary)

        specs = [
            (gate_path, "GEO_CANDIDATE_GATE", len(gates), "gate", "geo_candidate_gate", "2"),
            (snapshot_path, "GEO_CANDIDATE_SNAPSHOT", len(snapshot), "candidate_snapshot", "geo_candidate_snapshot", "2"),
            (queue_path, "GEO_ADJUDICATION_QUEUE", len(queue), "adjudication_queue", "geo_adjudication_queue", "2"),
            (template_path, "GEO_ADJUDICATION_TEMPLATE", len(templates), "adjudication_template", "geo_adjudication_template", "2"),
            (findings_path, "GEO_GATE_FINDINGS", len(findings), "findings", "geo_gate_finding", "2"),
            (summary_path, "GEO_GATE_SUMMARY", None, "summary", "geo_gate_summary", "2"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in specs:
            artifact_id = foundation.register_existing_artifact(
                path, artifact_type, stage_run_id=stage_run_id, row_count=row_count,
                schema_name=schema_name, schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        resolution_keys = [(r.get("company_candidate_id", ""), r.get("semantic_role", "")) for r in resolutions]
        gate_keys = [(r.get("company_candidate_id", ""), r.get("semantic_role", "")) for r in gates]
        fact_ids = {r.get("geo_fact_candidate_id", "") for r in facts}
        fact_by_id = {r.get("geo_fact_candidate_id", ""): r for r in facts}
        snapshot_fact_ids = {r.get("geo_fact_candidate_id", "") for r in snapshot}
        gates_by_key = {(r.get("company_candidate_id", ""), r.get("semantic_role", "")): r for r in gates}
        snapshot_by_key = {}
        for r in snapshot:
            snapshot_by_key.setdefault((r.get("company_candidate_id", ""), r.get("semantic_role", "")), []).append(r)
        queue_keys = {(r.get("company_candidate_id", ""), r.get("semantic_role", "")) for r in queue}
        manual_statuses = {"MANUAL_VERIFICATION_REQUIRED", "MANUAL_REVIEW_REQUIRED", "MANUAL_ADJUDICATION_REQUIRED"}
        eligible_statuses = {"AUTO_ELIGIBLE_VERIFIED", "VERIFIED_SOURCE_PREFERRED"}
        manual_expected = {
            (g.get("company_candidate_id", ""), g.get("semantic_role", ""))
            for g in gates if g.get("gate_status") in manual_statuses
        }
        no_blocked_snapshot = all(
            not snapshot_by_key.get(key)
            for key, gate in gates_by_key.items()
            if gate.get("gate_status") not in eligible_statuses
        )
        verified_snapshot_complete = all(
            {r.get("geo_fact_candidate_id") for r in snapshot_by_key.get(key, [])}
            == set(json.loads(gate.get("eligible_fact_candidate_ids_json") or "[]"))
            for key, gate in gates_by_key.items()
            if gate.get("gate_status") in eligible_statuses
        )
        trusted_providers = {str(v).upper() for v in policy.get("trusted_providers", [])}
        snapshot_verified_only = all(
            bool({str(v).upper() for v in json.loads((fact_by_id.get(fid) or {}).get("support_providers_json") or "[]")} & trusted_providers)
            for fid in snapshot_fact_ids
        )
        suppressed_ids = {fid for g in gates for fid in json.loads(g.get("suppressed_fact_candidate_ids_json") or "[]")}
        unverified_not_snapshot = not bool(suppressed_ids & snapshot_fact_ids)
        unknown_clean = all(
            gate.get("candidate_snapshot_included") == "0" and gate.get("adjudication_required") == "0"
            for gate in gates if gate.get("phase08_resolution_status") == "UNKNOWN"
        )
        reviews_blocked = all(
            gate.get("gate_status") == "MANUAL_REVIEW_REQUIRED" and gate.get("candidate_snapshot_included") == "0"
            for gate in gates if gate.get("phase08_resolution_status") == "REVIEW"
        )
        source_priority_compliant = all(
            (len(json.loads(g.get("trusted_fact_candidate_ids_json") or "[]")) != 1)
            or g.get("gate_status") == "VERIFIED_SOURCE_PREFERRED"
            for g in gates if g.get("phase08_resolution_status") == "CONFLICT"
        )
        trusted_conflicts_blocked = all(
            len(json.loads(g.get("trusted_fact_candidate_ids_json") or "[]")) < 2
            or (g.get("gate_status") == "MANUAL_ADJUDICATION_REQUIRED" and g.get("candidate_snapshot_included") == "0")
            for g in gates if g.get("phase08_resolution_status") == "CONFLICT"
        )
        unverified_only_requires_verification = all(
            bool(json.loads(g.get("trusted_fact_candidate_ids_json") or "[]"))
            or not json.loads(g.get("phase08_fact_candidate_ids_json") or "[]")
            or g.get("phase08_resolution_status") in {"UNKNOWN", "REVIEW"}
            or g.get("gate_status") == "MANUAL_VERIFICATION_REQUIRED"
            for g in gates
        )
        templates_blank = all(
            not any(r.get(k, "").strip() for k in (
                "adjudication_action", "selected_fact_candidate_ids_json", "decision_reason",
                "adjudicator", "decision_timestamp", "decision_source",
            )) for r in templates
        )
        operation_multi_preserved = all(
            len(snapshot_by_key.get(key, [])) == len(json.loads(gate.get("eligible_fact_candidate_ids_json") or "[]"))
            for key, gate in gates_by_key.items()
            if gate.get("semantic_role") == "OPERATION"
            and gate.get("gate_status") in eligible_statuses
            and int(gate.get("logical_location_count") or 0) > 1
        )
        forbidden_description_tokens = {"DESCRIPTION_INPUT", "APPROVED_GEO", "FINAL_GEO"}
        emitted_surface = {f"{artifact_type}:{role}".upper() for _, artifact_type, _, role, _, _ in specs}
        unapproved_geo_not_exposed_to_description = (
            policy.get("description_consumption_enabled") is False
            and policy.get("description_requires_approved_geo") is True
            and policy.get("approved_geo_output_enabled") is False
            and summary.get("approved_geo_outputs") == 0
            and summary.get("description_inputs_emitted") == 0
            and summary.get("unapproved_geo_exposed_to_description") == 0
            and not any(any(token in emitted for token in forbidden_description_tokens) for emitted in emitted_surface)
        )

        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE08_FACTS_IMMUTABLE", upstream_hashes["facts"] == file_sha256(fact_path), {"sha256": upstream_hashes["facts"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE08_RESOLUTIONS_IMMUTABLE", upstream_hashes["resolutions"] == file_sha256(resolution_path), {"sha256": upstream_hashes["resolutions"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_PHASE08_FINDINGS_IMMUTABLE", upstream_hashes["semantic_findings"] == file_sha256(semantic_finding_path), {"sha256": upstream_hashes["semantic_findings"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ONE_GATE_ROW_PER_PHASE08_ROLE_RESOLUTION", len(gate_keys) == len(resolution_keys) and set(gate_keys) == set(resolution_keys), {"phase08_rows": len(resolution_keys), "gate_rows": len(gate_keys)}))
        quality_checks.append(_quality(foundation, stage_run_id, "SNAPSHOT_FACTS_ARE_PHASE08_FACTS", snapshot_fact_ids.issubset(fact_ids), {"snapshot_fact_ids": len(snapshot_fact_ids), "phase08_fact_ids": len(fact_ids)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NON_ELIGIBLE_ROWS_NEVER_ENTER_SNAPSHOT", no_blocked_snapshot, {"non_eligible_gate_rows": sum(1 for g in gates if g.get('gate_status') not in eligible_statuses)}))
        quality_checks.append(_quality(foundation, stage_run_id, "VERIFIED_SNAPSHOT_COMPLETE", verified_snapshot_complete, {"eligible_gate_rows": sum(1 for g in gates if g.get('gate_status') in eligible_statuses)}))
        quality_checks.append(_quality(foundation, stage_run_id, "SNAPSHOT_VERIFIED_PROVIDERS_ONLY", snapshot_verified_only, {"snapshot_rows": len(snapshot), "trusted_providers": sorted(trusted_providers)}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNVERIFIED_FACTS_EXCLUDED_FROM_SNAPSHOT", unverified_not_snapshot, {"suppressed_fact_candidates": len(suppressed_ids)}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNKNOWN_PRESERVED", unknown_clean, {"unknown_rows": sum(1 for g in gates if g.get('phase08_resolution_status') == 'UNKNOWN')}))
        quality_checks.append(_quality(foundation, stage_run_id, "VERIFIED_SOURCE_PRIORITY_APPLIED", source_priority_compliant, {"phase08_conflicts": sum(1 for g in gates if g.get('phase08_resolution_status') == 'CONFLICT'), "source_tier_overrides": summary.get('source_tier_overrides_applied',0)}))
        quality_checks.append(_quality(foundation, stage_run_id, "TRUSTED_PROVIDER_CONFLICTS_REQUIRE_MANUAL_ADJUDICATION", trusted_conflicts_blocked, {"manual_adjudication_rows": summary.get('manual_adjudication_rows',0)}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNVERIFIED_ONLY_REQUIRES_VERIFICATION", unverified_only_requires_verification, {"manual_verification_rows": summary.get('manual_verification_rows',0)}))
        quality_checks.append(_quality(foundation, stage_run_id, "REVIEWS_REQUIRE_MANUAL_REVIEW", reviews_blocked, {"review_rows": sum(1 for g in gates if g.get('phase08_resolution_status') == 'REVIEW')}))
        quality_checks.append(_quality(foundation, stage_run_id, "ADJUDICATION_QUEUE_EXACT", queue_keys == manual_expected and len(queue) == len(manual_expected), {"queue_rows": len(queue), "expected": len(manual_expected)}))
        quality_checks.append(_quality(foundation, stage_run_id, "ADJUDICATION_TEMPLATE_BLANK", templates_blank and len(templates) == len(queue), {"template_rows": len(templates), "queue_rows": len(queue)}))
        quality_checks.append(_quality(foundation, stage_run_id, "MULTIPLE_OPERATION_CANDIDATES_PRESERVED", operation_multi_preserved, {"multi_operation_eligible_rows": sum(1 for g in gates if g.get('semantic_role') == 'OPERATION' and g.get('gate_status') in eligible_statuses and int(g.get('logical_location_count') or 0) > 1)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_GATE_INPUT_INCONSISTENCY", not findings, {"gate_findings": len(findings)}))
        quality_checks.append(_quality(foundation, stage_run_id, "TRUSTED_CONFLICTS_AUTO_RESOLVED_ZERO", summary["trusted_conflicts_auto_resolved"] == 0, {"trusted_conflicts_auto_resolved": summary["trusted_conflicts_auto_resolved"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "AUTO_PROMOTED_REVIEW_ZERO", summary["auto_promoted_review"] == 0, {"auto_promoted_review": summary["auto_promoted_review"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "UNKNOWN_FILLED_ZERO", summary["unknown_filled"] == 0, {"unknown_filled": summary["unknown_filled"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "MANUAL_DECISIONS_APPLIED_ZERO", summary["manual_decisions_applied"] == 0, {"manual_decisions_applied": summary["manual_decisions_applied"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "FINAL_FACT_WRITES_ZERO", summary["final_fact_writes"] == 0, {"final_fact_writes": summary["final_fact_writes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": summary["network_calls"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "BUDIBASE_WRITES_ZERO", summary["budibase_writes"] == 0, {"budibase_writes": summary["budibase_writes"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROUTING_CHANGES_ZERO", summary["routing_changes"] == 0, {"routing_changes": summary["routing_changes"]}))
        quality_checks.append(_quality(
            foundation, stage_run_id, "UNAPPROVED_GEO_NOT_EXPOSED_TO_DESCRIPTION",
            unapproved_geo_not_exposed_to_description,
            {
                "description_consumption_enabled": policy.get("description_consumption_enabled"),
                "description_requires_approved_geo": policy.get("description_requires_approved_geo"),
                "approved_geo_output_enabled": policy.get("approved_geo_output_enabled"),
                "approved_geo_outputs": summary.get("approved_geo_outputs"),
                "description_inputs_emitted": summary.get("description_inputs_emitted"),
                "unapproved_geo_exposed_to_description": summary.get("unapproved_geo_exposed_to_description"),
                "emitted_surface": sorted(emitted_surface),
            },
        ))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_CANDIDATE_GATE_ONLY", policy.get("mode") == "shadow" and policy.get("gating") is False and policy.get("candidate_gate") is True, {"policy_id": policy.get("policy_id")}))

        infrastructure_failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase09 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        write_json(
            stage_dir / "stage_manifest.json",
            stage_manifest(
                stage_run_id=stage_run_id, run_id=run_id, stage_name="09_geo_candidate_gate_adjudication_shadow",
                attempt=stage_row["attempt"], status=stage_status, code_version=code_version,
                config_hash=config_hash, policy_version=PHASE09_POLICY_VERSION,
                inputs=[fact_art, resolution_art, semantic_finding_art], outputs=output_artifacts, stats=summary,
                quality_checks=quality_checks,
                error_summary=None if not infrastructure_failed else "infrastructure QG failed",
            ),
        )
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "geo_gate": summary,
            "quality_checks": quality_checks,
        }
    finally:
        foundation.registry.close()


def run_phase09(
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
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase08 = run_phase08(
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
        parent_run_id=parent_run_id,
        notes=notes,
    )
    phase09 = append_phase09_shadow(
        phase08["phase08"]["run_id"], runtime, ddl_path,
        policy_path=geo_gate_policy_path,
    )
    return {**phase08, "phase09": phase09}
