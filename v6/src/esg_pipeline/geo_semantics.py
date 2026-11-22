from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

FACT_FIELDS = [
    "geo_fact_candidate_id", "company_candidate_id", "semantic_role",
    "location_candidate_id", "location_candidate_type", "precision",
    "normalized_region", "normalized_address", "latitude", "longitude",
    "candidate_status", "support_rule", "support_count",
    "support_evidence_ids_json", "support_providers_json",
    "support_source_record_ids_json", "support_relationship_types_json",
    "policy_id",
]

RESOLUTION_FIELDS = [
    "company_candidate_id", "semantic_role", "resolution_status",
    "logical_location_count", "fact_candidate_count", "region_candidate_count",
    "address_candidate_count", "supporting_evidence_count",
    "has_unresolved_evidence", "fact_candidate_ids_json",
    "location_candidate_ids_json", "resolution_reason", "policy_id",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "semantic_role", "severity",
    "rule_id", "message", "details_json",
]

ROLE_ORDER = ("REGISTRATION", "HEADQUARTERS", "OPERATION")


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def stable_geo_fact_candidate_id(company_candidate_id: str, semantic_role: str, location_candidate_id: str) -> str:
    return _stable_id("GFACT", company_candidate_id, semantic_role, location_candidate_id)


def stable_geo_semantic_finding_id(company_candidate_id: str, semantic_role: str, rule_id: str, details: dict) -> str:
    return _stable_id(
        "GSEM",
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


def _finding(company_id: str, role: str, severity: str, rule_id: str, message: str, details: dict) -> dict:
    return {
        "finding_id": stable_geo_semantic_finding_id(company_id, role, rule_id, details),
        "company_candidate_id": company_id,
        "semantic_role": role,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def _j(values) -> str:
    return json.dumps(sorted({v for v in values if v}), ensure_ascii=False)


def _candidate_supported(location: dict, role: str, links: list[dict], support_rule: str, policy_id: str) -> dict:
    evidence_ids = [_s(l.get("geo_evidence_id")) for l in links]
    providers = [_s(l.get("provider")) for l in links]
    source_records = [_s(l.get("source_record_id")) for l in links]
    relationships = [_s(l.get("relationship_type")) for l in links]
    status = "SUPPORTED"
    norm_status = _s(location.get("normalization_status"))
    if norm_status not in {"NORMALIZED", ""}:
        status = "SUPPORTED_REVIEW"
    if _s(location.get("coordinate_status")) in {"PARTIAL", "INVALID_FORMAT", "OUT_OF_RANGE", "CONFLICT"}:
        status = "SUPPORTED_REVIEW"
    return {
        "geo_fact_candidate_id": stable_geo_fact_candidate_id(
            _s(location.get("company_candidate_id")), role, _s(location.get("location_candidate_id"))
        ),
        "company_candidate_id": _s(location.get("company_candidate_id")),
        "semantic_role": role,
        "location_candidate_id": _s(location.get("location_candidate_id")),
        "location_candidate_type": _s(location.get("candidate_type")),
        "precision": _s(location.get("precision")),
        "normalized_region": _s(location.get("normalized_region")),
        "normalized_address": _s(location.get("normalized_address")),
        "latitude": _s(location.get("latitude")),
        "longitude": _s(location.get("longitude")),
        "candidate_status": status,
        "support_rule": support_rule,
        "support_count": str(len({eid for eid in evidence_ids if eid})),
        "support_evidence_ids_json": _j(evidence_ids),
        "support_providers_json": _j(providers),
        "support_source_record_ids_json": _j(source_records),
        "support_relationship_types_json": _j(relationships),
        "policy_id": policy_id,
    }


def resolve_geo_semantics(
    companies: list[dict],
    locations: list[dict],
    links: list[dict],
    policy: dict,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Create shadow candidate Company+Location+Role facts only from direct role evidence.

    Allowed direct supports:
    * SOURCE_REGION_CLAIM link with a matching explicit role claim;
    * DADATA_LEGAL_ADDRESS link for REGISTRATION only, because Dadata company address
      is explicit legal-address evidence.

    Forbidden:
    * registration -> HQ fallback;
    * registration -> operation fallback;
    * INN -> geography;
    * Dadata legal address -> HQ/operation;
    * coordinates alone -> any role.
    """
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase08 requires shadow non-gating policy")

    policy_id = _s(policy.get("policy_id"))
    location_by_id = {_s(r.get("location_candidate_id")): r for r in locations}
    links_by_location: dict[str, list[dict]] = defaultdict(list)
    links_by_company: dict[str, list[dict]] = defaultdict(list)
    for link in links:
        links_by_location[_s(link.get("location_candidate_id"))].append(link)
        links_by_company[_s(link.get("company_candidate_id"))].append(link)

    company_ids = sorted({_s(r.get("company_candidate_id")) for r in companies if _s(r.get("company_candidate_id"))})
    facts: list[dict] = []
    resolutions: list[dict] = []
    findings: list[dict] = []

    # First create one fact candidate per Company+Role+Location with direct evidence only.
    fact_support: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    fact_rule: dict[tuple[str, str, str], str] = {}
    unresolved_by_company_role: dict[tuple[str, str], list[dict]] = defaultdict(list)

    for company_id in company_ids:
        for link in links_by_company.get(company_id, []):
            location_id = _s(link.get("location_candidate_id"))
            location = location_by_id.get(location_id)
            if not location:
                continue
            evidence_type = _s(link.get("evidence_type"))
            role_claim = _s(link.get("evidence_role_claim"))
            relationship = _s(link.get("relationship_type"))
            norm_status = _s(location.get("normalization_status"))

            # Explicit source role claim.
            if evidence_type == "SOURCE_REGION_CLAIM" and role_claim in ROLE_ORDER:
                if norm_status != "NORMALIZED":
                    unresolved_by_company_role[(company_id, role_claim)].append(link)
                    continue
                key = (company_id, role_claim, location_id)
                fact_support[key].append(link)
                fact_rule[key] = "SOURCE_ROLE_CLAIM"
                continue

            # Dadata legal address is explicit registration-address evidence.
            if evidence_type == "DADATA_LEGAL_ADDRESS" and relationship == "NORMALIZED_DADATA_LEGAL_ADDRESS":
                role = "REGISTRATION"
                key = (company_id, role, location_id)
                fact_support[key].append(link)
                fact_rule[key] = "DADATA_LEGAL_ADDRESS_DIRECT"
                continue

            # Coordinates can support an already-established legal-address fact context,
            # but never create a role fact by themselves.
            if evidence_type == "DADATA_LEGAL_ADDRESS_COORDINATES":
                continue

    facts_by_company_role: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for key in sorted(fact_support):
        company_id, role, location_id = key
        location = location_by_id[location_id]
        candidate = _candidate_supported(location, role, fact_support[key], fact_rule[key], policy_id)
        facts.append(candidate)
        facts_by_company_role[(company_id, role)].append(candidate)

    # Add coordinate evidence as contextual support to registration address facts when linked
    # to the same legal-address candidate, without changing the rule that created the role fact.
    fact_by_key = {(f["company_candidate_id"], f["semantic_role"], f["location_candidate_id"]): f for f in facts}
    for (company_id, role, location_id), fact in fact_by_key.items():
        if role != "REGISTRATION" or fact.get("location_candidate_type") != "LEGAL_ADDRESS":
            continue
        context_links = [l for l in links_by_location.get(location_id, []) if _s(l.get("evidence_type")) == "DADATA_LEGAL_ADDRESS_COORDINATES"]
        if not context_links:
            continue
        evidence_ids = json.loads(fact["support_evidence_ids_json"])
        providers = json.loads(fact["support_providers_json"])
        relationships = json.loads(fact["support_relationship_types_json"])
        for link in context_links:
            evidence_ids.append(_s(link.get("geo_evidence_id")))
            providers.append(_s(link.get("provider")))
            relationships.append(_s(link.get("relationship_type")))
        fact["support_evidence_ids_json"] = _j(evidence_ids)
        fact["support_providers_json"] = _j(providers)
        fact["support_relationship_types_json"] = _j(relationships)
        fact["support_count"] = str(len({v for v in evidence_ids if v}))

    for company_id in company_ids:
        role_resolution: dict[str, dict] = {}
        for role in ROLE_ORDER:
            role_facts = facts_by_company_role.get((company_id, role), [])
            unresolved_links = unresolved_by_company_role.get((company_id, role), [])
            region_facts = [f for f in role_facts if f.get("location_candidate_type") == "REGION"]
            address_facts = [f for f in role_facts if f.get("location_candidate_type") == "LEGAL_ADDRESS"]
            support_ids = set()
            for f in role_facts:
                support_ids.update(json.loads(f["support_evidence_ids_json"]))
            fact_ids = [f["geo_fact_candidate_id"] for f in role_facts]
            location_ids = [f["location_candidate_id"] for f in role_facts]
            status = "UNKNOWN"
            reason = "NO_DIRECT_ROLE_EVIDENCE"
            logical_count = 0

            if unresolved_links and not role_facts:
                status = "REVIEW"
                reason = "DIRECT_ROLE_EVIDENCE_UNRESOLVED"
            elif role == "OPERATION":
                if unresolved_links:
                    status = "REVIEW"
                    reason = "OPERATION_EVIDENCE_PARTIALLY_UNRESOLVED"
                    logical_count = len({f["location_candidate_id"] for f in role_facts})
                elif role_facts:
                    status = "RESOLVED"
                    logical_count = len({f["location_candidate_id"] for f in role_facts})
                    reason = "DIRECT_OPERATION_EVIDENCE_SINGLE" if logical_count == 1 else "DIRECT_OPERATION_EVIDENCE_MULTIPLE"
            elif role == "HEADQUARTERS":
                distinct = {f["location_candidate_id"] for f in role_facts}
                if unresolved_links:
                    status = "REVIEW"
                    reason = "HEADQUARTERS_EVIDENCE_PARTIALLY_UNRESOLVED"
                    logical_count = len(distinct)
                elif len(distinct) == 1:
                    status = "RESOLVED"
                    logical_count = 1
                    reason = "DIRECT_HEADQUARTERS_EVIDENCE_SINGLE"
                elif len(distinct) > 1:
                    status = "CONFLICT"
                    logical_count = len(distinct)
                    reason = "MULTIPLE_DISTINCT_HEADQUARTERS_CLAIMS"
                    findings.append(_finding(
                        company_id, role, "REVIEW", "GEO_HEADQUARTERS_CONFLICT",
                        "More than one distinct headquarters location is directly asserted; Phase08 selects none.",
                        {"location_candidate_ids": sorted(distinct)},
                    ))
            else:  # REGISTRATION
                region_ids = {f["location_candidate_id"] for f in region_facts}
                address_ids = {f["location_candidate_id"] for f in address_facts}
                region_names = {f["normalized_region"] for f in region_facts if f.get("normalized_region")}
                address_regions = {f["normalized_region"] for f in address_facts if f.get("normalized_region")}
                address_review = any(f.get("candidate_status") != "SUPPORTED" for f in address_facts)

                if len(region_ids) > 1 or len(address_ids) > 1:
                    status = "CONFLICT"
                    logical_count = max(len(region_ids), len(address_ids))
                    reason = "MULTIPLE_DISTINCT_REGISTRATION_LOCATIONS"
                elif region_names and address_regions and region_names != address_regions:
                    status = "CONFLICT"
                    logical_count = max(1, len(region_ids) + len(address_ids))
                    reason = "SOURCE_REGISTRATION_REGION_CONFLICTS_WITH_DADATA_LEGAL_ADDRESS_REGION"
                elif unresolved_links or address_review:
                    status = "REVIEW"
                    logical_count = 1 if role_facts else 0
                    reason = "REGISTRATION_EVIDENCE_REQUIRES_NORMALIZATION_REVIEW"
                elif role_facts:
                    status = "RESOLVED"
                    logical_count = 1
                    if region_facts and address_facts:
                        reason = "SOURCE_REGION_AND_DADATA_LEGAL_ADDRESS_CONSISTENT"
                    elif address_facts:
                        reason = "DADATA_LEGAL_ADDRESS_DIRECT"
                    else:
                        reason = "SOURCE_REGISTRATION_REGION_DIRECT"

                if status == "CONFLICT":
                    findings.append(_finding(
                        company_id, role, "REVIEW", "GEO_REGISTRATION_CONFLICT",
                        "Direct registration evidence is internally inconsistent; Phase08 selects none.",
                        {
                            "source_regions": sorted(region_names),
                            "address_regions": sorted(address_regions),
                            "region_location_ids": sorted(region_ids),
                            "address_location_ids": sorted(address_ids),
                            "reason": reason,
                        },
                    ))

            if unresolved_links:
                findings.append(_finding(
                    company_id, role, "REVIEW", "GEO_ROLE_EVIDENCE_UNRESOLVED",
                    "Direct role evidence exists but at least one linked location could not be normalized; raw evidence remains preserved upstream.",
                    {"unresolved_evidence_ids": sorted({_s(l.get('geo_evidence_id')) for l in unresolved_links})},
                ))

            resolution = {
                "company_candidate_id": company_id,
                "semantic_role": role,
                "resolution_status": status,
                "logical_location_count": str(logical_count),
                "fact_candidate_count": str(len(role_facts)),
                "region_candidate_count": str(len(region_facts)),
                "address_candidate_count": str(len(address_facts)),
                "supporting_evidence_count": str(len({v for v in support_ids if v})),
                "has_unresolved_evidence": "1" if unresolved_links else "0",
                "fact_candidate_ids_json": _j(fact_ids),
                "location_candidate_ids_json": _j(location_ids),
                "resolution_reason": reason,
                "policy_id": policy_id,
            }
            resolutions.append(resolution)
            role_resolution[role] = resolution

        # Same physical region/location across roles is not an inference when each role has its own direct evidence.
        reg_ids = set(json.loads(role_resolution["REGISTRATION"]["location_candidate_ids_json"]))
        hq_ids = set(json.loads(role_resolution["HEADQUARTERS"]["location_candidate_ids_json"]))
        op_ids = set(json.loads(role_resolution["OPERATION"]["location_candidate_ids_json"]))
        if (
            role_resolution["REGISTRATION"]["resolution_status"] == "RESOLVED"
            and role_resolution["HEADQUARTERS"]["resolution_status"] == "RESOLVED"
            and role_resolution["OPERATION"]["resolution_status"] == "RESOLVED"
            and reg_ids and hq_ids and op_ids and (reg_ids & hq_ids & op_ids)
        ):
            findings.append(_finding(
                company_id, "MULTI_ROLE", "INFO", "GEO_ROLES_SHARE_LOCATION_INDEPENDENTLY_SUPPORTED",
                "Registration, headquarters and operation share at least one location, but each role is supported by its own direct evidence rather than fallback inference.",
                {"shared_location_candidate_ids": sorted(reg_ids & hq_ids & op_ids)},
            ))

    facts = sorted(facts, key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"]), r["location_candidate_id"]))
    resolutions = sorted(resolutions, key=lambda r: (r["company_candidate_id"], ROLE_ORDER.index(r["semantic_role"])))
    findings = sorted(findings, key=lambda r: (r["severity"], r["rule_id"], r["finding_id"]))
    return facts, resolutions, findings


def summarize(facts: list[dict], resolutions: list[dict], findings: list[dict], policy: dict) -> dict:
    status_counts = Counter(r.get("resolution_status") for r in resolutions)
    by_role = {}
    for role in ROLE_ORDER:
        subset = [r for r in resolutions if r.get("semantic_role") == role]
        by_role[role] = dict(Counter(r.get("resolution_status") for r in subset))
        by_role[role]["rows"] = len(subset)
        by_role[role]["logical_locations"] = sum(int(r.get("logical_location_count") or 0) for r in subset)
    return {
        "policy_id": policy.get("policy_id"),
        "mode": policy.get("mode"),
        "gating": policy.get("gating"),
        "network_calls": 0,
        "routing_changes": 0,
        "final_role_writes": 0,
        "fact_candidates": len(facts),
        "role_resolution_rows": len(resolutions),
        "companies": len({r.get("company_candidate_id") for r in resolutions}),
        "resolution_status_counts": dict(status_counts),
        "by_role": by_role,
        "findings": dict(Counter(r.get("severity") for r in findings)),
        "finding_rules": dict(Counter(r.get("rule_id") for r in findings)),
        "forbidden_inference_counts": {
            "headquarters_from_registration": 0,
            "operation_from_registration": 0,
            "region_from_inn": 0,
            "legal_address_to_headquarters": 0,
            "legal_address_to_operation": 0,
            "coordinates_create_role": 0,
        },
    }
