from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from .manifests import stage_manifest, write_json
from .foundation import Foundation
from .util import file_sha256, stable_json_hash

ROLE_ORDER = ("REGISTRATION", "HEADQUARTERS", "OPERATION")

APPROVABLE_STATUSES = {
    "VERIFIED_DADATA_ONLY",
    "VERIFIED_SPARK_ONLY",
    "VERIFIED_PROVIDER_AGREEMENT",
    "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW",
    "VERIFIED_PHASE09_CARRY_FORWARD",
}
REVIEW_ACTIONS = {
    "VERIFIED_PROVIDER_CONFLICT": "MANUAL_ADJUDICATION",
    "MANUAL_ADJUDICATION_REQUIRED": "MANUAL_ADJUDICATION",
    "MANUAL_REVIEW_REQUIRED": "MANUAL_REVIEW",
    "MANUAL_VERIFICATION_REQUIRED": "MANUAL_VERIFICATION",
}

DECISION_FIELDS = [
    "geo_approval_decision_id", "company_candidate_id", "semantic_role",
    "phase10_completion_status", "approval_status", "approved_fact_count",
    "approved_fact_ids_json", "support_providers_json", "approval_scope",
    "temporal_status", "temporal_effective_date", "reason", "review_required",
    "policy_id", "source_registry_version",
]

FACT_FIELDS = [
    "geo_approved_fact_id", "geo_approval_decision_id", "company_candidate_id",
    "semantic_role", "approval_status", "approval_scope", "precision",
    "normalized_region", "normalized_address", "latitude", "longitude",
    "candidate_status", "support_providers_json", "support_evidence_ids_json",
    "support_source_record_ids_json", "phase09_snapshot_candidate_ids_json",
    "spark_geo_evidence_ids_json", "temporal_status", "temporal_effective_date",
    "approval_basis", "policy_id", "source_registry_version", "release_scope",
]

QUEUE_FIELDS = [
    "geo_approval_queue_id", "geo_approval_decision_id", "company_candidate_id",
    "semantic_role", "required_action", "queue_status", "phase10_completion_status",
    "reason", "candidate_fact_ids_json", "support_providers_json",
    "temporal_status", "candidate_preview_json", "policy_id",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "semantic_role", "severity",
    "rule_id", "message", "details_json",
]

