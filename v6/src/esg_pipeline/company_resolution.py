from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .dadata_evidence import normalize_inn

VERIFICATION_STATUSES = (
    "VERIFIED_DADATA_INN",
    "UNVERIFIED_NOT_CHECKED",
    "UNVERIFIED_NOT_FOUND",
    "UNVERIFIED_PROVIDER_ERROR",
    "CONFLICT_DADATA_INN",
    "INVALID_IDENTIFIER",
    "EVIDENCE_INCONSISTENT",
)

_NAME_OPF_PHRASES = tuple(sorted({
    "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ",
    "ПУБЛИЧНОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО",
    "НЕПУБЛИЧНОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО",
    "ЗАКРЫТОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО",
    "ОТКРЫТОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО",
    "АКЦИОНЕРНОЕ ОБЩЕСТВО",
    "ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ УНИТАРНОЕ ПРЕДПРИЯТИЕ",
    "ГОСУДАРСТВЕННОЕ ОБЛАСТНОЕ УНИТАРНОЕ ПРЕДПРИЯТИЕ",
    "ГОСУДАРСТВЕННОЕ УНИТАРНОЕ ПРЕДПРИЯТИЕ",
    "МУНИЦИПАЛЬНОЕ УНИТАРНОЕ ПРЕДПРИЯТИЕ",
    "ГОСУДАРСТВЕННОЕ ОБЛАСТНОЕ КАЗЕННОЕ УЧРЕЖДЕНИЕ",
    "ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ БЮДЖЕТНОЕ УЧРЕЖДЕНИЕ",
    "САНКТ-ПЕТЕРБУРГСКОЕ ГОСУДАРСТВЕННОЕ БЮДЖЕТНОЕ УЧРЕЖДЕНИЕ",
    "ГОСУДАРСТВЕННОЕ БЮДЖЕТНОЕ УЧРЕЖДЕНИЕ",
    "ГОСУДАРСТВЕННОЕ КАЗЕННОЕ УЧРЕЖДЕНИЕ",
    "МУНИЦИПАЛЬНОЕ КАЗЕННОЕ ПРЕДПРИЯТИЕ",
    "МУНИЦИПАЛЬНОЕ ПРЕДПРИЯТИЕ",
    "ГОСУДАРСТВЕННОЕ БУ",
    "НЕПУБЛИЧНОЕ АО",
    "ПУБЛИЧНОЕ АО",
    "ОТКРЫТОЕ АО",
    "ЗАКРЫТОЕ АО",
    "ГОУП",
    "СПБ",
    "ФГУП",
    "ФГБУ",
    "ГОКУ",
    "ГБУ",
    "ГКУ",
    "ГУП",
    "МУП",
    "ПАО",
    "НАО",
    "ЗАО",
    "ОАО",
    "ООО",
    "АО",
    "БУ",
}, key=len, reverse=True))


def stable_company_candidate_id(identifier_type: str, identifier_value: str) -> str:
    kind = (identifier_type or "").strip().upper()
    value = (identifier_value or "").strip()
    if not kind or not value:
        return ""
    digest = hashlib.sha256(f"{kind}|{value}".encode("utf-8")).hexdigest()[:24]
    return f"CMP_{digest}"


def _name_tokens(value: object) -> list[str]:
    text = str(value or "").upper().replace("Ё", "Е")
    for phrase in _NAME_OPF_PHRASES:
        text = text.replace(phrase, " ")
    text = re.sub(r"[^0-9A-ZА-Я]+", " ", text)
    return [token for token in text.split() if token]


def compare_names(source_name: object, dadata_name: object) -> str:
    source_tokens = _name_tokens(source_name)
    dadata_tokens = _name_tokens(dadata_name)
    if not dadata_tokens:
        return "DADATA_NAME_UNAVAILABLE"
    if not source_tokens:
        return "SOURCE_NAME_UNAVAILABLE"
    if source_tokens == dadata_tokens:
        return "EXACT_CORE_ORDER"
    if Counter(source_tokens) == Counter(dadata_tokens):
        return "SAME_CORE_TOKENS_DIFFERENT_ORDER"
    return "DIFFERENT_CORE_NAME"


def _best_source_name(rows: list[dict[str, str]], field: str) -> str:
    values = [str(row.get(field) or "").strip() for row in rows if str(row.get(field) or "").strip()]
    if not values:
        return ""
    counts = Counter(values)
    return sorted(counts, key=lambda value: (-counts[value], -len(value), value.casefold(), value))[0]


