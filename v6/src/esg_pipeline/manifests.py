from __future__ import annotations

import json
from pathlib import Path
from .util import atomic_write_text, utc_now


def write_json(path: Path, obj: dict) -> None:
    atomic_write_text(Path(path), json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def run_manifest(*, run_id: str, code_version: str, config_hash: str, input_artifacts: list[dict], parent_run_id: str | None = None, notes: str | None = None) -> dict:
    return {
        "schema": "hse_esg.run_manifest.v1",
        "run_id": run_id,
        "created_at": utc_now(),
        "parent_run_id": parent_run_id,
        "code_version": code_version,
        "config_hash": config_hash,
        "input_artifacts": input_artifacts,
        "notes": notes,
    }


def stage_manifest(*, stage_run_id: str, run_id: str, stage_name: str, attempt: int, status: str, code_version: str, config_hash: str, policy_version: str | None, inputs: list[dict], outputs: list[dict], stats: dict, quality_checks: list[dict], error_summary: str | None = None) -> dict:
    return {
        "schema": "hse_esg.stage_manifest.v1",
        "stage_run_id": stage_run_id,
        "run_id": run_id,
        "stage_name": stage_name,
        "attempt": attempt,
        "status": status,
        "code_version": code_version,
        "config_hash": config_hash,
        "policy_version": policy_version,
        "inputs": inputs,
        "outputs": outputs,
        "stats": stats,
        "quality_checks": quality_checks,
        "error_summary": error_summary,
    }
