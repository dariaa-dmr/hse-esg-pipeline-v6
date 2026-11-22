from __future__ import annotations

import csv
import json
from pathlib import Path

from .foundation import Foundation
from .manifests import stage_manifest, write_json
from .phase01 import run_phase01
from .structural import assess_rows, assess_source_header, load_policy, read_rows, summarize, write_assessments, write_findings
from .util import file_sha256, stable_json_hash

PHASE02_CODE_VERSION = "v6-phase02-1.0.0"
PHASE02_POLICY_VERSION = "STRUCTURAL_SHADOW_V1"


def _artifact_dict(f: Foundation, artifact_id: str) -> dict:
    row = f.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))
    if not row:
        raise KeyError(artifact_id)
    return dict(row)


def _quality(f: Foundation, scope_id: str, name: str, ok: bool, details: dict) -> dict:
    status = "PASS" if ok else "FAIL"
    qid = f.add_quality_check("STAGE_RUN", scope_id, name, status, details)
    return {"check_id": qid, "check_name": name, "status": status, "details": details}


def _stage_output_artifact(f: Foundation, run_id: str, stage_name: str, role: str) -> dict:
    row = f.registry.query_one(
        """
        SELECT a.*
        FROM artifacts a
        JOIN stage_outputs so ON so.artifact_id=a.artifact_id
        JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
        WHERE sr.run_id=? AND sr.stage_name=? AND so.output_role=?
        ORDER BY sr.attempt DESC LIMIT 1
        """,
        (run_id, stage_name, role),
    )
    if not row:
        raise RuntimeError(f"missing artifact stage={stage_name} role={role} for run {run_id}")
    return dict(row)


def _artifact_path(runtime: Path, artifact: dict) -> Path:
    p = Path(artifact["path"])
    return p if p.is_absolute() else runtime / p


def _write_json_artifact(path: Path, payload: dict) -> None:
    write_json(path, payload)