def _best_name_relation(rows: list[dict[str, str]], dadata_name: str) -> str:
    candidates = []
    for row in rows:
        source = str(row.get("CompanyNameOfficial") or row.get("CompanyName") or "").strip()
        candidates.append(compare_names(source, dadata_name))
    rank = {
        "EXACT_CORE_ORDER": 0,
        "SAME_CORE_TOKENS_DIFFERENT_ORDER": 1,
        "DIFFERENT_CORE_NAME": 2,
        "SOURCE_NAME_UNAVAILABLE": 3,
        "DADATA_NAME_UNAVAILABLE": 4,
    }
    return min(candidates or ["SOURCE_NAME_UNAVAILABLE"], key=lambda item: rank.get(item, 99))


def _distinct_name_cores(rows: list[dict[str, str]]) -> set[tuple[str, ...]]:
    cores: set[tuple[str, ...]] = set()
    for row in rows:
        source = str(row.get("CompanyNameOfficial") or row.get("CompanyName") or "").strip()
        tokens = tuple(_name_tokens(source))
        if tokens:
            cores.add(tokens)
    return cores


def _outcome_priority(outcome: str) -> int:
    return {"PASS": 0, "REVIEW": 1, "FAIL": 2}.get(outcome, 99)


def _max_outcome(outcomes: list[str]) -> str:
    return max(outcomes or ["PASS"], key=_outcome_priority)


def _policy_outcome(policy: dict[str, Any], key: str) -> str:
    value = str(policy["rules"][key]).upper()
    if value not in {"PASS", "REVIEW", "FAIL"}:
        raise ValueError(f"invalid outcome in company resolution policy: {key}={value}")
    return value


