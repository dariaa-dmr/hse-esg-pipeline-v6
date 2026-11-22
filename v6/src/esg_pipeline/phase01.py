from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

from .foundation import Foundation
from .manifests import run_manifest, stage_manifest, write_json
from .parser_core import (
    EXPECTED_COLUMNS,
    OUTPUT_METADATA_COLUMNS,
    parse_file,
    write_rows,
)
from .util import file_sha256, stable_json_hash, utc_now

PHASE01_CODE_VERSION = "v6-phase01-1.0.0"
PHASE01_CONFIG = {
    "intake": {"immutable_copy": True},
    "parser": {"compatibility_target": "v5.5", "review_is_gate": True},
    "source_record_identity": "SOURCE_RECORD_V1(raw_artifact_sha256, logical_record_no)",
}

AUDIT_FIELDS = [
    "source_row_no", "physical_line", "processing_outcome", "parse_status",
    "parse_reason", "source_record_id", "legacy_record_id",
]


def _artifact_dict(f: Foundation, artifact_id: str) -> dict:
    r = f.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))
    return dict(r)


def _quality(f: Foundation, scope_type: str, scope_id: str, name: str, ok: bool, details: dict) -> dict:
    status = "PASS" if ok else "FAIL"
    qid = f.add_quality_check(scope_type, scope_id, name, status, details)
    return {"check_id": qid, "check_name": name, "status": status, "details": details}


def _csv_ids(path: Path) -> list[str]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
        return [row.get("source_record_id", "") for row in csv.DictReader(fh)]


def _write_audit(path: Path, rows: list[dict[str, str]]) -> None:
    write_rows(path, rows, fieldnames=AUDIT_FIELDS)