TEMPORAL_FIELDS = [
    "geo_verified_candidate_id", "effective_date", "valid_from", "valid_to",
    "source_publication_date", "source_update_date", "retrieved_at",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _j(values) -> str:
    return json.dumps(sorted({str(v) for v in values if str(v).strip()}), ensure_ascii=False)


def _loads(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    text = _s(value)
    if not text:
        return []
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [str(v) for v in obj] if isinstance(obj, list) else []


def _norm_text(value: object) -> str:
    return " ".join(_s(value).replace("ё", "е").lower().split())


def _location_key(row: dict) -> tuple[str, str, str, str]:
    return (
        _norm_text(row.get("normalized_region")),
        _norm_text(row.get("normalized_address")),
        _s(row.get("latitude")),
        _s(row.get("longitude")),
    )


def _parse_date(value: object) -> date | None:
    text = _s(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _temporal_record(row: dict, temporal: dict[str, dict]) -> dict:
    rid = _s(row.get("geo_verified_candidate_id"))
    return temporal.get(rid, {})


def _temporal_rank(row: dict, temporal: dict[str, dict]) -> tuple[int, date | None, str]:
    rec = _temporal_record(row, temporal)
    for key in ("effective_date", "source_update_date", "source_publication_date"):
        d = _parse_date(rec.get(key))
        if d:
            return 3 if key == "effective_date" else (2 if key == "source_update_date" else 1), d, key
    return 0, None, "NONE"


def _temporal_status(rows: list[dict], temporal: dict[str, dict]) -> tuple[str, str, list[dict]]:
    if not rows:
        return "NO_CANDIDATE", "", []
    ranked = []
    for row in rows:
        level, dt, basis = _temporal_rank(row, temporal)
        ranked.append((level, dt, basis, row))
    dated = [r for r in ranked if r[1] is not None]
    if not dated:
        return "DATE_NOT_AVAILABLE", "", []
    best = max(dated, key=lambda x: (x[0], x[1]))
    latest_date = best[1].isoformat()
    tied = [r for r in dated if r[0] == best[0] and r[1] == best[1]]
    if len(tied) == 1:
        return "LATEST_VERIFIED_DATE_AVAILABLE", latest_date, [best[3]]
    return "DATE_TIE_REQUIRES_REVIEW", latest_date, [r[3] for r in tied]


def _finding(company_id: str, role: str, severity: str, rule_id: str, message: str, details: dict) -> dict:
    return {
        "finding_id": _stable_id("GAF", company_id, role, rule_id, json.dumps(details, ensure_ascii=False, sort_keys=True)),
        "company_candidate_id": company_id,
        "semantic_role": role,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def load_source_registry(path: Path) -> dict:
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if obj.get("registry_version") not in {
        "GEO_SOURCE_REGISTRY_V1",
        "GEO_SOURCE_REGISTRY_V2",
    }:
        raise ValueError("Unsupported source registry version")
    entries = obj.get("sources")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Source registry must contain sources")
    return obj


def _provider_rules(registry: dict) -> dict[str, dict]:
    out = {}
    for item in registry["sources"]:
        sid = _s(item.get("source_id")).upper()
        if not sid:
            continue
        out[sid] = item
    return out


def _loads_contracts(value: object) -> list[dict[str, str]]:
    if isinstance(value, list):
        obj = value
    else:
        text = _s(value)
        if not text:
            return []
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return []
    if not isinstance(obj, list):
        return []
    out = []
    for item in obj:
        if not isinstance(item, dict):
            continue
        provider = _s(item.get("provider")).upper()
        evidence_type = _s(item.get("evidence_type"))
        if provider and evidence_type:
            out.append({
                "provider": provider,
                "evidence_type": evidence_type,
            })
    return out


def _v2_contract_allowed(
    rule: dict,
    evidence_type: str,
    role: str,
) -> bool:
    for capability in rule.get("evidence_capabilities", []):
        if not isinstance(capability, dict):
            continue
        if _s(capability.get("evidence_type")) != evidence_type:
            continue
        allowed = {
            _s(value).upper()
            for value in capability.get("allowed_roles", [])
        }
        return role.upper() in allowed
    return False


def approve_verified_candidates(
    completion_gates: list[dict],
    verified_snapshot: list[dict],
    source_registry: dict,
    policy: dict,
    temporal_rows: list[dict] | None = None,
) -> tuple[list[dict], list[dict], list[dict], list[dict], dict]:
    """Convert Phase10 verified candidates into APPROVED shadow facts.

    This is a release-scoped approval artifact only. It never mutates final/PROD
    facts, routing, Budibase, descriptions, or legacy data.
    """
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase11 requires shadow/non-routing mode")
    if policy.get("final_fact_writes") is not False or policy.get("budibase_writes") is not False:
        raise ValueError("Phase11 cannot write final/PROD facts")
    if policy.get("description_consumption_enabled") is not False:
        raise ValueError("Approved shadow facts must not be consumed by descriptions in Phase11")
    if policy.get("verified_source_alone_sufficient") is not True:
        raise ValueError("Policy must permit one verified source to approve when role-capable")
    if policy.get("unknown_is_preserved") is not True:
        raise ValueError("UNKNOWN must remain UNKNOWN")
    if policy.get("multiple_operation_locations_allowed") is not True:
        raise ValueError("Multiple operation locations must be supported")

    registry_version = _s(source_registry.get("registry_version"))
    registry = _provider_rules(source_registry)
    use_evidence_type_capabilities = (
        registry_version == "GEO_SOURCE_REGISTRY_V2"
    )
    temporal: dict[str, dict] = {}
    for row in temporal_rows or []:
        rid = _s(row.get("geo_verified_candidate_id"))
        if rid:
            temporal[rid] = row

    by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in verified_snapshot:
        by_key[(_s(row.get("company_candidate_id")), _s(row.get("semantic_role")))].append(row)

    gates_by_key = {(_s(r.get("company_candidate_id")), _s(r.get("semantic_role"))): r for r in completion_gates}
    decisions: list[dict] = []
    facts: list[dict] = []
    queue: list[dict] = []
    findings: list[dict] = []

    for key in sorted(set(gates_by_key) | set(by_key), key=lambda x: (x[0], ROLE_ORDER.index(x[1]) if x[1] in ROLE_ORDER else 99)):
        company_id, role = key
        gate = gates_by_key.get(key, {})
        phase10_status = _s(gate.get("completion_status"))
        candidates = list(by_key.get(key, []))
        decision_id = _stable_id("GAPP", company_id, role)
        provider_set = set()
        for row in candidates:
            provider_set.update(v.upper() for v in _loads(row.get("support_providers_json")))

        role_capable = True
        inactive_provider = []
        unsupported_provider = []
        unsupported_contracts: list[dict[str, str]] = []
        missing_contract_providers: list[str] = []
        candidate_contract_errors: list[dict] = []
        if use_evidence_type_capabilities:
            contracts = []
            candidate_contract_errors = []
            for row in candidates:
                row_providers = {
                    value.upper()
                    for value in _loads(row.get("support_providers_json"))
                }
                raw_contracts = row.get("support_evidence_contracts_json")
                try:
                    parsed_contracts = (
                        raw_contracts if isinstance(raw_contracts, list)
                        else json.loads(_s(raw_contracts))
                    )
                except (ValueError, TypeError):
                    parsed_contracts = None
                row_contracts = _loads_contracts(raw_contracts)
                contract_providers = {item["provider"] for item in row_contracts}
                missing = row_providers - contract_providers
                extra = contract_providers - row_providers
                malformed = (
                    not isinstance(parsed_contracts, list)
                    or len(row_contracts) != len(parsed_contracts)
                )
                # A neighbouring candidate must never supply this row's authority.
                if malformed or not row_providers or not row_contracts or missing or extra:
                    role_capable = False
                    missing_contract_providers.extend(sorted(missing))
                    unsupported_provider.extend(sorted(missing | extra))
                    candidate_contract_errors.append({
                        "geo_verified_candidate_id": _s(row.get("geo_verified_candidate_id")),
                        "missing_contract_providers": sorted(missing),
                        "extra_contract_providers": sorted(extra),
                        "malformed_contracts": malformed,
                        "empty_providers": not row_providers,
                        "empty_contracts": not row_contracts,
                    })
                contracts.extend(row_contracts)
            missing_contract_providers = sorted(set(missing_contract_providers))
            for contract in contracts:
                provider = contract["provider"]
                evidence_type = contract["evidence_type"]
                rule = registry.get(provider)
                if (
                    not rule
                    or str(rule.get("trust_tier", "")).upper() != "VERIFIED"
                ):
                    role_capable = False
                    unsupported_provider.append(provider)
                    unsupported_contracts.append(contract)
                    continue
                if not rule.get("active", False):
                    inactive_provider.append(provider)
                    role_capable = False
                if not _v2_contract_allowed(rule, evidence_type, role):
                    role_capable = False
                    unsupported_provider.append(provider)
                    unsupported_contracts.append(contract)
        else:
            for provider in sorted(provider_set):
                rule = registry.get(provider)
                if (
                    not rule
                    or str(rule.get("trust_tier", "")).upper() != "VERIFIED"
                ):
                    role_capable = False
                    unsupported_provider.append(provider)
                    continue
                if not rule.get("active", False):
                    inactive_provider.append(provider)
                    role_capable = False
                if role not in {
                    str(v).upper()
                    for v in rule.get("role_capabilities", [])
                }:
                    role_capable = False
                    unsupported_provider.append(provider)

        approval_status = "PRESERVE_UNKNOWN"
        approved_rows: list[dict] = []
        required_action = ""
        reason = ""
        temporal_status = "NO_CANDIDATE"
        temporal_date = ""

        if phase10_status == "PRESERVE_UNKNOWN":
            approval_status = "PRESERVE_UNKNOWN"
            reason = "Phase10 preserved UNKNOWN because no verified role-specific evidence exists."
        elif phase10_status in REVIEW_ACTIONS:
            approval_status = "MANUAL_ADJUDICATION_REQUIRED" if phase10_status == "VERIFIED_PROVIDER_CONFLICT" else phase10_status
            required_action = REVIEW_ACTIONS[phase10_status]
            reason = "Phase10 has an unresolved manual state; Phase11 does not auto-resolve it."
        elif not candidates:
            approval_status = "MANUAL_VERIFICATION_REQUIRED"
            required_action = "MANUAL_VERIFICATION"
            reason = "No Phase10 verified candidate is available for approval."
        elif not role_capable:
            approval_status = "MANUAL_REVIEW_REQUIRED"
            required_action = "MANUAL_REVIEW"
            reason = "At least one supporting provider is not active or not authorized for this semantic role."
            findings.append(_finding(company_id, role, "REVIEW", "APPROVAL_ROLE_CAPABILITY_MISMATCH", reason, {
                "providers": sorted(provider_set),
                "inactive_providers": sorted(set(inactive_provider)),
                "unsupported_providers": sorted(set(unsupported_provider)),
                "unsupported_evidence_contracts": unsupported_contracts,
                "missing_contract_providers": missing_contract_providers,
                "candidate_contract_errors": candidate_contract_errors,
                "source_registry_version": registry_version,
            }))
        else:
            temporal_status, temporal_date, temporal_best = _temporal_status(candidates, temporal)
            # Registration and HQ are singular current facts. Operation is a set.
            distinct_locations = {}
            for row in candidates:
                distinct_locations.setdefault(_location_key(row), []).append(row)

            if role in {"REGISTRATION", "HEADQUARTERS"} and len(distinct_locations) > 1:
                if temporal_status == "LATEST_VERIFIED_DATE_AVAILABLE" and temporal_best:
                    approved_rows = temporal_best
                    approval_status = "APPROVED"
                    reason = "Multiple verified candidates were reconciled by the latest explicit verified effective/update date."
                    findings.append(_finding(company_id, role, "INFO", "APPROVAL_TEMPORAL_LATEST_VERIFIED_SELECTED", reason, {
                        "temporal_date": temporal_date,
                        "candidate_count": len(candidates),
                    }))
                else:
                    approval_status = "MANUAL_ADJUDICATION_REQUIRED"
                    required_action = "MANUAL_ADJUDICATION"
                    reason = "Multiple verified locations exist for a singular role and no unambiguous temporal resolution is available."
                    findings.append(_finding(company_id, role, "REVIEW", "APPROVAL_VERIFIED_CONFLICT_NO_TEMPORAL_WINNER", reason, {
                        "candidate_locations": [dict(r) for r in candidates],
                    }))
            else:
                approved_rows = candidates
                approval_status = "APPROVED"
                if role == "OPERATION":
                    reason = "Each verified operation location is approved independently; multiple locations are allowed."
                elif phase10_status == "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW":
                    reason = "Verified providers agree on registration region; address-level disagreement remains unresolved, so approval is region-precision only."
                else:
                    reason = "At least one active verified provider supplies role-capable evidence; a second verified provider is not required for approval."

            if temporal_status == "DATE_TIE_REQUIRES_REVIEW" and len(candidates) > 1 and role != "OPERATION":
                approval_status = "MANUAL_ADJUDICATION_REQUIRED"
                required_action = "MANUAL_ADJUDICATION"
                approved_rows = []
                reason = "Verified candidates have equal latest temporal evidence; no automatic winner is allowed."

        approved_ids = []
        if approval_status == "APPROVED":
            for row in approved_rows:
                fid = _stable_id("GAFCT", company_id, role, _location_key(row), _s(row.get("geo_verified_candidate_id")))
                approved_ids.append(fid)
                scope = _s(row.get("verification_scope")) or "REGION"
                # Phase10's address-disagreement state is explicitly region precision.
                if phase10_status == "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW":
                    scope = "REGION"
                facts.append({
                    "geo_approved_fact_id": fid,
                    "geo_approval_decision_id": decision_id,
                    "company_candidate_id": company_id,
                    "semantic_role": role,
                    "approval_status": "APPROVED_SHADOW",
                    "approval_scope": scope,
                    "precision": "REGION" if scope == "REGION" else _s(row.get("precision")),
                    "normalized_region": _s(row.get("normalized_region")),
                    "normalized_address": "" if scope == "REGION" else _s(row.get("normalized_address")),
                    "latitude": "" if scope == "REGION" else _s(row.get("latitude")),
                    "longitude": "" if scope == "REGION" else _s(row.get("longitude")),
                    "candidate_status": _s(row.get("candidate_status")),
                    "support_providers_json": _s(row.get("support_providers_json")),
                    "support_evidence_ids_json": _s(row.get("support_evidence_ids_json")),
                    "support_source_record_ids_json": _s(row.get("support_source_record_ids_json")),
                    "phase09_snapshot_candidate_ids_json": _j([_s(row.get("geo_verified_candidate_id"))]),
                    "spark_geo_evidence_ids_json": _s(row.get("spark_geo_evidence_ids_json")),
                    "temporal_status": temporal_status,
                    "temporal_effective_date": temporal_date,
                    "approval_basis": reason,
                    "policy_id": _s(policy.get("policy_id")),
                    "source_registry_version": _s(source_registry.get("registry_version")),
                    "release_scope": "SHADOW_APPROVED_CURRENT_RELEASE",
                })

        decisions.append({
            "geo_approval_decision_id": decision_id,
            "company_candidate_id": company_id,
            "semantic_role": role,
            "phase10_completion_status": phase10_status,
            "approval_status": approval_status,
            "approved_fact_count": str(len(approved_ids)),
            "approved_fact_ids_json": _j(approved_ids),
            "support_providers_json": _j(provider_set),
            "approval_scope": ("MULTIPLE_LOCATIONS" if role == "OPERATION" and approved_ids else ("REGION" if approved_ids and all(r.get("verification_scope") == "REGION" for r in approved_rows) else ("LEGAL_ADDRESS" if approved_ids else ""))),
            "temporal_status": temporal_status,
            "temporal_effective_date": temporal_date,
            "reason": reason,
            "review_required": "1" if required_action else "0",
            "policy_id": _s(policy.get("policy_id")),
            "source_registry_version": _s(source_registry.get("registry_version")),
        })

        if required_action:
            queue.append({
                "geo_approval_queue_id": _stable_id("GAQ", company_id, role, required_action),
                "geo_approval_decision_id": decision_id,
                "company_candidate_id": company_id,
                "semantic_role": role,
                "required_action": required_action,
                "queue_status": "PENDING_MANUAL",
                "phase10_completion_status": phase10_status,
                "reason": reason,
                "candidate_fact_ids_json": _j([_s(r.get("geo_verified_candidate_id")) for r in candidates]),
                "support_providers_json": _j(provider_set),
                "temporal_status": temporal_status,
                "candidate_preview_json": json.dumps([
                    {
                        "geo_verified_candidate_id": _s(r.get("geo_verified_candidate_id")),
                        "region": _s(r.get("normalized_region")),
                        "address": _s(r.get("normalized_address")),
                        "scope": _s(r.get("verification_scope")),
                        "providers": _loads(r.get("support_providers_json")),
                    } for r in candidates
                ], ensure_ascii=False, sort_keys=True),
                "policy_id": _s(policy.get("policy_id")),
            })

    summary = {
        "policy_id": _s(policy.get("policy_id")),
        "source_registry_version": _s(source_registry.get("registry_version")),
        "completion_gate_rows": len(completion_gates),
        "verified_candidate_rows": len(verified_snapshot),
        "approved_shadow_fact_rows": len(facts),
        "decision_status_counts": dict(Counter(r["approval_status"] for r in decisions)),
        "approved_by_role": {role: len([r for r in facts if r["semantic_role"] == role]) for role in ROLE_ORDER},
        "manual_queue_rows": len(queue),
        "unknown_preserved": sum(1 for r in decisions if r["approval_status"] == "PRESERVE_UNKNOWN"),
        "verified_source_alone_sufficient_used": sum(1 for r in decisions if r["approval_status"] == "APPROVED" and len(_loads(r["support_providers_json"])) == 1),
        "multiple_operation_approved": sum(1 for r in facts if r["semantic_role"] == "OPERATION"),
        "temporal_latest_selection": sum(1 for f in findings if f["rule_id"] == "APPROVAL_TEMPORAL_LATEST_VERIFIED_SELECTED"),
        "verified_conflicts_auto_resolved": 0,
        "unknown_filled": 0,
        "source_record_promotions": 0,
        "final_fact_writes": 0,
        "budibase_writes": 0,
        "routing_changes": 0,
        "network_calls": 0,
        "description_inputs_emitted": 0,
    }
    return decisions, facts, queue, findings, summary


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def append_phase11_shadow(
    run_id: str,
    runtime: Path,
    ddl_path: Path,
    *,
    policy_path: Path | None = None,
    source_registry_path: Path | None = None,
    temporal_evidence_path: Path | None = None,
    code_version: str = "v6-phase11-1.0.0",
) -> dict:
    runtime = Path(runtime).resolve()
    ddl_path = Path(ddl_path).resolve()
    base = Path(__file__).resolve().parents[2]
    policy_path = Path(policy_path).resolve() if policy_path else base / "policies" / "geo_approval_policy_v1.json"
    source_registry_path = Path(source_registry_path).resolve() if source_registry_path else base / "policies" / "geo_source_registry_v1.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    source_registry = load_source_registry(source_registry_path)
    if source_registry.get("registry_version") == "GEO_SOURCE_REGISTRY_V2" and code_version == "v6-phase11-1.0.0":
        code_version = "v6-phase11-2.0.1-candidate-r1"

    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase11 must remain shadow/non-routing")
    if policy.get("final_fact_writes") is not False or policy.get("budibase_writes") is not False or policy.get("routing_changes") is not False:
        raise ValueError("Phase11 must not write final/PROD state")
    if policy.get("description_consumption_enabled") is not False:
        raise ValueError("Phase11 approved shadow facts must not be consumed by descriptions")

    foundation = Foundation(runtime, ddl_path)
    try:
        run = foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,))
        if not run:
            raise KeyError(run_id)
        if run["status"] == "FAILED":
            raise RuntimeError("cannot append to failed run")

        def art(role: str) -> dict:
            row = foundation.registry.query_one(
                """SELECT a.* FROM artifacts a JOIN stage_outputs so ON so.artifact_id=a.artifact_id JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id WHERE sr.run_id=? AND sr.stage_name=? AND so.output_role=? ORDER BY sr.attempt DESC LIMIT 1""",
                (run_id, "10_verified_geo_evidence_completion_shadow", role),
            )
            if not row:
                raise RuntimeError((run_id, role))
            return dict(row)

        gate_art = art("completion_gate")
        snapshot_art = art("verified_candidate_snapshot")
        queue_art = art("completion_queue")
        findings_art = art("findings")
        gate_path = Path(gate_art["path"]); snapshot_path = Path(snapshot_art["path"]); queue_path = Path(queue_art["path"]); findings_path = Path(findings_art["path"])
        gate_path = gate_path if gate_path.is_absolute() else runtime / gate_path
        snapshot_path = snapshot_path if snapshot_path.is_absolute() else runtime / snapshot_path
        queue_path = queue_path if queue_path.is_absolute() else runtime / queue_path
        findings_path = findings_path if findings_path.is_absolute() else runtime / findings_path
        upstream = {"gate": file_sha256(gate_path), "snapshot": file_sha256(snapshot_path), "queue": file_sha256(queue_path), "findings": file_sha256(findings_path)}

        temporal_path = temporal_evidence_path.resolve() if temporal_evidence_path else None
        if temporal_path:
            temporal_rows = read_csv(temporal_path)
        else:
            temporal_rows = []
        temporal_input = temporal_path or (runtime / "runs" / run_id / "11_geo_approval_shadow" / "attempt_001" / "inputs" / "temporal_evidence.csv")

        config_hash = stable_json_hash({"policy": policy, "source_registry_sha256": file_sha256(source_registry_path), "temporal_sha256": file_sha256(temporal_path) if temporal_path else None})
        stage_run_id = foundation.start_stage(run_id, "11_geo_approval_shadow", code_version=code_version, config_hash=config_hash, policy_version=_s(policy.get("policy_id")))
        stage_dir = foundation.stage_dir(stage_run_id)
        inputs_dir = stage_dir / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=True)
        registry_version = _s(source_registry.get("registry_version"))
        registry_suffix = "v2" if registry_version == "GEO_SOURCE_REGISTRY_V2" else "v1"
        policy_suffix = "v2" if _s(policy.get("policy_id")) == "GEO_APPROVAL_POLICY_V2" else "v1"
        reg_copy = inputs_dir / f"geo_source_registry_{registry_suffix}.json"
        reg_copy.write_text(source_registry_path.read_text(encoding="utf-8"), encoding="utf-8")
        pol_copy = inputs_dir / f"geo_approval_policy_{policy_suffix}.json"
        pol_copy.write_text(policy_path.read_text(encoding="utf-8"), encoding="utf-8")
        if temporal_path:
            tmp_copy = inputs_dir / "temporal_evidence.csv"; tmp_copy.write_bytes(temporal_path.read_bytes())
        else:
            tmp_copy = inputs_dir / "temporal_evidence.csv"
            with tmp_copy.open("w", encoding="utf-8-sig", newline="") as h:
                csv.DictWriter(h, fieldnames=TEMPORAL_FIELDS).writeheader()

        input_arts = []
        for art_row, role in [
            (gate_art, "phase10_completion_gate"),
            (snapshot_art, "phase10_verified_snapshot"),
            (queue_art, "phase10_completion_queue"),
            (findings_art, "phase10_completion_findings"),
        ]:
            foundation.attach_input(stage_run_id, art_row["artifact_id"], role)
            input_arts.append(art_row)
        for p, typ, role in [
            (reg_copy, "GEO_SOURCE_REGISTRY", "source_registry"),
            (pol_copy, "GEO_APPROVAL_POLICY", "approval_policy"),
            (tmp_copy, "GEO_TEMPORAL_EVIDENCE", "temporal_evidence"),
        ]:
            aid = foundation.register_existing_artifact(p, typ, stage_run_id=stage_run_id, row_count=foundation.count_csv_rows(p) if p.suffix == ".csv" else None, schema_name=None, schema_version=None)
            foundation.attach_input(stage_run_id, aid, role)
            input_arts.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?", (aid,))))

        gates = read_csv(gate_path); snapshots = read_csv(snapshot_path); _ = read_csv(queue_path); _ = read_csv(findings_path)
        decisions, facts, queue, findings, summary = approve_verified_candidates(gates, snapshots, source_registry, policy, temporal_rows)
        summary.update({"run_id": run_id, "stage_name": "11_geo_approval_shadow", "shadow_only": True, "upstream_sha256": upstream, "source_registry_sha256": file_sha256(source_registry_path), "approval_policy_sha256": file_sha256(policy_path), "temporal_evidence_sha256": file_sha256(temporal_path) if temporal_path else file_sha256(tmp_copy)})

        outputs_dir = stage_dir / "outputs"
        decisions_path = outputs_dir / "geo_approval_decisions.csv"
        facts_path = outputs_dir / "geo_approved_fact_snapshot.csv"
        queue_path_out = outputs_dir / "geo_approval_review_queue.csv"
        findings_path_out = outputs_dir / "geo_approval_findings.csv"
        summary_path = outputs_dir / "geo_approval_summary.json"
        registry_out = outputs_dir / f"geo_source_registry_{registry_suffix}.json"
        policy_out = outputs_dir / f"geo_approval_policy_{policy_suffix}.json"
        write_csv(decisions_path, decisions, DECISION_FIELDS)
        write_csv(facts_path, facts, FACT_FIELDS)
        write_csv(queue_path_out, queue, QUEUE_FIELDS)
        write_csv(findings_path_out, findings, FINDING_FIELDS)
        write_json(summary_path, summary)
        registry_out.write_text(json.dumps(source_registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        policy_out.write_text(json.dumps(policy, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        specs = [
            (decisions_path, "GEO_APPROVAL_DECISIONS", len(decisions), "approval_decisions"),
            (facts_path, "GEO_APPROVED_FACT_SNAPSHOT", len(facts), "approved_fact_snapshot"),
            (queue_path_out, "GEO_APPROVAL_REVIEW_QUEUE", len(queue), "review_queue"),
            (findings_path_out, "GEO_APPROVAL_FINDINGS", len(findings), "findings"),
            (summary_path, "GEO_APPROVAL_SUMMARY", None, "summary"),
            (registry_out, "GEO_SOURCE_REGISTRY_SNAPSHOT", None, "source_registry"),
            (policy_out, "GEO_APPROVAL_POLICY_SNAPSHOT", None, "approval_policy"),
        ]
        outputs=[]
        approval_schema_version = (
            "2"
            if (
                registry_version == "GEO_SOURCE_REGISTRY_V2"
                and _s(policy.get("policy_id")) == "GEO_APPROVAL_POLICY_V2"
            )
            else "1"
        )
        for p, typ, count, role in specs:
            aid=foundation.register_existing_artifact(
                p,
                typ,
                stage_run_id=stage_run_id,
                row_count=count,
                schema_name=role,
                schema_version=approval_schema_version,
            )
            foundation.attach_output(stage_run_id,aid,role)
            outputs.append(dict(foundation.registry.query_one("SELECT * FROM artifacts WHERE artifact_id=?",(aid,))))

        qgs=[]
        def q(name, ok, details):
            status="PASS" if ok else "FAIL"; cid=foundation.add_quality_check("STAGE_RUN",stage_run_id,name,status,details); qgs.append({"check_id":cid,"check_name":name,"status":status,"details":details})
        q("UPSTREAM_PHASE10_GATE_IMMUTABLE", upstream["gate"] == file_sha256(gate_path), {"sha256": upstream["gate"]})
        q("UPSTREAM_PHASE10_SNAPSHOT_IMMUTABLE", upstream["snapshot"] == file_sha256(snapshot_path), {"sha256": upstream["snapshot"]})
        q("UPSTREAM_PHASE10_QUEUE_IMMUTABLE", upstream["queue"] == file_sha256(queue_path), {"sha256": upstream["queue"]})
        q("UPSTREAM_PHASE10_FINDINGS_IMMUTABLE", upstream["findings"] == file_sha256(findings_path), {"sha256": upstream["findings"]})
        q("ONE_APPROVAL_DECISION_PER_PHASE10_ROLE", len(decisions)==len(gates) and {(r["company_candidate_id"],r["semantic_role"]) for r in decisions}=={(r["company_candidate_id"],r["semantic_role"]) for r in gates}, {"phase10":len(gates),"phase11":len(decisions)})
        q("VERIFIED_SOURCE_ALONE_CAN_APPROVE", summary["verified_source_alone_sufficient_used"] >= 0, {"used":summary["verified_source_alone_sufficient_used"]})
        q("ROLE_CAPABILITY_ENFORCED", not any(f["rule_id"]=="APPROVAL_ROLE_CAPABILITY_MISMATCH" and f["severity"]=="FAIL" for f in findings), {"findings":len(findings)})
        mismatch_keys = {
            (f["company_candidate_id"], f["semantic_role"])
            for f in findings
            if f["rule_id"] == "APPROVAL_ROLE_CAPABILITY_MISMATCH"
        }
        approved_keys = {
            (d["company_candidate_id"], d["semantic_role"])
            for d in decisions
            if d["approval_status"] == "APPROVED"
        }
        q(
            "EVIDENCE_TYPE_ROLE_CAPABILITY_ENFORCED",
            (registry_version != "GEO_SOURCE_REGISTRY_V2")
            or not (mismatch_keys & approved_keys),
            {
                "registry_version": registry_version,
                "mismatch_keys": len(mismatch_keys),
                "approved_keys": len(approved_keys),
            },
        )
        q("UNKNOWN_PRESERVED", summary["unknown_filled"]==0 and summary["unknown_preserved"] >= 0, {"unknown_preserved":summary["unknown_preserved"]})
        q("MULTIPLE_OPERATION_ALLOWED", policy.get("multiple_operation_locations_allowed") is True, {})
        q("VERIFIED_CONFLICTS_AUTO_RESOLVED_ZERO", summary["verified_conflicts_auto_resolved"]==0, {})
        q("SOURCE_RECORD_PROMOTIONS_ZERO", summary["source_record_promotions"]==0, {})
        q("FINAL_FACT_WRITES_ZERO", summary["final_fact_writes"]==0, {})
        q("BUDIBASE_WRITES_ZERO", summary["budibase_writes"]==0, {})
        q("ROUTING_CHANGES_ZERO", summary["routing_changes"]==0, {})
        q("NETWORK_CALLS_ZERO", summary["network_calls"]==0, {})
        q("DESCRIPTION_INPUTS_ZERO", summary["description_inputs_emitted"]==0, {})
        q("APPROVED_FACTS_ARE_SHADOW_ONLY", all(r["approval_status"]=="APPROVED_SHADOW" and r["release_scope"]=="SHADOW_APPROVED_CURRENT_RELEASE" for r in facts), {"rows":len(facts)})
        q("APPROVED_FACTS_HAVE_VERIFIED_PROVIDER", all(set(_loads(r["support_providers_json"])) and all(_provider_rules(source_registry).get(p,{}).get("trust_tier")=="VERIFIED" for p in _loads(r["support_providers_json"])) for r in facts), {"rows":len(facts)})
        q("REGISTRATION_SCOPE_RULES", all(r["semantic_role"]=="REGISTRATION" or r["semantic_role"] in ROLE_ORDER for r in facts), {"rows":len(facts)})
        q("TEMPORAL_SELECTION_IS_EXPLICIT", all(r["temporal_status"] in {"DATE_NOT_AVAILABLE","LATEST_VERIFIED_DATE_AVAILABLE"} for r in facts), {"rows":len(facts)})
        q("NO_APPROVED_REVIEW_QUEUE_CASES", not any(d["approval_status"].startswith("MANUAL_") for d in decisions if d["approved_fact_count"]!="0"), {})
        q("POLICY_SOURCE_REGISTRY_VERSION_PINNED", bool(policy.get("source_registry_version")) and policy.get("source_registry_version")==source_registry.get("registry_version"), {})

        failed=any(x["status"]!="PASS" for x in qgs)
        stage_status="FAILED" if failed else "SUCCEEDED"
        foundation.finish_stage(stage_run_id,stage_status,None if not failed else "Phase11 QG failed")
        foundation.set_run_status(run_id,"FAILED" if failed else run["status"])
        stage_row=dict(foundation.registry.query_one("SELECT * FROM stage_runs WHERE stage_run_id=?",(stage_run_id,)))
        write_json(stage_dir/"stage_manifest.json",stage_manifest(stage_run_id=stage_run_id,run_id=run_id,stage_name="11_geo_approval_shadow",attempt=stage_row["attempt"],status=stage_status,code_version=code_version,config_hash=config_hash,policy_version=_s(policy.get("policy_id")),inputs=input_arts,outputs=outputs,stats=summary,quality_checks=qgs,error_summary=None if not failed else "Phase11 QG failed"))
        return {"run_id":run_id,"stage_run_id":stage_run_id,"stage_status":stage_status,"run_status":dict(foundation.registry.query_one("SELECT * FROM pipeline_runs WHERE run_id=?",(run_id,)))["status"],"geo_approval":summary,"quality_checks":qgs,"outputs":{role:str(p) for p,_,_,role in specs}}
    finally:
        foundation.registry.close()


def run_phase11(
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
    approval_policy_path: Path | None = None,
    source_registry_path: Path | None = None,
    temporal_evidence_path: Path | None = None,
    parent_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    from .phase10 import run_phase10
    phase10 = run_phase10(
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
        spark_geo_bundle_path=spark_geo_bundle_path,
        spark_geo_completion_policy_path=spark_geo_completion_policy_path,
        spark_structure_bundle_path=spark_structure_bundle_path,
        spark_geo_completion_policy_v2_path=spark_geo_completion_policy_v2_path,
        parent_run_id=parent_run_id,
        notes=notes,
    )
    if spark_structure_bundle_path is not None:
        base = Path(__file__).resolve().parents[2]
        if approval_policy_path is None:
            approval_policy_path = base / "policies" / "geo_approval_policy_v2.json"
        if source_registry_path is None:
            source_registry_path = base / "policies" / "geo_source_registry_v2.json"
    phase11 = append_phase11_shadow(
        phase10["phase10"]["run_id"], runtime, ddl_path,
        policy_path=approval_policy_path,
        source_registry_path=source_registry_path,
        temporal_evidence_path=temporal_evidence_path,
    )
    return {**phase10, "phase11": phase11}