def resolve_companies(rows: list[dict[str, str]], policy: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    """Resolve source rows into deterministic company candidates without mutating or routing rows.

    The only merge key is a valid INN. Names never merge companies. Dadata legal status is
    carried as evidence but never used to decide identity or routing.
    """
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    invalid_rows: list[dict[str, str]] = []
    for row in rows:
        inn = normalize_inn(row.get("INN", ""))
        if inn:
            grouped[inn].append(row)
        else:
            invalid_rows.append(row)

    candidates: list[dict[str, str]] = []
    links: list[dict[str, str]] = []
    findings: list[dict[str, str]] = []

    def add_finding(*, scope: str, source_record_id: str = "", company_candidate_id: str = "", inn: str = "", rule_id: str, outcome: str, message: str) -> None:
        findings.append({
            "scope": scope,
            "source_record_id": source_record_id,
            "company_candidate_id": company_candidate_id,
            "INN": inn,
            "rule_id": rule_id,
            "outcome": outcome,
            "message": message,
        })

    for row in invalid_rows:
        outcome = _policy_outcome(policy, "invalid_identifier_outcome")
        add_finding(
            scope="SOURCE_RECORD",
            source_record_id=row.get("source_record_id", ""),
            inn=row.get("INN", ""),
            rule_id="IDENTITY_INVALID_INN",
            outcome=outcome,
            message="Source INN is not a valid 10/12-digit identifier; no Company candidate is created.",
        )
        link = dict(row)
        link.update({
            "company_candidate_id": "",
            "identifier_type": "INN",
            "identifier_value": "",
            "verification_status": "INVALID_IDENTIFIER",
            "resolution_outcome_shadow": outcome,
            "preferred_name_candidate": "",
            "preferred_name_source": "",
            "name_relation_to_dadata": "DADATA_NAME_UNAVAILABLE",
        })
        links.append(link)

    for inn in sorted(grouped):
        group = grouped[inn]
        company_id = stable_company_candidate_id("INN", inn)
        provider_statuses = {str(r.get("provider_status") or "") for r in group}
        response_ids = {str(r.get("dadata_response_id") or "") for r in group if str(r.get("dadata_response_id") or "")}
        dadata_inns = {normalize_inn(r.get("INN_dadata", "")) for r in group if str(r.get("INN_dadata") or "").strip()}
        dadata_names = {str(r.get("CompanyName_dadata") or "").strip() for r in group if str(r.get("CompanyName_dadata") or "").strip()}
        legal_statuses = {str(r.get("company_legal_status_dadata") or "").strip() for r in group if str(r.get("company_legal_status_dadata") or "").strip()}

        rule_outcomes: list[str] = []
        candidate_rules: list[str] = []

        if len(provider_statuses) != 1 or len(response_ids) > 1 or len(dadata_inns) > 1 or len(dadata_names) > 1 or len(legal_statuses) > 1:
            verification = "EVIDENCE_INCONSISTENT"
            outcome = _policy_outcome(policy, "evidence_inconsistent_outcome")
            rule_outcomes.append(outcome)
            candidate_rules.append("IDENTITY_DADATA_EVIDENCE_INCONSISTENT")
            add_finding(
                scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                rule_id="IDENTITY_DADATA_EVIDENCE_INCONSISTENT", outcome=outcome,
                message="Rows sharing one INN do not share one consistent Dadata evidence state.",
            )
        else:
            provider = next(iter(provider_statuses), "NOT_CHECKED") or "NOT_CHECKED"
            dadata_inn = next(iter(dadata_inns), "")
            if provider == "SUCCESS":
                if not dadata_inn:
                    verification = "CONFLICT_DADATA_INN"
                    outcome = _policy_outcome(policy, "dadata_success_missing_inn_outcome")
                    rule_outcomes.append(outcome)
                    candidate_rules.append("IDENTITY_DADATA_SUCCESS_MISSING_INN")
                    add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                                rule_id="IDENTITY_DADATA_SUCCESS_MISSING_INN", outcome=outcome,
                                message="Dadata SUCCESS evidence has no returned INN; identity is not verified.")
                elif dadata_inn != inn:
                    verification = "CONFLICT_DADATA_INN"
                    outcome = _policy_outcome(policy, "dadata_inn_mismatch_outcome")
                    rule_outcomes.append(outcome)
                    candidate_rules.append("IDENTITY_DADATA_INN_MISMATCH")
                    add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                                rule_id="IDENTITY_DADATA_INN_MISMATCH", outcome=outcome,
                                message="Dadata returned an INN different from the source INN; do not merge by returned name.")
                else:
                    verification = "VERIFIED_DADATA_INN"
                    rule_outcomes.append(_policy_outcome(policy, "verified_inn_outcome"))
            elif provider == "NOT_CHECKED":
                verification = "UNVERIFIED_NOT_CHECKED"
                outcome = _policy_outcome(policy, "not_checked_outcome")
                rule_outcomes.append(outcome); candidate_rules.append("IDENTITY_DADATA_NOT_CHECKED")
                add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                            rule_id="IDENTITY_DADATA_NOT_CHECKED", outcome=outcome,
                            message="No Dadata identity verification is available; source INN remains an unverified candidate identity.")
            elif provider == "NOT_FOUND":
                verification = "UNVERIFIED_NOT_FOUND"
                outcome = _policy_outcome(policy, "not_found_outcome")
                rule_outcomes.append(outcome); candidate_rules.append("IDENTITY_DADATA_NOT_FOUND")
                add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                            rule_id="IDENTITY_DADATA_NOT_FOUND", outcome=outcome,
                            message="Dadata did not find the source INN; source record is preserved and identity requires review.")
            else:
                verification = "UNVERIFIED_PROVIDER_ERROR"
                outcome = _policy_outcome(policy, "provider_error_outcome")
                rule_outcomes.append(outcome); candidate_rules.append("IDENTITY_DADATA_PROVIDER_ERROR")
                add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                            rule_id="IDENTITY_DADATA_PROVIDER_ERROR", outcome=outcome,
                            message="Provider failure prevents identity verification; it does not make the company invalid or inactive.")

        dadata_name = next(iter(dadata_names), "")
        relation = _best_name_relation(group, dadata_name)
        source_cores = _distinct_name_cores(group)
        if verification == "VERIFIED_DADATA_INN" and relation == "DIFFERENT_CORE_NAME":
            outcome = _policy_outcome(policy, "dadata_name_difference_outcome")
            rule_outcomes.append(outcome); candidate_rules.append("IDENTITY_DADATA_NAME_DIFFERS")
            add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                        rule_id="IDENTITY_DADATA_NAME_DIFFERS", outcome=outcome,
                        message="Source and Dadata names have different normalized cores. INN match verifies identity, but the naming difference is retained for review.")
        if len(source_cores) > 1:
            outcome = _policy_outcome(policy, "source_name_variants_outcome")
            rule_outcomes.append(outcome); candidate_rules.append("IDENTITY_SOURCE_NAME_VARIANTS")
            add_finding(scope="COMPANY_CANDIDATE", company_candidate_id=company_id, inn=inn,
                        rule_id="IDENTITY_SOURCE_NAME_VARIANTS", outcome=outcome,
                        message="Multiple materially different source-name cores share one INN. Rows are linked to one company candidate but the variation is preserved for review.")

        source_official = _best_source_name(group, "CompanyNameOfficial")
        source_display = _best_source_name(group, "CompanyName")
        if verification == "VERIFIED_DADATA_INN" and dadata_name:
            preferred_name = dadata_name
            preferred_source = "DADATA"
            preferred_verified = "1"
        elif source_official:
            preferred_name = source_official
            preferred_source = "SOURCE_OFFICIAL"
            preferred_verified = "0"
        else:
            preferred_name = source_display
            preferred_source = "SOURCE_DISPLAY"
            preferred_verified = "0"

        outcome = _max_outcome(rule_outcomes)
        provider = next(iter(provider_statuses), "NOT_CHECKED") or "NOT_CHECKED"
        response_id = next(iter(response_ids), "")
        dadata_inn = next(iter(dadata_inns), "")
        legal_status = next(iter(legal_statuses), "")
        taxonomy_assignments = sorted({
            (str(r.get("Sector") or ""), str(r.get("Industry") or ""), str(r.get("Subindustry") or ""))
            for r in group
        })
        candidate = {
            "company_candidate_id": company_id,
            "identifier_type": "INN",
            "identifier_value": inn,
            "verification_status": verification,
            "resolution_outcome_shadow": outcome,
            "provider_status": provider,
            "dadata_response_id": response_id,
            "INN_dadata": dadata_inn,
            "company_legal_status_dadata": legal_status,
            "CompanyName_dadata": dadata_name,
            "preferred_name_candidate": preferred_name,
            "preferred_name_source": preferred_source,
            "preferred_name_verified": preferred_verified,
            "name_relation_to_dadata": relation,
            "source_record_count": str(len(group)),
            "taxonomy_assignment_count": str(len(taxonomy_assignments)),
            "multi_label": "1" if len(taxonomy_assignments) > 1 else "0",
            "source_name_core_count": str(len(source_cores)),
            "source_official_name_candidate": source_official,
            "source_display_name_candidate": source_display,
            "resolution_rule_ids": "|".join(candidate_rules),
        }
        candidates.append(candidate)

        for row in group:
            link = dict(row)
            link.update({
                "company_candidate_id": company_id,
                "identifier_type": "INN",
                "identifier_value": inn,
                "verification_status": verification,
                "resolution_outcome_shadow": outcome,
                "preferred_name_candidate": preferred_name,
                "preferred_name_source": preferred_source,
                "name_relation_to_dadata": compare_names(row.get("CompanyNameOfficial") or row.get("CompanyName"), dadata_name),
            })
            links.append(link)

    links.sort(key=lambda row: (str(row.get("source_record_id") or ""), str(row.get("INN") or "")))
    return candidates, links, findings


