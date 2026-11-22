from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROLE_ORDER = ("REGISTRATION", "HEADQUARTERS", "OPERATION")
ELIGIBLE_GATE_STATUSES = {"AUTO_ELIGIBLE_VERIFIED", "VERIFIED_SOURCE_PREFERRED"}
MANUAL_GATE_STATUSES = {"MANUAL_VERIFICATION_REQUIRED", "MANUAL_REVIEW_REQUIRED", "MANUAL_ADJUDICATION_REQUIRED"}
VALID_PHASE08_STATUSES = {"RESOLVED", "UNKNOWN", "REVIEW", "CONFLICT"}

GATE_FIELDS = [
    "geo_gate_decision_id", "company_candidate_id", "semantic_role",
    "phase08_resolution_status", "phase08_resolution_reason",
    "gate_status", "candidate_snapshot_included", "adjudication_required",
    "logical_location_count", "fact_candidate_count",
    "phase08_fact_candidate_ids_json", "phase08_location_candidate_ids_json",
    "trusted_fact_candidate_ids_json", "unverified_fact_candidate_ids_json",
    "unclassified_fact_candidate_ids_json", "eligible_fact_candidate_ids_json",
    "suppressed_fact_candidate_ids_json", "trusted_providers_json",
    "adjudication_queue_id", "gate_reason", "policy_id",
]

SNAPSHOT_FIELDS = [
    "geo_snapshot_candidate_id", "geo_gate_decision_id", "snapshot_status",
    "geo_fact_candidate_id", "company_candidate_id", "semantic_role",
    "location_candidate_id", "location_candidate_type", "precision",
    "normalized_region", "normalized_address", "latitude", "longitude",
    "candidate_status", "support_rule", "support_count",
    "support_evidence_ids_json", "support_providers_json",
    "support_source_record_ids_json", "support_relationship_types_json",
    "verification_tier", "trusted_support_providers_json",
    "phase08_policy_id", "phase09_policy_id",
]

QUEUE_FIELDS = [
    "adjudication_queue_id", "geo_gate_decision_id", "company_candidate_id",
    "semantic_role", "phase08_resolution_status", "phase08_resolution_reason",
    "required_action", "queue_status", "auto_resolution_allowed",
    "fact_candidate_ids_json", "location_candidate_ids_json",
    "candidate_preview_json",
    "trusted_fact_candidate_ids_json", "unverified_fact_candidate_ids_json",
    "unclassified_fact_candidate_ids_json",
    "phase08_finding_ids_json", "phase08_finding_rule_ids_json",
    "phase08_findings_preview_json",
    "policy_id",
]