def append_phase02_shadow(run_id: str, runtime: Path, ddl_path: Path, *, policy_path: Path | None = None, code_version: str = PHASE02_CODE_VERSION) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    policy_path = (Path(policy_path).resolve() if policy_path else Path(__file__).resolve().parents[2] / "policies" / "structural_policy_v1.json")
    policy = load_policy(policy_path)
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase02 requires a non-gating shadow policy")
    config_hash = stable_json_hash({"phase02": "structural_validation", "policy": policy})

    f = Foundation(runtime, ddl_path)
    try:
        run_row = f.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run_row:
            raise KeyError(run_id)
        prior_run_status = run_row["status"]
        if prior_run_status == "FAILED":
            raise RuntimeError("Phase02 will not append to a FAILED Phase01 run")

        artifacts = {role: _stage_output_artifact(f, run_id, "01_parsing", role) for role in ("pass", "review", "fail")}
        artifacts["raw"] = _stage_output_artifact(f, run_id, "00_intake", "raw_input")
        input_paths = {role: _artifact_path(runtime, art) for role, art in artifacts.items()}
        before_hashes = {role: file_sha256(path) for role, path in input_paths.items()}
        registry_hash_ok_before = all(before_hashes[role] == artifacts[role]["sha256"] for role in artifacts)

        stage = f.start_stage(run_id, "02_structural_validation_shadow", code_version=code_version, config_hash=config_hash, policy_version=PHASE02_POLICY_VERSION)
        for role, art in artifacts.items():
            f.attach_input(stage, art["artifact_id"], "raw_input" if role == "raw" else f"parsed_{role}")
        stage_dir = f.stage_dir(stage)
        out_dir = stage_dir / "outputs"

        header_assessment = assess_source_header(input_paths["raw"])

        rows: list[dict[str, str]] = []
        for role in ("pass", "review", "fail"):
            rows.extend(read_rows(input_paths[role]))
        assessments = assess_rows(rows, policy)

        assessment_path = out_dir / "structural_shadow_assessment.csv"
        findings_path = out_dir / "structural_findings.csv"
        shadow_pass_path = out_dir / "structural_shadow_pass.csv"
        shadow_review_path = out_dir / "structural_shadow_review.csv"
        shadow_fail_path = out_dir / "structural_shadow_fail.csv"
        summary_path = out_dir / "structural_summary.json"
        header_path = out_dir / "structural_header_assessment.json"

        write_assessments(assessment_path, assessments)
        finding_count = write_findings(findings_path, assessments)
        write_assessments(shadow_pass_path, [a for a in assessments if a.shadow_outcome == "PASS"])
        write_assessments(shadow_review_path, [a for a in assessments if a.shadow_outcome == "REVIEW"])
        write_assessments(shadow_fail_path, [a for a in assessments if a.shadow_outcome == "FAIL"])
        summary = summarize(assessments, policy)
        summary["source_header"] = header_assessment
        summary.update({
            "run_id": run_id,
            "stage_name": "02_structural_validation_shadow",
            "policy_path": str(policy_path),
            "policy_hash": stable_json_hash(policy),
            "shadow_only": True,
            "parser_membership_changed": False,
            "note": "Shadow outcomes are diagnostics only and do not alter Phase01 parser partitions or run membership.",
        })
        _write_json_artifact(summary_path, summary)
        _write_json_artifact(header_path, header_assessment)

        output_specs = [
            (assessment_path, "STRUCTURAL_SHADOW_ASSESSMENT", len(assessments), "structural_shadow_assessment", "1", "assessment"),
            (findings_path, "STRUCTURAL_FINDINGS", finding_count, "structural_finding", "1", "findings"),
            (shadow_pass_path, "STRUCTURAL_SHADOW_PASS", summary["shadow_outcomes"]["PASS"], "structural_shadow_assessment", "1", "shadow_pass"),
            (shadow_review_path, "STRUCTURAL_SHADOW_REVIEW", summary["shadow_outcomes"]["REVIEW"], "structural_shadow_assessment", "1", "shadow_review"),
            (shadow_fail_path, "STRUCTURAL_SHADOW_FAIL", summary["shadow_outcomes"]["FAIL"], "structural_shadow_assessment", "1", "shadow_fail"),
            (summary_path, "STRUCTURAL_SUMMARY", None, "structural_summary", "1", "summary"),
            (header_path, "STRUCTURAL_HEADER_ASSESSMENT", None, "structural_header_assessment", "1", "header_assessment"),
        ]
        output_artifacts: list[dict] = []
        for path, artifact_type, count, schema, schema_ver, role in output_specs:
            aid = f.register_existing_artifact(path, artifact_type, stage_run_id=stage, row_count=count, schema_name=schema, schema_version=schema_ver)
            f.attach_output(stage, aid, role)
            output_artifacts.append(_artifact_dict(f, aid))

        after_hashes = {role: file_sha256(path) for role, path in input_paths.items()}
        ids = [a.row.get("source_record_id", "") for a in assessments]
        input_counts = {role: len(read_rows(input_paths[role])) for role in ("pass", "review", "fail")}
        findings_ids: set[str] = set()
        with findings_path.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("source_record_id"):
                    findings_ids.add(r["source_record_id"])

        q: list[dict] = []
        q.append(_quality(f, stage, "INPUT_ARTIFACT_HASH_MATCH_BEFORE", registry_hash_ok_before, {"roles": before_hashes}))
        q.append(_quality(f, stage, "INPUT_ARTIFACTS_IMMUTABLE", before_hashes == after_hashes, {"before": before_hashes, "after": after_hashes}))
        q.append(_quality(f, stage, "ROW_CONSERVATION", len(assessments) == sum(input_counts.values()), {"input_counts": input_counts, "assessments": len(assessments)}))
        q.append(_quality(f, stage, "SOURCE_RECORD_ID_UNIQUE", len(ids) == len(set(ids)) and all(ids), {"records": len(ids), "unique": len(set(ids)), "empty": sum(1 for x in ids if not x)}))
        q.append(_quality(f, stage, "FINDINGS_REFER_TO_KNOWN_RECORDS", findings_ids.issubset(set(ids)), {"finding_record_ids": len(findings_ids), "known_ids": len(set(ids))}))
        q.append(_quality(f, stage, "SHADOW_PARTITION_SUM", sum(summary["shadow_outcomes"].values()) == len(assessments), {"shadow_outcomes": summary["shadow_outcomes"], "records": len(assessments)}))
        q.append(_quality(f, stage, "SHADOW_MODE_NON_GATING", policy.get("gating") is False and policy.get("mode") == "shadow", {"policy_id": policy.get("policy_id"), "mode": policy.get("mode"), "gating": policy.get("gating")}))
        q.append(_quality(f, stage, "SOURCE_HEADER_ASSESSED", header_assessment.get("status") in {"EXACT", "HEADER_LIKE_NON_EXACT", "MISSING_OR_UNRECOGNIZED", "EMPTY_FILE"}, header_assessment))

        has_qg_fail = any(x["status"] != "PASS" for x in q)
        stage_status = "FAILED" if has_qg_fail else "SUCCEEDED"
        f.finish_stage(stage, stage_status, None if not has_qg_fail else "Phase02 shadow validator infrastructure quality gate failed")
        # Crucial shadow-mode guarantee: data findings never alter the Phase01 run status.
        f.set_run_status(run_id, "FAILED" if has_qg_fail else prior_run_status)

        stage_row = dict(f.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage,)))
        write_json(stage_dir / "stage_manifest.json", stage_manifest(
            stage_run_id=stage,
            run_id=run_id,
            stage_name="02_structural_validation_shadow",
            attempt=stage_row["attempt"],
            status=stage_status,
            code_version=code_version,
            config_hash=config_hash,
            policy_version=PHASE02_POLICY_VERSION,
            inputs=[artifacts[k] for k in ("raw", "pass", "review", "fail")],
            outputs=output_artifacts,
            stats=summary,
            quality_checks=q,
            error_summary=None if not has_qg_fail else "Phase02 shadow validator infrastructure quality gate failed",
        ))

        result = {
            "run_id": run_id,
            "run_status": f.registry.query_one("SELECT status FROM pipeline_runs WHERE run_id=?", (run_id,))["status"],
            "phase02_stage_status": stage_status,
            "shadow_only": True,
            "structural": summary,
            "quality_gate": "FAIL" if has_qg_fail else "PASS",
        }
        write_json(runtime / "runs" / run_id / "phase02_summary.json", result)
        return result
    finally:
        f.registry.close()


def run_phase02(input_file: Path, runtime: Path, ddl_path: Path, *, policy_path: Path | None = None, parent_run_id: str | None = None, notes: str | None = None) -> dict:
    # Phase01 semantics are unchanged; only code package version records that this run was produced by Phase02 implementation.
    phase01 = run_phase01(input_file, runtime, ddl_path, code_version=PHASE02_CODE_VERSION, parent_run_id=parent_run_id, notes=notes)
    phase02 = append_phase02_shadow(phase01["run_id"], runtime, ddl_path, policy_path=policy_path, code_version=PHASE02_CODE_VERSION)
    return {"phase01": phase01, "phase02": phase02}
