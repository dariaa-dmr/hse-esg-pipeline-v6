from __future__ import annotations

import csv
import json
from pathlib import Path

from .company_resolution import resolve_companies, stable_company_candidate_id, summarize, write_csv
from .foundation import Foundation
from .manifests import stage_manifest, write_json
from .phase04 import run_phase04
from .util import file_sha256, stable_json_hash

PHASE05_CODE_VERSION = "v6-phase05-1.0.0"
PHASE05_POLICY_VERSION = "COMPANY_RESOLUTION_SHADOW_V1"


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


def append_phase05_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    code_version: str = PHASE05_CODE_VERSION,
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "company_resolution_policy_v1.json"
    policy = _load_policy(policy_path)
    if policy.get("mode") != "shadow" or policy.get("gating") is not False or policy.get("network_enabled") is not False:
        raise ValueError("Phase05 requires offline shadow non-gating policy")
    if policy.get("merge_by_name_only") is not False:
        raise ValueError("Phase05 forbids name-only company merges")
    if policy.get("company_legal_status_affects_routing") is not False:
        raise ValueError("Phase05 forbids legal-status routing")

    config_hash = stable_json_hash({"phase05": "company_resolution", "policy": policy})
    foundation = Foundation(runtime, ddl_path)
    try:
        run_row = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("cannot append to failed run")

        upstream = _artifact(foundation, run_id, "04_dadata_evidence_shadow", "evidence")
        upstream_path = _artifact_path(runtime, upstream)
        upstream_sha = file_sha256(upstream_path)

        stage_run_id = foundation.start_stage(
            run_id,
            "05_company_resolution_shadow",
            code_version=code_version,
            config_hash=config_hash,
            policy_version=PHASE05_POLICY_VERSION,
        )
        foundation.attach_input(stage_run_id, upstream["artifact_id"], "dadata_evidence")
        stage_dir = foundation.stage_dir(stage_run_id)
        rows = _read_csv(upstream_path)
        candidates, links, findings = resolve_companies(rows, policy)
        summary = summarize(candidates, links, findings, policy)
        summary.update({
            "run_id": run_id,
            "stage_name": "05_company_resolution_shadow",
            "shadow_only": True,
        })

        outputs_dir = stage_dir / "outputs"
        candidate_path = outputs_dir / "company_candidates.csv"
        link_path = outputs_dir / "company_source_links.csv"
        finding_path = outputs_dir / "company_resolution_findings.csv"
        summary_path = outputs_dir / "company_resolution_summary.json"
        write_csv(candidate_path, candidates)
        write_csv(link_path, links)
        write_csv(finding_path, findings)
        write_json(summary_path, summary)

        output_specs = [
            (candidate_path, "COMPANY_CANDIDATES", len(candidates), "candidates", "company_candidates", "1"),
            (link_path, "COMPANY_SOURCE_LINKS", len(links), "source_links", "company_source_links", "1"),
            (finding_path, "COMPANY_RESOLUTION_FINDINGS", len(findings), "findings", "company_resolution_findings", "1"),
            (summary_path, "COMPANY_RESOLUTION_SUMMARY", None, "summary", "company_resolution_summary", "1"),
        ]
        output_artifacts = []
        for path, artifact_type, row_count, role, schema_name, schema_version in output_specs:
            artifact_id = foundation.register_existing_artifact(
                path,
                artifact_type,
                stage_run_id=stage_run_id,
                row_count=row_count,
                schema_name=schema_name,
                schema_version=schema_version,
            )
            foundation.attach_output(stage_run_id, artifact_id, role)
            output_artifacts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))))

        valid_inns = {row.get("identifier_value", "") for row in links if row.get("identifier_value")}
        candidate_ids = [row.get("company_candidate_id", "") for row in candidates]
        stable_ids_ok = all(
            row.get("company_candidate_id") == stable_company_candidate_id("INN", row.get("identifier_value", ""))
            for row in candidates
        )
        provider_by_inn: dict[str, set[str]] = {}
        response_by_inn: dict[str, set[str]] = {}
        for row in rows:
            inn = row.get("inn_query") or normalize_inn_local(row.get("INN"))
            if not inn:
                continue
            provider_by_inn.setdefault(inn, set()).add(str(row.get("provider_status") or ""))
            rid = str(row.get("dadata_response_id") or "")
            if rid:
                response_by_inn.setdefault(inn, set()).add(rid)
        evidence_consistent = all(len(values) == 1 for values in provider_by_inn.values()) and all(len(values) <= 1 for values in response_by_inn.values())

        quality_checks = []
        quality_checks.append(_quality(foundation, stage_run_id, "UPSTREAM_ARTIFACT_IMMUTABLE", upstream_sha == file_sha256(upstream_path), {"sha256": upstream_sha}))
        quality_checks.append(_quality(foundation, stage_run_id, "ROW_CONSERVATION", len(rows) == len(links), {"input_rows": len(rows), "source_links": len(links)}))
        quality_checks.append(_quality(foundation, stage_run_id, "ONE_CANDIDATE_PER_VALID_INN", len(candidates) == len(valid_inns), {"candidate_companies": len(candidates), "unique_valid_inn": len(valid_inns)}))
        quality_checks.append(_quality(foundation, stage_run_id, "COMPANY_CANDIDATE_IDS_UNIQUE", len(candidate_ids) == len(set(candidate_ids)), {"candidate_ids": len(candidate_ids), "unique_candidate_ids": len(set(candidate_ids))}))
        quality_checks.append(_quality(foundation, stage_run_id, "COMPANY_CANDIDATE_ID_STABLE_RULE", stable_ids_ok, {"rule": "CMP_SHA256(INN|identifier_value)"}))
        quality_checks.append(_quality(foundation, stage_run_id, "DADATA_EVIDENCE_CONSISTENT_PER_INN", evidence_consistent, {"provider_groups": len(provider_by_inn), "response_groups": len(response_by_inn)}))
        quality_checks.append(_quality(foundation, stage_run_id, "NO_NAME_ONLY_MERGES", policy.get("merge_by_name_only") is False, {"merge_key": policy.get("merge_key")}))
        quality_checks.append(_quality(foundation, stage_run_id, "MULTI_LABEL_LINKS_PRESERVED", len(links) == len(rows), {"source_links": len(links), "input_rows": len(rows), "multi_label_candidates": summary["multi_label_candidates"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "LEGAL_STATUS_NON_ROUTING", policy.get("company_legal_status_affects_routing") is False and policy.get("company_legal_status_affects_identity") is False, {"legal_status_affects_identity": False, "legal_status_affects_routing": False}))
        quality_checks.append(_quality(foundation, stage_run_id, "NETWORK_CALLS_ZERO", summary["network_calls"] == 0, {"network_calls": summary["network_calls"]}))
        quality_checks.append(_quality(foundation, stage_run_id, "SHADOW_MODE_NON_GATING", policy.get("mode") == "shadow" and policy.get("gating") is False, {"policy_id": policy.get("policy_id")}))

        infrastructure_failed = any(item["status"] != "PASS" for item in quality_checks)
        stage_status = "FAILED" if infrastructure_failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id, stage_status, None if not infrastructure_failed else "Phase05 infrastructure QG failed")
        foundation.set_run_status(run_id, "FAILED" if infrastructure_failed else prior_run_status)

        stage_row = dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage_run_id,)))
        write_json(
            stage_dir / "stage_manifest.json",
            stage_manifest(
                stage_run_id=stage_run_id,
                run_id=run_id,
                stage_name="05_company_resolution_shadow",
                attempt=stage_row["attempt"],
                status=stage_status,
                code_version=code_version,
                config_hash=config_hash,
                policy_version=PHASE05_POLICY_VERSION,
                inputs=[upstream],
                outputs=output_artifacts,
                stats=summary,
                quality_checks=quality_checks,
                error_summary=None if not infrastructure_failed else "infrastructure QG failed",
            ),
        )
        return {
            "run_id": run_id,
            "stage_run_id": stage_run_id,
            "stage_status": stage_status,
            "run_status": dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "company_resolution": summary,
            "quality_checks": quality_checks,
        }
    finally:
        foundation.registry.close()


def normalize_inn_local(value: object) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits if len(digits) in {10, 12} else ""


def run_phase05(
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
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    phase04 = run_phase04(
        input_file,
        runtime,
        ddl_path,
        structural_policy_path=structural_policy_path,
        taxonomy_policy_path=taxonomy_policy_path,
        taxonomy_reference_path=taxonomy_reference_path,
        dadata_policy_path=dadata_policy_path,
        response_bundle_path=response_bundle_path,
        parent_run_id=parent_run_id,
        notes=notes,
    )
    phase05 = append_phase05_shadow(
        phase04["phase04"]["run_id"],
        runtime,
        ddl_path,
        policy_path=company_resolution_policy_path,
    )
    return {
        "phase01": phase04["phase01"],
        "phase02": phase04["phase02"],
        "phase03": phase04["phase03"],
        "phase04": phase04["phase04"],
        "phase05": phase05,
    }