def summarize(candidates: list[dict[str, str]], links: list[dict[str, str]], findings: list[dict[str, str]], policy: dict[str, Any]) -> dict[str, Any]:
    verification_counts = Counter(row.get("verification_status", "") for row in candidates)
    outcome_counts = Counter(row.get("resolution_outcome_shadow", "") for row in candidates)
    relation_counts = Counter(row.get("name_relation_to_dadata", "") for row in candidates)
    provider_counts = Counter(row.get("provider_status", "") for row in candidates)
    valid_links = [row for row in links if row.get("company_candidate_id")]
    return {
        "policy_id": policy.get("policy_id"),
        "mode": "shadow",
        "gating": False,
        "network_calls": 0,
        "routing_changed": False,
        "input_rows": len(links),
        "source_links": len(links),
        "candidate_companies": len(candidates),
        "unique_candidate_ids": len({row.get("company_candidate_id") for row in candidates}),
        "valid_identifier_links": len(valid_links),
        "invalid_identifier_rows": len(links) - len(valid_links),
        "verification_status_counts": dict(sorted(verification_counts.items())),
        "shadow_outcomes": dict(sorted(outcome_counts.items())),
        "provider_status_counts": dict(sorted(provider_counts.items())),
        "name_relation_counts": dict(sorted(relation_counts.items())),
        "multi_label_candidates": sum(row.get("multi_label") == "1" for row in candidates),
        "source_name_variant_candidates": sum(int(row.get("source_name_core_count") or "0") > 1 for row in candidates),
        "findings": len(findings),
        "critical_identity_rule": "valid INN is the only automatic company merge key; names never merge companies",
        "critical_status_rule": "company legal status is evidence only and does not affect identity resolution or routing in Phase05",
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        if not fields:
            return
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
