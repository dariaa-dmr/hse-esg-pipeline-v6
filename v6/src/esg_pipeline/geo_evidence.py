from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

GEO_EVIDENCE_FIELDS = [
    "geo_evidence_id", "company_candidate_id", "source_record_id",
    "identifier_type", "identifier_value", "provider", "evidence_type",
    "semantic_role_claim", "source_field", "raw_region_text", "address_text",
    "latitude", "longitude", "provider_status", "dadata_response_id",
    "source_provenance", "source_artifact_sha256", "source_file", "source_row_no",
    "Sector", "Industry", "Subindustry",
]

COVERAGE_FIELDS = [
    "company_candidate_id", "source_record_id", "identifier_type", "identifier_value",
    "provider_status", "registration_source_evidence_count",
    "headquarters_source_evidence_count", "operation_source_evidence_count",
    "dadata_legal_address_evidence_count", "dadata_coordinate_evidence_count",
    "registration_coverage", "headquarters_coverage", "operation_coverage",
    "legal_address_coverage", "coordinate_coverage", "source_roles_all_same",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "source_record_id", "identifier_value",
    "severity", "rule_id", "message", "details_json",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def stable_geo_evidence_id(*parts: object) -> str:
    return _stable_id("GEOE", *parts)


def stable_geo_finding_id(*parts: object) -> str:
    return _stable_id("GEOF", *parts)


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _finding(row: dict, severity: str, rule_id: str, message: str, details: dict) -> dict:
    source_record_id = _s(row.get("source_record_id"))
    company_candidate_id = _s(row.get("company_candidate_id"))
    inn = _s(row.get("identifier_value") or row.get("inn_query") or row.get("INN"))
    return {
        "finding_id": stable_geo_finding_id(source_record_id, company_candidate_id, rule_id, json.dumps(details, ensure_ascii=False, sort_keys=True)),
        "company_candidate_id": company_candidate_id,
        "source_record_id": source_record_id,
        "identifier_value": inn,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def _source_evidence(row: dict, field: str, role: str) -> dict | None:
    value = _s(row.get(field))
    if not value:
        return None
    source_record_id = _s(row.get("source_record_id"))
    company_candidate_id = _s(row.get("company_candidate_id"))
    inn = _s(row.get("identifier_value") or row.get("inn_query") or row.get("INN"))
    return {
        "geo_evidence_id": stable_geo_evidence_id("SOURCE_REGION_CLAIM", source_record_id, field, value),
        "company_candidate_id": company_candidate_id,
        "source_record_id": source_record_id,
        "identifier_type": _s(row.get("identifier_type") or "INN"),
        "identifier_value": inn,
        "provider": "SOURCE_RECORD",
        "evidence_type": "SOURCE_REGION_CLAIM",
        "semantic_role_claim": role,
        "source_field": field,
        "raw_region_text": value,
        "address_text": "",
        "latitude": "",
        "longitude": "",
        "provider_status": "SOURCE_ASSERTED",
        "dadata_response_id": "",
        "source_provenance": _s(row.get("Source")),
        "source_artifact_sha256": _s(row.get("source_artifact_sha256")),
        "source_file": _s(row.get("source_file")),
        "source_row_no": _s(row.get("source_row_no")),
        "Sector": _s(row.get("Sector")),
        "Industry": _s(row.get("Industry")),
        "Subindustry": _s(row.get("Subindustry")),
    }


def _dadata_address_evidence(row: dict) -> dict | None:
    if _s(row.get("provider_status")) != "SUCCESS":
        return None
    address = _s(row.get("Address_dadata"))
    if not address:
        return None
    company_candidate_id = _s(row.get("company_candidate_id"))
    inn = _s(row.get("identifier_value") or row.get("inn_query") or row.get("INN"))
    response_id = _s(row.get("dadata_response_id"))
    return {
        "geo_evidence_id": stable_geo_evidence_id("DADATA_LEGAL_ADDRESS", company_candidate_id, inn, response_id, address),
        "company_candidate_id": company_candidate_id,
        "source_record_id": "",
        "identifier_type": _s(row.get("identifier_type") or "INN"),
        "identifier_value": inn,
        "provider": "DADATA",
        "evidence_type": "DADATA_LEGAL_ADDRESS",
        "semantic_role_claim": "",
        "source_field": "Address_dadata",
        "raw_region_text": "",
        "address_text": address,
        "latitude": "",
        "longitude": "",
        "provider_status": "SUCCESS",
        "dadata_response_id": response_id,
        "source_provenance": f"DADATA_RESPONSE:{response_id}" if response_id else "DADATA_RESPONSE",
        "source_artifact_sha256": "",
        "source_file": "",
        "source_row_no": "",
        "Sector": "",
        "Industry": "",
        "Subindustry": "",
    }


def _dadata_coordinate_evidence(row: dict) -> dict | None:
    if _s(row.get("provider_status")) != "SUCCESS":
        return None
    lat, lon = _s(row.get("lat_dadata")), _s(row.get("lon_dadata"))
    if not lat and not lon:
        return None
    company_candidate_id = _s(row.get("company_candidate_id"))
    inn = _s(row.get("identifier_value") or row.get("inn_query") or row.get("INN"))
    response_id = _s(row.get("dadata_response_id"))
    return {
        "geo_evidence_id": stable_geo_evidence_id("DADATA_LEGAL_ADDRESS_COORDINATES", company_candidate_id, inn, response_id, lat, lon),
        "company_candidate_id": company_candidate_id,
        "source_record_id": "",
        "identifier_type": _s(row.get("identifier_type") or "INN"),
        "identifier_value": inn,
        "provider": "DADATA",
        "evidence_type": "DADATA_LEGAL_ADDRESS_COORDINATES",
        "semantic_role_claim": "",
        "source_field": "lat_dadata+lon_dadata",
        "raw_region_text": "",
        "address_text": _s(row.get("Address_dadata")),
        "latitude": lat,
        "longitude": lon,
        "provider_status": "SUCCESS",
        "dadata_response_id": response_id,
        "source_provenance": f"DADATA_RESPONSE:{response_id}" if response_id else "DADATA_RESPONSE",
        "source_artifact_sha256": "",
        "source_file": "",
        "source_row_no": "",
        "Sector": "",
        "Industry": "",
        "Subindustry": "",
    }


def collect_geo_evidence(rows: list[dict], policy: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Collect raw geographic evidence only. No normalization and no role inference."""
    evidence: list[dict] = []
    coverage: list[dict] = []
    findings: list[dict] = []
    dadata_seen: set[tuple[str, str, str]] = set()

    for row in rows:
        role_values = {
            "REGISTRATION": _s(row.get("RegionRegistration")),
            "HEADQUARTERS": _s(row.get("RegionHeadOffice")),
            "OPERATION": _s(row.get("RegionOperation")),
        }
        per_role_count = {k: 0 for k in role_values}
        for field, role in (
            ("RegionRegistration", "REGISTRATION"),
            ("RegionHeadOffice", "HEADQUARTERS"),
            ("RegionOperation", "OPERATION"),
        ):
            item = _source_evidence(row, field, role)
            if item:
                evidence.append(item)
                per_role_count[role] += 1

        nonempty = [v for v in role_values.values() if v]
        all_same = bool(len(nonempty) == 3 and len(set(nonempty)) == 1)
        if all_same:
            findings.append(_finding(
                row, "INFO", "GEO_SOURCE_ALL_ROLES_SAME",
                "Source asserts the same raw region text for registration, headquarters and operation; preserved as three independent claims without inference.",
                {"value": nonempty[0]},
            ))

        provider_status = _s(row.get("provider_status"))
        address_count = 0
        coord_count = 0
        company_candidate_id = _s(row.get("company_candidate_id"))
        inn = _s(row.get("identifier_value") or row.get("inn_query") or row.get("INN"))
        response_id = _s(row.get("dadata_response_id"))
        dadata_key = (company_candidate_id or inn, response_id, provider_status)
        if dadata_key not in dadata_seen:
            dadata_seen.add(dadata_key)
            addr = _dadata_address_evidence(row)
            if addr:
                evidence.append(addr)
                address_count = 1
            coords = _dadata_coordinate_evidence(row)
            if coords:
                evidence.append(coords)
                coord_count = 1
                lat, lon = _s(row.get("lat_dadata")), _s(row.get("lon_dadata"))
                if bool(lat) != bool(lon):
                    findings.append(_finding(
                        row, "REVIEW", "GEO_DADATA_PARTIAL_COORDINATES",
                        "Dadata SUCCESS supplied only one coordinate component; evidence is preserved but must not be promoted to a location.",
                        {"latitude": lat, "longitude": lon},
                    ))
                if not _s(row.get("Address_dadata")):
                    findings.append(_finding(
                        row, "REVIEW", "GEO_DADATA_COORDINATES_WITHOUT_ADDRESS",
                        "Dadata coordinates are present without the legal address they are supposed to geocode.",
                        {"latitude": lat, "longitude": lon},
                    ))

        # Per-source-record coverage deliberately does not copy Dadata evidence to source roles.
        if provider_status == "SUCCESS":
            legal_address_coverage = "AVAILABLE" if _s(row.get("Address_dadata")) else "UNKNOWN_NO_VALUE"
            coordinate_coverage = "AVAILABLE" if (_s(row.get("lat_dadata")) and _s(row.get("lon_dadata"))) else ("PARTIAL" if (_s(row.get("lat_dadata")) or _s(row.get("lon_dadata"))) else "UNKNOWN_NO_VALUE")
        elif provider_status == "NOT_CHECKED":
            legal_address_coverage = coordinate_coverage = "UNKNOWN_NOT_CHECKED"
        elif provider_status == "NOT_FOUND":
            legal_address_coverage = coordinate_coverage = "UNKNOWN_NOT_FOUND"
        elif provider_status in {"TRANSIENT_ERROR", "PERMANENT_ERROR"}:
            legal_address_coverage = coordinate_coverage = "UNKNOWN_PROVIDER_ERROR"
        else:
            legal_address_coverage = coordinate_coverage = "UNKNOWN"

        coverage.append({
            "company_candidate_id": company_candidate_id,
            "source_record_id": _s(row.get("source_record_id")),
            "identifier_type": _s(row.get("identifier_type") or "INN"),
            "identifier_value": inn,
            "provider_status": provider_status,
            "registration_source_evidence_count": per_role_count["REGISTRATION"],
            "headquarters_source_evidence_count": per_role_count["HEADQUARTERS"],
            "operation_source_evidence_count": per_role_count["OPERATION"],
            "dadata_legal_address_evidence_count": 1 if provider_status == "SUCCESS" and _s(row.get("Address_dadata")) else 0,
            "dadata_coordinate_evidence_count": 1 if provider_status == "SUCCESS" and (_s(row.get("lat_dadata")) or _s(row.get("lon_dadata"))) else 0,
            "registration_coverage": "ASSERTED" if role_values["REGISTRATION"] else "UNKNOWN",
            "headquarters_coverage": "ASSERTED" if role_values["HEADQUARTERS"] else "UNKNOWN",
            "operation_coverage": "ASSERTED" if role_values["OPERATION"] else "UNKNOWN",
            "legal_address_coverage": legal_address_coverage,
            "coordinate_coverage": coordinate_coverage,
            "source_roles_all_same": "1" if all_same else "0",
        })

    # Deduplicate only provider evidence, never source-record claims.
    if policy.get("deduplicate_dadata_evidence_by_company", True):
        out: list[dict] = []
        seen: set[str] = set()
        for item in evidence:
            if item["provider"] == "DADATA":
                if item["geo_evidence_id"] in seen:
                    continue
                seen.add(item["geo_evidence_id"])
            out.append(item)
        evidence = out

    return evidence, coverage, findings


def summarize(evidence: list[dict], coverage: list[dict], findings: list[dict], policy: dict) -> dict:
    evidence_types = Counter(row.get("evidence_type", "") for row in evidence)
    role_claims = Counter(row.get("semantic_role_claim", "") for row in evidence if row.get("semantic_role_claim"))
    finding_severity = Counter(row.get("severity", "") for row in findings)
    coverage_counts = {
        "registration_asserted": sum(1 for r in coverage if r.get("registration_coverage") == "ASSERTED"),
        "headquarters_asserted": sum(1 for r in coverage if r.get("headquarters_coverage") == "ASSERTED"),
        "operation_asserted": sum(1 for r in coverage if r.get("operation_coverage") == "ASSERTED"),
        "headquarters_unknown": sum(1 for r in coverage if r.get("headquarters_coverage") == "UNKNOWN"),
        "operation_unknown": sum(1 for r in coverage if r.get("operation_coverage") == "UNKNOWN"),
        "dadata_legal_address_available_source_rows": sum(1 for r in coverage if r.get("legal_address_coverage") == "AVAILABLE"),
        "dadata_coordinates_available_source_rows": sum(1 for r in coverage if r.get("coordinate_coverage") == "AVAILABLE"),
        "source_roles_all_same": sum(1 for r in coverage if r.get("source_roles_all_same") == "1"),
    }
    coverage_counts["unique_companies_with_dadata_legal_address"] = len({
        e.get("company_candidate_id") or e.get("identifier_value") for e in evidence
        if e.get("evidence_type") == "DADATA_LEGAL_ADDRESS"
    })
    coverage_counts["unique_companies_with_dadata_coordinates"] = len({
        e.get("company_candidate_id") or e.get("identifier_value") for e in evidence
        if e.get("evidence_type") == "DADATA_LEGAL_ADDRESS_COORDINATES" and e.get("latitude") and e.get("longitude")
    })
    return {
        "mode": "GEO_EVIDENCE_SHADOW",
        "policy_id": policy.get("policy_id"),
        "network_calls": 0,
        "routing_changes": 0,
        "input_source_rows": len(coverage),
        "geo_evidence_rows": len(evidence),
        "evidence_types": dict(evidence_types),
        "role_claims": dict(role_claims),
        "coverage": coverage_counts,
        "findings": dict(finding_severity),
        "forbidden_inference_counts": {
            "hq_from_registration": 0,
            "operation_from_registration": 0,
            "operation_from_inn": 0,
            "legal_address_promoted_to_hq": 0,
            "legal_address_promoted_to_operation": 0,
        },
    }