def run_phase01(input_file: Path, runtime: Path, ddl_path: Path, *, code_version: str = PHASE01_CODE_VERSION, parent_run_id: str | None = None, notes: str | None = None) -> dict:
    input_file = Path(input_file).resolve()
    runtime = Path(runtime).resolve()
    config_hash = stable_json_hash(PHASE01_CONFIG)
    f = Foundation(runtime, ddl_path)
    try:
        run_id = f.create_run(code_version=code_version, config_hash=config_hash, parent_run_id=parent_run_id, notes=notes)
        run_dir = runtime / "runs" / run_id

        # Stage 00: immutable intake
        intake = f.start_stage(run_id, "00_intake", code_version=code_version, config_hash=config_hash, policy_version="INTAKE_V1")
        intake_dir = f.stage_dir(intake)
        raw_dst = intake_dir / "outputs" / input_file.name
        tmp = intake_dir / ".tmp"
        tmp.mkdir(exist_ok=False)
        tmp_file = tmp / input_file.name
        shutil.copy2(input_file, tmp_file)
        # Hash before promotion, then atomic filesystem promotion.
        input_hash = file_sha256(tmp_file)
        tmp_file.replace(raw_dst)
        tmp.rmdir()
        raw_art = f.register_existing_artifact(raw_dst, "RAW_INPUT", stage_run_id=intake, schema_name="raw_file", schema_version="1")
        f.attach_output(intake, raw_art, "raw_input")
        hash_ok = file_sha256(raw_dst) == input_hash
        q_intake = [_quality(f, "STAGE_RUN", intake, "INTAKE_SHA256_STABLE", hash_ok, {"sha256": input_hash})]
        intake_status = "SUCCEEDED" if hash_ok else "FAILED"
        f.finish_stage(intake, intake_status, None if hash_ok else "input checksum changed during intake")
        intake_row = dict(f.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (intake,)))
        write_json(intake_dir / "stage_manifest.json", stage_manifest(
            stage_run_id=intake, run_id=run_id, stage_name="00_intake", attempt=intake_row["attempt"],
            status=intake_status, code_version=code_version, config_hash=config_hash, policy_version="INTAKE_V1",
            inputs=[], outputs=[_artifact_dict(f, raw_art)], stats={"bytes": raw_dst.stat().st_size},
            quality_checks=q_intake,
        ))
        if intake_status == "FAILED":
            f.set_run_status(run_id, "FAILED")
            raise RuntimeError("intake quality gate failed")

        # Run manifest references immutable intake artifact.
        write_json(run_dir / "run_manifest.json", run_manifest(
            run_id=run_id, code_version=code_version, config_hash=config_hash,
            input_artifacts=[_artifact_dict(f, raw_art)], parent_run_id=parent_run_id, notes=notes,
        ))

        # Stage 01: parser + new source identity.
        stage = f.start_stage(run_id, "01_parsing", code_version=code_version, config_hash=config_hash, policy_version="PARSER_V55_COMPAT_SOURCE_ID_V1")
        f.attach_input(stage, raw_art, "raw_input")
        stage_dir = f.stage_dir(stage)
        result = parse_file(raw_dst, input_hash)
        out_dir = stage_dir / "outputs"
        pass_path = out_dir / "parsed_pass.csv"
        review_path = out_dir / "parsed_review.csv"
        fail_path = out_dir / "parsed_fail.csv"
        audit_path = out_dir / "parsing_audit.csv"
        issues_path = out_dir / "parsing_issues.csv"

        write_rows(pass_path, result.pass_rows)
        write_rows(review_path, result.review_rows)
        write_rows(fail_path, result.fail_rows)
        _write_audit(audit_path, result.audit_rows)
        issue_rows = [r for r in (result.review_rows + result.fail_rows)]
        write_rows(issues_path, issue_rows)

        output_specs = [
            (pass_path, "PARSED_PASS", len(result.pass_rows), "parsed_source_record", "1", "pass"),
            (review_path, "PARSED_REVIEW", len(result.review_rows), "parsed_source_record", "1", "review"),
            (fail_path, "PARSED_FAIL", len(result.fail_rows), "parsed_source_record", "1", "fail"),
            (audit_path, "PARSING_AUDIT", len(result.audit_rows), "parsing_audit", "1", "audit"),
            (issues_path, "PARSING_ISSUES", len(issue_rows), "parsed_source_record", "1", "issues"),
        ]
        output_artifacts: list[dict] = []
        for path, artifact_type, count, schema, schema_ver, role in output_specs:
            aid = f.register_existing_artifact(path, artifact_type, stage_run_id=stage, row_count=count, schema_name=schema, schema_version=schema_ver)
            f.attach_output(stage, aid, role)
            output_artifacts.append(_artifact_dict(f, aid))

        all_rows = result.pass_rows + result.review_rows + result.fail_rows
        ids = [r["source_record_id"] for r in all_rows]
        partitions = {
            "pass": set(_csv_ids(pass_path)),
            "review": set(_csv_ids(review_path)),
            "fail": set(_csv_ids(fail_path)),
        }
        q = []
        expected_data_records = result.logical_records_total - result.header_records
        q.append(_quality(f, "STAGE_RUN", stage, "ROW_CONSERVATION", expected_data_records == len(all_rows), {
            "expected_data_records": expected_data_records,
            "data_records_total": result.data_records_total,
            "pass": len(result.pass_rows), "review": len(result.review_rows), "fail": len(result.fail_rows),
            "logical_records_total": result.logical_records_total, "header_records": result.header_records,
        }))
        q.append(_quality(f, "STAGE_RUN", stage, "SOURCE_RECORD_ID_UNIQUE", len(ids) == len(set(ids)), {"records": len(ids), "unique_ids": len(set(ids))}))
        disjoint = not (partitions["pass"] & partitions["review"] or partitions["pass"] & partitions["fail"] or partitions["review"] & partitions["fail"])
        q.append(_quality(f, "STAGE_RUN", stage, "PARTITIONS_DISJOINT", disjoint, {k: len(v) for k, v in partitions.items()}))
        raw_present = all(("raw_line" in r) for r in all_rows)
        q.append(_quality(f, "STAGE_RUN", stage, "RAW_LINE_RETAINED", raw_present, {"records": len(all_rows)}))
        review_isolated = all(r["processing_outcome"] == "REVIEW" for r in result.review_rows) and all(r["processing_outcome"] == "PASS" for r in result.pass_rows)
        q.append(_quality(f, "STAGE_RUN", stage, "REVIEW_ISOLATED", review_isolated, {"review_rows": len(result.review_rows)}))
        source_hash_linked = all(r["source_artifact_sha256"] == input_hash for r in all_rows)
        q.append(_quality(f, "STAGE_RUN", stage, "SOURCE_HASH_LINKED", source_hash_linked, {"sha256": input_hash}))

        has_qg_fail = any(x["status"] != "PASS" for x in q)
        if has_qg_fail:
            stage_status = "FAILED"
        elif result.review_rows or result.fail_rows:
            stage_status = "SUCCEEDED_WITH_REVIEW"
        else:
            stage_status = "SUCCEEDED"
        f.finish_stage(stage, stage_status, None if not has_qg_fail else "Phase01 parser quality gate failed")
        f.set_run_status(run_id, "FAILED" if has_qg_fail else ("SUCCEEDED_WITH_REVIEW" if (result.review_rows or result.fail_rows) else "SUCCEEDED"))

        stage_row = dict(f.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?", (stage,)))
        stats = {
            "encoding": result.encoding,
            "delimiter": result.delimiter,
            "logical_records_total": result.logical_records_total,
            "header_records": result.header_records,
            "data_records_total": result.data_records_total,
            "pass_rows": len(result.pass_rows),
            "review_rows": len(result.review_rows),
            "fail_rows": len(result.fail_rows),
        }
        write_json(stage_dir / "stage_manifest.json", stage_manifest(
            stage_run_id=stage, run_id=run_id, stage_name="01_parsing", attempt=stage_row["attempt"],
            status=stage_status, code_version=code_version, config_hash=config_hash,
            policy_version="PARSER_V55_COMPAT_SOURCE_ID_V1",
            inputs=[_artifact_dict(f, raw_art)], outputs=output_artifacts, stats=stats, quality_checks=q,
            error_summary=None if not has_qg_fail else "Phase01 parser quality gate failed",
        ))

        summary = {
            "run_id": run_id,
            "run_status": dict(f.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)))["status"],
            "input_sha256": input_hash,
            "parsing": stats,
            "quality_gate": "FAIL" if has_qg_fail else "PASS",
            "runtime": str(runtime),
        }
        write_json(run_dir / "phase01_summary.json", summary)
        return summary
    finally:
        f.registry.close()