ADJUDICATION_TEMPLATE_FIELDS = QUEUE_FIELDS + [
    "adjudication_action", "selected_fact_candidate_ids_json",
    "decision_reason", "adjudicator", "decision_timestamp", "decision_source",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "semantic_role", "severity",
    "rule_id", "message", "details_json",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def stable_geo_gate_decision_id(company_candidate_id: str, semantic_role: str) -> str:
    return _stable_id("GGATE", company_candidate_id, semantic_role)


def stable_adjudication_queue_id(company_candidate_id: str, semantic_role: str) -> str:
    return _stable_id("GADJ", company_candidate_id, semantic_role)


def stable_snapshot_candidate_id(gate_decision_id: str, geo_fact_candidate_id: str) -> str:
    return _stable_id("GSNAP", gate_decision_id, geo_fact_candidate_id)


def stable_gate_finding_id(company_candidate_id: str, semantic_role: str, rule_id: str, details: dict) -> str:
    return _stable_id(
        "GGF",
        company_candidate_id,
        semantic_role,
        rule_id,
        json.dumps(details, ensure_ascii=False, sort_keys=True),
    )


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _loads_list(value: object) -> list[str]:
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


def _j(values) -> str:
    return json.dumps(sorted({str(v) for v in values if str(v).strip()}), ensure_ascii=False)


def _finding(company_id: str, role: str, severity: str, rule_id: str, message: str, details: dict) -> dict:
    return {
        "finding_id": stable_gate_finding_id(company_id, role, rule_id, details),
        "company_candidate_id": company_id,
        "semantic_role": role,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def gate_geo_candidates(
    facts: list[dict],
    resolutions: list[dict],
    semantic_findings: list[dict],
    policy: dict,
) -> tuple[list[dict], list[dict], list[dict], list[dict], list[dict]]:
    """Gate Phase08 candidates using explicit evidence-source trust.

    Verified tier: providers listed in policy.trusted_providers (currently DADATA, SPARK).
    Unverified tier: SOURCE_RECORD and any explicitly configured unverified provider.

    Rules:
    * verified facts may enter the shadow candidate snapshot;
    * unverified facts are retained for provenance but never auto-eligible;
    * an unverified fact cannot create a conflict against a verified fact;
    * conflicting verified facts remain manual-adjudication cases;
    * REVIEW is never auto-promoted and UNKNOWN is never filled.
    """
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase09 requires shadow/non-routing mode")
    if policy.get("candidate_gate") is not True or policy.get("unknown_is_preserved") is not True:
        raise ValueError("Phase09 requires candidate gate with UNKNOWN preservation")
    forbidden_true = (
        "auto_resolve_conflicts", "auto_promote_review", "auto_fill_unknown",
        "write_final_facts", "routing_changes", "network_enabled", "budibase_writes",
        "unverified_source_auto_eligible",
    )
    if any(policy.get(key) is not False for key in forbidden_true):
        raise ValueError("Phase09 policy enables forbidden automatic/final behavior")
    if policy.get("verified_source_priority_enabled") is not True:
        raise ValueError("Phase09 V2 requires verified-source priority")
    if policy.get("unverified_cannot_create_conflict_against_trusted") is not True:
        raise ValueError("Unverified evidence must not conflict against verified evidence")
    if policy.get("trusted_provider_conflict_requires_manual") is not True:
        raise ValueError("Verified-provider conflicts must remain manual")

    trusted_providers = {_s(v).upper() for v in policy.get("trusted_providers", []) if _s(v)}
    unverified_providers = {_s(v).upper() for v in policy.get("unverified_providers", []) if _s(v)}
    if not trusted_providers or trusted_providers & unverified_providers:
        raise ValueError("Provider trust tiers must be non-empty and disjoint")

    policy_id = _s(policy.get("policy_id"))
    fact_by_id = {_s(r.get("geo_fact_candidate_id")): r for r in facts if _s(r.get("geo_fact_candidate_id"))}
    facts_by_company_role: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for fact in facts:
        facts_by_company_role[(_s(fact.get("company_candidate_id")), _s(fact.get("semantic_role")))].append(fact)

    findings_by_company_role: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for finding in semantic_findings:
        role = _s(finding.get("semantic_role"))
        if role in ROLE_ORDER:
            findings_by_company_role[(_s(finding.get("company_candidate_id")), role)].append(finding)

    def provider_tier(fact: dict) -> tuple[str, list[str], list[str], list[str]]:
        providers = {_s(v).upper() for v in _loads_list(fact.get("support_providers_json")) if _s(v)}
        trusted = sorted(providers & trusted_providers)
        unverified = sorted(providers & unverified_providers)
        unclassified = sorted(providers - trusted_providers - unverified_providers)
        if trusted:
            return "VERIFIED", trusted, unverified, unclassified
        if unclassified or not providers:
            return "UNCLASSIFIED", trusted, unverified, unclassified
        return "UNVERIFIED", trusted, unverified, unclassified

    gates: list[dict] = []
    snapshot: list[dict] = []
    queue: list[dict] = []
    templates: list[dict] = []
    gate_findings: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    for resolution in resolutions:
        company_id = _s(resolution.get("company_candidate_id"))
        role = _s(resolution.get("semantic_role"))
        status = _s(resolution.get("resolution_status"))
        key = (company_id, role)
        gate_id = stable_geo_gate_decision_id(company_id, role)
        queue_id = stable_adjudication_queue_id(company_id, role)

        if key in seen_keys:
            gate_findings.append(_finding(
                company_id, role, "FAIL", "GEO_GATE_DUPLICATE_ROLE_RESOLUTION",
                "More than one Phase08 role-resolution row exists for the same company and role.",
                {"company_candidate_id": company_id, "semantic_role": role},
            ))
            continue
        seen_keys.add(key)

        listed_fact_ids = _loads_list(resolution.get("fact_candidate_ids_json"))
        listed_set = set(listed_fact_ids)
        actual_role_facts = sorted(
            facts_by_company_role.get(key, []), key=lambda r: _s(r.get("geo_fact_candidate_id"))
        )
        actual_fact_ids = [_s(r.get("geo_fact_candidate_id")) for r in actual_role_facts]
        missing_fact_ids = sorted(listed_set - set(fact_by_id))
        cross_role_fact_ids = sorted(
            fid for fid in listed_fact_ids
            if fid in fact_by_id and (
                _s(fact_by_id[fid].get("company_candidate_id")) != company_id
                or _s(fact_by_id[fid].get("semantic_role")) != role
            )
        )

        invalid_details = {}
        if role not in ROLE_ORDER:
            invalid_details["unknown_role"] = role
        if missing_fact_ids:
            invalid_details["missing_fact_candidate_ids"] = missing_fact_ids
        if cross_role_fact_ids:
            invalid_details["cross_role_fact_candidate_ids"] = cross_role_fact_ids
        if set(listed_fact_ids) != set(actual_fact_ids):
            invalid_details["listed_fact_ids"] = sorted(listed_fact_ids)
            invalid_details["actual_role_fact_ids"] = sorted(actual_fact_ids)
        if status not in VALID_PHASE08_STATUSES:
            invalid_details["unexpected_resolution_status"] = status
        if status == "UNKNOWN" and listed_fact_ids:
            invalid_details["unknown_contains_fact_candidates"] = sorted(listed_fact_ids)
        if status == "RESOLVED" and not listed_fact_ids:
            invalid_details["resolved_without_fact_candidates"] = True

        tier_by_fact: dict[str, str] = {}
        trusted_ids: list[str] = []
        unverified_ids: list[str] = []
        unclassified_ids: list[str] = []
        trusted_provider_hits: set[str] = set()
        for fact in actual_role_facts:
            fid = _s(fact.get("geo_fact_candidate_id"))
            if fid not in listed_set:
                continue
            tier, trusted_hits, _, _ = provider_tier(fact)
            tier_by_fact[fid] = tier
            trusted_provider_hits.update(trusted_hits)
            if tier == "VERIFIED":
                trusted_ids.append(fid)
            elif tier == "UNVERIFIED":
                unverified_ids.append(fid)
            else:
                unclassified_ids.append(fid)

        eligible_ids: list[str] = []
        suppressed_ids: list[str] = []
        gate_status = "BLOCKED_INVALID" if invalid_details else ""
        gate_reason = "PHASE08_INPUT_INCONSISTENT" if invalid_details else ""

        if invalid_details:
            gate_findings.append(_finding(
                company_id, role, "FAIL", "GEO_GATE_PHASE08_INPUT_INCONSISTENT",
                "Phase08 semantic inputs are internally inconsistent; Phase09 blocks this role.",
                invalid_details,
            ))
        elif status == "UNKNOWN":
            gate_status = "PRESERVE_UNKNOWN"
            gate_reason = "PHASE08_UNKNOWN_NO_DIRECT_RESOLVED_ROLE_FACT"
        elif status == "REVIEW":
            gate_status = "MANUAL_REVIEW_REQUIRED"
            gate_reason = "PHASE08_REVIEW_REQUIRES_HUMAN_EVIDENCE_REVIEW"
            suppressed_ids = sorted(unverified_ids + unclassified_ids)
        elif status == "RESOLVED":
            if trusted_ids:
                gate_status = "AUTO_ELIGIBLE_VERIFIED"
                gate_reason = "VERIFIED_PROVIDER_SUPPORT_PRESENT"
                eligible_ids = sorted(trusted_ids)
                suppressed_ids = sorted(unverified_ids + unclassified_ids)
            else:
                gate_status = "MANUAL_VERIFICATION_REQUIRED"
                gate_reason = "ONLY_UNVERIFIED_OR_UNCLASSIFIED_EVIDENCE"
                suppressed_ids = sorted(unverified_ids + unclassified_ids)
        elif status == "CONFLICT":
            if len(trusted_ids) == 1:
                gate_status = "VERIFIED_SOURCE_PREFERRED"
                gate_reason = "UNVERIFIED_CONFLICT_SUPPRESSED_BY_VERIFIED_PROVIDER"
                eligible_ids = sorted(trusted_ids)
                suppressed_ids = sorted(unverified_ids + unclassified_ids)
            elif len(trusted_ids) >= 2:
                gate_status = "MANUAL_ADJUDICATION_REQUIRED"
                gate_reason = "MULTIPLE_VERIFIED_FACTS_CONFLICT"
                suppressed_ids = sorted(unverified_ids + unclassified_ids)
            else:
                gate_status = "MANUAL_VERIFICATION_REQUIRED"
                gate_reason = "CONFLICT_HAS_NO_VERIFIED_PROVIDER_SUPPORT"
                suppressed_ids = sorted(unverified_ids + unclassified_ids)

        include_snapshot = gate_status in ELIGIBLE_GATE_STATUSES
        adjudication_required = gate_status in MANUAL_GATE_STATUSES
        gate_row = {
            "geo_gate_decision_id": gate_id,
            "company_candidate_id": company_id,
            "semantic_role": role,
            "phase08_resolution_status": status,
            "phase08_resolution_reason": _s(resolution.get("resolution_reason")),
            "gate_status": gate_status,
            "candidate_snapshot_included": "1" if include_snapshot else "0",
            "adjudication_required": "1" if adjudication_required else "0",
            "logical_location_count": _s(resolution.get("logical_location_count")),
            "fact_candidate_count": _s(resolution.get("fact_candidate_count")),
            "phase08_fact_candidate_ids_json": _j(listed_fact_ids),
            "phase08_location_candidate_ids_json": _j(_loads_list(resolution.get("location_candidate_ids_json"))),
            "trusted_fact_candidate_ids_json": _j(trusted_ids),
            "unverified_fact_candidate_ids_json": _j(unverified_ids),
            "unclassified_fact_candidate_ids_json": _j(unclassified_ids),
            "eligible_fact_candidate_ids_json": _j(eligible_ids),
            "suppressed_fact_candidate_ids_json": _j(suppressed_ids),
            "trusted_providers_json": _j(trusted_provider_hits),
            "adjudication_queue_id": queue_id if adjudication_required else "",
            "gate_reason": gate_reason,
            "policy_id": policy_id,
        }
        gates.append(gate_row)

        if include_snapshot:
            eligible_set = set(eligible_ids)
            for fact in actual_role_facts:
                fid = _s(fact.get("geo_fact_candidate_id"))
                if fid not in eligible_set:
                    continue
                _, trusted_hits, _, _ = provider_tier(fact)
                snapshot.append({
                    "geo_snapshot_candidate_id": stable_snapshot_candidate_id(gate_id, fid),
                    "geo_gate_decision_id": gate_id,
                    "snapshot_status": "ELIGIBLE_SHADOW_CANDIDATE",
                    "geo_fact_candidate_id": fid,
                    "company_candidate_id": company_id,
                    "semantic_role": role,
                    "location_candidate_id": _s(fact.get("location_candidate_id")),
                    "location_candidate_type": _s(fact.get("location_candidate_type")),
                    "precision": _s(fact.get("precision")),
                    "normalized_region": _s(fact.get("normalized_region")),
                    "normalized_address": _s(fact.get("normalized_address")),
                    "latitude": _s(fact.get("latitude")),
                    "longitude": _s(fact.get("longitude")),
                    "candidate_status": _s(fact.get("candidate_status")),
                    "support_rule": _s(fact.get("support_rule")),
                    "support_count": _s(fact.get("support_count")),
                    "support_evidence_ids_json": _s(fact.get("support_evidence_ids_json")),
                    "support_providers_json": _s(fact.get("support_providers_json")),
                    "support_source_record_ids_json": _s(fact.get("support_source_record_ids_json")),
                    "support_relationship_types_json": _s(fact.get("support_relationship_types_json")),
                    "verification_tier": "VERIFIED",
                    "trusted_support_providers_json": _j(trusted_hits),
                    "phase08_policy_id": _s(fact.get("policy_id")),
                    "phase09_policy_id": policy_id,
                })

        if adjudication_required:
            role_findings = findings_by_company_role.get(key, [])
            candidate_preview = []
            for fact in actual_role_facts:
                fid = _s(fact.get("geo_fact_candidate_id"))
                if fid not in listed_set:
                    continue
                tier, trusted_hits, unverified_hits, unclassified_hits = provider_tier(fact)
                candidate_preview.append({
                    "geo_fact_candidate_id": fid,
                    "location_candidate_id": _s(fact.get("location_candidate_id")),
                    "location_candidate_type": _s(fact.get("location_candidate_type")),
                    "normalized_region": _s(fact.get("normalized_region")),
                    "normalized_address": _s(fact.get("normalized_address")),
                    "candidate_status": _s(fact.get("candidate_status")),
                    "support_rule": _s(fact.get("support_rule")),
                    "support_providers": _loads_list(fact.get("support_providers_json")),
                    "provider_tier": tier,
                    "trusted_provider_hits": trusted_hits,
                    "unverified_provider_hits": unverified_hits,
                    "unclassified_provider_hits": unclassified_hits,
                    "support_evidence_ids": _loads_list(fact.get("support_evidence_ids_json")),
                })
            finding_preview = [
                {
                    "finding_id": _s(f.get("finding_id")),
                    "rule_id": _s(f.get("rule_id")),
                    "severity": _s(f.get("severity")),
                    "message": _s(f.get("message")),
                    "details": json.loads(f.get("details_json") or "{}"),
                }
                for f in role_findings
            ]
            required_action = {
                "MANUAL_VERIFICATION_REQUIRED": "MANUAL_VERIFICATION",
                "MANUAL_REVIEW_REQUIRED": "MANUAL_REVIEW",
                "MANUAL_ADJUDICATION_REQUIRED": "MANUAL_ADJUDICATION",
            }[gate_status]
            qrow = {
                "adjudication_queue_id": queue_id,
                "geo_gate_decision_id": gate_id,
                "company_candidate_id": company_id,
                "semantic_role": role,
                "phase08_resolution_status": status,
                "phase08_resolution_reason": _s(resolution.get("resolution_reason")),
                "required_action": required_action,
                "queue_status": "PENDING_MANUAL",
                "auto_resolution_allowed": "0",
                "fact_candidate_ids_json": _j(listed_fact_ids),
                "location_candidate_ids_json": _j(_loads_list(resolution.get("location_candidate_ids_json"))),
                "candidate_preview_json": json.dumps(candidate_preview, ensure_ascii=False, sort_keys=True),
                "trusted_fact_candidate_ids_json": _j(trusted_ids),
                "unverified_fact_candidate_ids_json": _j(unverified_ids),
                "unclassified_fact_candidate_ids_json": _j(unclassified_ids),
                "phase08_finding_ids_json": _j(_s(f.get("finding_id")) for f in role_findings),
                "phase08_finding_rule_ids_json": _j(_s(f.get("rule_id")) for f in role_findings),
                "phase08_findings_preview_json": json.dumps(finding_preview, ensure_ascii=False, sort_keys=True),
                "policy_id": policy_id,
            }
            queue.append(qrow)
            templates.append({
                **qrow,
                "adjudication_action": "",
                "selected_fact_candidate_ids_json": "",
                "decision_reason": "",
                "adjudicator": "",
                "decision_timestamp": "",
                "decision_source": "",
            })

    gates.sort(key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"]) if r["semantic_role"] in ROLE_ORDER else 99))
    snapshot.sort(key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"]), r["geo_fact_candidate_id"]))
    queue.sort(key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"])))
    templates.sort(key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"])))
    gate_findings.sort(key=lambda r: (r["severity"], r["rule_id"], r["finding_id"]))
    return gates, snapshot, queue, templates, gate_findings

def validate_adjudication_rows(queue: list[dict], decisions: list[dict], facts: list[dict]) -> dict:
    """Validate a manually completed Phase09 adjudication template without applying it."""
    queue_by_id = {_s(r.get("adjudication_queue_id")): r for r in queue}
    fact_by_id = {_s(r.get("geo_fact_candidate_id")): r for r in facts}
    issues: list[dict] = []
    valid_rows = 0
    seen: set[str] = set()
    allowed_actions = {"SELECT_CANDIDATE", "KEEP_UNKNOWN", "DEFER"}

    for row_no, row in enumerate(decisions, 2):
        qid = _s(row.get("adjudication_queue_id"))
        action = _s(row.get("adjudication_action"))
        if not action:
            continue
        if qid in seen:
            issues.append({"row": row_no, "code": "DUPLICATE_QUEUE_DECISION", "adjudication_queue_id": qid})
            continue
        seen.add(qid)
        q = queue_by_id.get(qid)
        if not q:
            issues.append({"row": row_no, "code": "UNKNOWN_QUEUE_ID", "adjudication_queue_id": qid})
            continue
        if action not in allowed_actions:
            issues.append({"row": row_no, "code": "INVALID_ACTION", "action": action})
            continue
        selected = _loads_list(row.get("selected_fact_candidate_ids_json"))
        available = set(_loads_list(q.get("fact_candidate_ids_json")))
        if action == "SELECT_CANDIDATE":
            if not selected:
                issues.append({"row": row_no, "code": "SELECT_REQUIRES_FACT", "adjudication_queue_id": qid})
                continue
            if not set(selected).issubset(available):
                issues.append({"row": row_no, "code": "SELECT_FACT_NOT_IN_QUEUE", "selected": sorted(selected), "available": sorted(available)})
                continue
            role = _s(q.get("semantic_role"))
            if role in {"REGISTRATION", "HEADQUARTERS"} and len(set(selected)) != 1:
                issues.append({"row": row_no, "code": "SINGLE_LOCATION_ROLE_REQUIRES_ONE_FACT", "role": role, "selected": sorted(selected)})
                continue
            if any(fid not in fact_by_id for fid in selected):
                issues.append({"row": row_no, "code": "SELECT_FACT_MISSING_UPSTREAM", "selected": sorted(selected)})
                continue
            if not _s(row.get("decision_reason")) or not _s(row.get("adjudicator")):
                issues.append({"row": row_no, "code": "MANUAL_DECISION_REQUIRES_REASON_AND_ADJUDICATOR", "adjudication_queue_id": qid})
                continue
        else:
            if selected:
                issues.append({"row": row_no, "code": "NON_SELECT_ACTION_MUST_NOT_SELECT_FACTS", "action": action})
                continue
            if action == "KEEP_UNKNOWN" and (not _s(row.get("decision_reason")) or not _s(row.get("adjudicator"))):
                issues.append({"row": row_no, "code": "KEEP_UNKNOWN_REQUIRES_REASON_AND_ADJUDICATOR", "adjudication_queue_id": qid})
                continue
        valid_rows += 1

    return {
        "status": "PASS" if not issues else "FAIL",
        "queue_rows": len(queue),
        "decision_rows_with_action": sum(1 for r in decisions if _s(r.get("adjudication_action"))),
        "valid_decision_rows": valid_rows,
        "issues": issues,
        "note": "Validation only. Decisions are not applied and do not create final facts.",
    }


def summarize_gate(gates: list[dict], snapshot: list[dict], queue: list[dict], findings: list[dict], policy: dict) -> dict:
    by_role: dict[str, dict] = {}
    for role in ROLE_ORDER:
        subset = [r for r in gates if r.get("semantic_role") == role]
        by_role[role] = {
            "rows": len(subset),
            "gate_status_counts": dict(Counter(r.get("gate_status") for r in subset)),
            "snapshot_rows": sum(1 for r in snapshot if r.get("semantic_role") == role),
            "manual_queue_rows": sum(1 for r in queue if r.get("semantic_role") == role),
        }
    return {
        "policy_id": policy.get("policy_id"),
        "mode": policy.get("mode"),
        "pipeline_gating": policy.get("gating"),
        "candidate_gate": policy.get("candidate_gate"),
        "trusted_providers": sorted(policy.get("trusted_providers", [])),
        "unverified_providers": sorted(policy.get("unverified_providers", [])),
        "companies": len({r.get("company_candidate_id") for r in gates}),
        "gate_rows": len(gates),
        "gate_status_counts": dict(Counter(r.get("gate_status") for r in gates)),
        "candidate_snapshot_rows": len(snapshot),
        "manual_queue_rows": len(queue),
        "manual_verification_rows": sum(1 for r in queue if r.get("required_action") == "MANUAL_VERIFICATION"),
        "manual_review_rows": sum(1 for r in queue if r.get("required_action") == "MANUAL_REVIEW"),
        "manual_adjudication_rows": sum(1 for r in queue if r.get("required_action") == "MANUAL_ADJUDICATION"),
        "phase08_conflicts_reclassified_by_source_tier": sum(1 for r in gates if r.get("phase08_resolution_status") == "CONFLICT" and r.get("gate_status") == "VERIFIED_SOURCE_PREFERRED"),
        "source_tier_overrides_applied": sum(1 for r in gates if r.get("gate_status") == "VERIFIED_SOURCE_PREFERRED"),
        "suppressed_unverified_fact_candidates": sum(len(_loads_list(r.get("suppressed_fact_candidate_ids_json"))) for r in gates),
        "trusted_conflicts_auto_resolved": 0,
        "auto_resolved_conflicts": 0,
        "auto_promoted_review": 0,
        "unknown_filled": 0,
        "manual_decisions_applied": 0,
        "final_fact_writes": 0,
        "network_calls": 0,
        "budibase_writes": 0,
        "routing_changes": 0,
        "by_role": by_role,
        "findings": dict(Counter(r.get("severity") for r in findings)),
        "finding_rules": dict(Counter(r.get("rule_id") for r in findings)),
    }
