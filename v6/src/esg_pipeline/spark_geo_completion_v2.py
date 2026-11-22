from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict

from .dadata_evidence import normalize_inn
from .spark_geo_completion import (
    COMPLETION_GATE_FIELDS,
    FINDING_FIELDS,
    QUEUE_FIELDS,
    SPARK_EVIDENCE_FIELDS,
    VERIFIED_SNAPSHOT_FIELDS,
    complete_verified_geo,
    summarize as summarize_v1,
)
from .spark_structure import (
    EVIDENCE_TYPE as STRUCTURAL_EVIDENCE_TYPE,
    ProjectionEligibility,
    StructureBundleResult,
    StructureObservation,
    observation_fingerprint,
)


POLICY_VERSION = "SPARK_GEO_EVIDENCE_COMPLETION_V2"
LEGAL_EVIDENCE_TYPE = "SPARK_LEGAL_ADDRESS"

SPARK_EVIDENCE_FIELDS_V2 = SPARK_EVIDENCE_FIELDS + [
    "structural_relation_group",
    "structural_relation_class",
    "node_spark_id",
    "node_inn",
    "node_ogrn",
    "node_kpp",
    "node_tosp",
    "raw_artifact_sha256",
    "projection_eligibility",
]

COMPLETION_GATE_FIELDS_V2 = COMPLETION_GATE_FIELDS + [
    "spark_structure_evidence_count",
    "accepted_spark_structure_evidence_count",
    "spark_structure_evidence_ids_json",
    "support_evidence_contracts_json",
]

VERIFIED_SNAPSHOT_FIELDS_V2 = VERIFIED_SNAPSHOT_FIELDS + [
    "spark_structure_evidence_ids_json",
    "support_evidence_contracts_json",
]

QUEUE_FIELDS_V2 = QUEUE_FIELDS + [
    "spark_structure_evidence_ids_json",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(part) for part in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _loads_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    text = _s(value)
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [str(v) for v in parsed] if isinstance(parsed, list) else []


def _j(values) -> str:
    return json.dumps(
        sorted({str(v) for v in values if str(v).strip()}),
        ensure_ascii=False,
    )


def _contracts_json(contracts: list[dict[str, str]]) -> str:
    unique = {
        (item["provider"], item["evidence_type"])
        for item in contracts
        if item.get("provider") and item.get("evidence_type")
    }
    return json.dumps(
        [
            {"provider": provider, "evidence_type": evidence_type}
            for provider, evidence_type in sorted(unique)
        ],
        ensure_ascii=False,
        sort_keys=True,
    )


def _default_contract(provider: str, role: str) -> dict[str, str] | None:
    provider = provider.upper()
    if provider == "DADATA":
        return {"provider": provider, "evidence_type": "DADATA_LEGAL_ADDRESS"}
    if provider == "SPARK":
        return {"provider": provider, "evidence_type": LEGAL_EVIDENCE_TYPE}
    if provider == "SOURCE_RECORD":
        return {"provider": provider, "evidence_type": "SOURCE_CLAIM"}
    if provider == "OFFICIAL_WEBSITE":
        return {
            "provider": provider,
            "evidence_type": "OFFICIAL_WEBSITE_EXPLICIT_ROLE_ADDRESS",
        }
    if provider == "EGRUL_FNS":
        return {
            "provider": provider,
            "evidence_type": (
                "EGRUL_EXPLICIT_HQ" if role == "HEADQUARTERS"
                else "EGRUL_LEGAL_REGISTRATION"
            ),
        }
    return None


def _enrich_snapshot_contracts(row: dict) -> dict:
    enriched = dict(row)
    role = _s(row.get("semantic_role"))
    contracts = []
    for provider in _loads_list(row.get("support_providers_json")):
        contract = _default_contract(provider, role)
        if contract:
            contracts.append(contract)
    enriched["support_evidence_contracts_json"] = _contracts_json(contracts)
    enriched.setdefault("spark_structure_evidence_ids_json", "[]")
    return enriched


def legal_evidence_to_v2(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        item = dict(row)
        item.update({
            "structural_relation_group": "",
            "structural_relation_class": "",
            "node_spark_id": "",
            "node_inn": "",
            "node_ogrn": "",
            "node_kpp": "",
            "node_tosp": "",
            "raw_artifact_sha256": "",
            "projection_eligibility": "",
        })
        out.append(item)
    return out


def normalize_structural_operation_evidence(
    bundle: StructureBundleResult,
    company_candidates: list[dict],
    policy: dict,
) -> tuple[list[dict], list[dict]]:
    """Project eligible branch/subdivision observations into typed OPERATION evidence.

    Subsidiary/coowner observations are never converted to parent-company GEO
    evidence. ExtendedReport legal addresses remain context-only here; V1 owns
    SPARK_LEGAL_ADDRESS -> REGISTRATION.
    """
    if policy.get("spark_structural_operation_supports_operation") is not True:
        raise ValueError("V2 requires structural SPARK evidence -> OPERATION")
    if policy.get("spark_structural_operation_supports_registration") is not False:
        raise ValueError("Structural SPARK evidence must not support REGISTRATION")
    if policy.get("spark_structural_operation_supports_headquarters") is not False:
        raise ValueError("Structural SPARK evidence must not support HEADQUARTERS")
    if policy.get("exact_inn_match_required") is not True:
        raise ValueError("V2 requires exact INN matching")

    company_by_inn: dict[str, str] = {}
    duplicate_inns: set[str] = set()
    for row in company_candidates:
        if _s(row.get("identifier_type")).upper() != "INN":
            continue
        inn = normalize_inn(row.get("identifier_value"))
        cid = _s(row.get("company_candidate_id"))
        if not inn or not cid:
            continue
        if inn in company_by_inn and company_by_inn[inn] != cid:
            duplicate_inns.add(inn)
        company_by_inn[inn] = cid

    evidence: list[dict] = []
    findings: list[dict] = []
    seen_fingerprints: set[str] = set()
    for obs in bundle.observations:
        if not obs.raw_relation_group.startswith("Branches"):
            continue
        fingerprint = observation_fingerprint(obs)
        company_id = company_by_inn.get(obs.parent_inn or "", "")
        status = "REVIEW"
        reason = obs.review_reason or "STRUCTURAL_REVIEW_REQUIRED"

        if not obs.parent_inn or obs.parent_inn in duplicate_inns or not company_id:
            status = "UNMATCHED"
            reason = (
                "DUPLICATE_COMPANY_INN"
                if obs.parent_inn in duplicate_inns
                else "SPARK_INN_NOT_IN_COMPANY_CANDIDATES"
            )
        elif (
            obs.projection_eligibility
            == ProjectionEligibility.AUTO_ELIGIBLE_CANDIDATE.value
        ):
            if fingerprint in seen_fingerprints:
                status = "DUPLICATE_REDUNDANT"
                reason = "DUPLICATE_STRUCTURAL_OBSERVATION"
            else:
                status = "ACCEPTED"
                reason = "STRUCTURAL_OPERATION_EXACT_IDENTITY_ACCEPTED"
                seen_fingerprints.add(fingerprint)

        evidence_id = _stable_id("SGE2", STRUCTURAL_EVIDENCE_TYPE, fingerprint)
        evidence.append({
            "spark_geo_evidence_id": evidence_id,
            "company_candidate_id": company_id,
            "identifier_value": obs.parent_inn or "",
            "provider": "SPARK",
            "evidence_type": STRUCTURAL_EVIDENCE_TYPE,
            "semantic_role_claim": "OPERATION",
            "input_row_number": "",
            "spark_id": obs.parent_spark_id or "",
            "spark_source_file": obs.raw_artifact_ref,
            "spark_report_actual_date": obs.source_actual_date or "",
            "spark_extraction_status": "parsed",
            "spark_extraction_confidence": "structural",
            "spark_region_raw": "",
            "spark_region_code_raw": "",
            "spark_city_raw": "",
            "spark_address_raw": obs.address_raw or "",
            "spark_latitude_raw": "",
            "spark_longitude_raw": "",
            "region_code": "",
            "normalized_region": "",
            "federal_district": "",
            "normalized_address": obs.address_raw or "",
            "latitude": "",
            "longitude": "",
            "coordinate_status": "MISSING",
            "evidence_status": status,
            "evidence_reason": reason,
            "evidence_fingerprint": fingerprint,
            "structural_relation_group": obs.raw_relation_group,
            "structural_relation_class": obs.normalized_relation_class,
            "node_spark_id": obs.node_spark_id or "",
            "node_inn": obs.node_inn or "",
            "node_ogrn": obs.node_ogrn or "",
            "node_kpp": obs.kpp or "",
            "node_tosp": obs.tosp or "",
            "raw_artifact_sha256": obs.raw_artifact_sha256,
            "projection_eligibility": obs.projection_eligibility,
        })
        if status in {"REVIEW", "UNMATCHED"}:
            findings.append({
                "finding_id": _stable_id(
                    "SGCF2", company_id, "OPERATION", reason, fingerprint,
                ),
                "company_candidate_id": company_id,
                "semantic_role": "OPERATION",
                "severity": "REVIEW",
                "rule_id": reason,
                "message": (
                    "SPARK structural record was retained but is not eligible "
                    "for automatic parent-company OPERATION evidence."
                ),
                "details_json": json.dumps({
                    "parent_inn": obs.parent_inn,
                    "node_spark_id": obs.node_spark_id,
                    "relation_group": obs.raw_relation_group,
                    "relation_class": obs.normalized_relation_class,
                    "address": obs.address_raw,
                    "artifact_ref": obs.raw_artifact_ref,
                }, ensure_ascii=False, sort_keys=True),
            })
    return evidence, findings


def complete_verified_geo_v2(
    phase09_gates: list[dict],
    phase09_snapshot: list[dict],
    legal_spark_evidence: list[dict],
    structural_evidence: list[dict],
    policy: dict,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Run V1 completion first, then add typed structural OPERATION evidence.

    One Phase10 completion gate remains per (company, role), while OPERATION can
    yield N verified snapshot rows.
    """
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase10 V2 requires shadow/non-routing mode")
    forbidden = (
        "network_enabled", "budibase_writes", "routing_changes",
        "write_final_facts", "approved_geo_output_enabled",
        "description_consumption_enabled",
    )
    if any(policy.get(key) is not False for key in forbidden):
        raise ValueError("Phase10 V2 policy enables forbidden behavior")
    if policy.get("spark_legal_address_supports_registration") is not True:
        raise ValueError("V2 preserves legal-address -> REGISTRATION")
    if policy.get("spark_legal_address_supports_operation") is not False:
        raise ValueError("Legal-address evidence must not support OPERATION")
    if policy.get("spark_legal_address_supports_headquarters") is not False:
        raise ValueError("Legal-address evidence must not support HEADQUARTERS")

    # Feed V1 only its own policy surface. V2 policy intentionally contains the
    # same V1 safety flags plus structural-specific additions.
    gates, snapshots, queue, findings = complete_verified_geo(
        phase09_gates,
        phase09_snapshot,
        legal_spark_evidence,
        policy,
    )
    gates_by_key = {
        (_s(row.get("company_candidate_id")), _s(row.get("semantic_role"))): row
        for row in gates
    }
    enriched_snapshots = [_enrich_snapshot_contracts(row) for row in snapshots]
    queue_v2 = [dict(row, spark_structure_evidence_ids_json="[]") for row in queue]

    structural_by_company: dict[str, list[dict]] = defaultdict(list)
    structural_review_by_company: dict[str, list[dict]] = defaultdict(list)
    for row in structural_evidence:
        company_id = _s(row.get("company_candidate_id"))
        if not company_id:
            continue
        if _s(row.get("evidence_status")) == "ACCEPTED":
            structural_by_company[company_id].append(row)
        elif _s(row.get("evidence_status")) == "REVIEW":
            structural_review_by_company[company_id].append(row)

    base_operation_snapshots: dict[str, list[dict]] = defaultdict(list)
    for row in enriched_snapshots:
        if _s(row.get("semantic_role")) == "OPERATION":
            base_operation_snapshots[_s(row.get("company_candidate_id"))].append(row)

    new_structural_snapshots: list[dict] = []
    manual_statuses = {
        "MANUAL_ADJUDICATION_REQUIRED",
        "VERIFIED_PROVIDER_CONFLICT",
    }
    for p9 in phase09_gates:
        if _s(p9.get("semantic_role")) != "OPERATION":
            continue
        company_id = _s(p9.get("company_candidate_id"))
        gate = gates_by_key[(company_id, "OPERATION")]
        accepted = structural_by_company.get(company_id, [])
        review_rows = structural_review_by_company.get(company_id, [])
        structural_ids = [_s(row.get("spark_geo_evidence_id")) for row in accepted]
        all_structural_count = sum(
            1 for row in structural_evidence
            if _s(row.get("company_candidate_id")) == company_id
        )
        gate["spark_structure_evidence_count"] = str(all_structural_count)
        gate["accepted_spark_structure_evidence_count"] = str(len(accepted))
        gate["spark_structure_evidence_ids_json"] = _j(structural_ids)

        if accepted and _s(gate.get("completion_status")) not in manual_statuses:
            contracts = [{
                "provider": "SPARK",
                "evidence_type": STRUCTURAL_EVIDENCE_TYPE,
            }]
            providers = set(_loads_list(gate.get("support_providers_json")))
            providers.add("SPARK")
            gate["support_providers_json"] = _j(providers)
            gate["support_evidence_contracts_json"] = _contracts_json(contracts)
            gate["verified_candidate_included"] = "1"
            gate["manual_action"] = ""
            gate["completion_status"] = (
                "VERIFIED_MULTI_SOURCE_OPERATION"
                if base_operation_snapshots.get(company_id)
                else "VERIFIED_SPARK_STRUCTURAL_OPERATION"
            )
            gate["verification_scope"] = "MULTIPLE_LOCATIONS"
            gate["address_consistency_status"] = "INDEPENDENT_LOCATIONS"
            gate["completion_reason"] = (
                "Eligible SPARK branch/subdivision records provide typed "
                "OPERATION evidence; each location remains an independent "
                "verified candidate."
            )
            for row in accepted:
                evidence_id = _s(row.get("spark_geo_evidence_id"))
                address = _s(row.get("normalized_address"))
                vcid = _stable_id(
                    "GVCS2", company_id, "OPERATION", evidence_id,
                )
                new_structural_snapshots.append({
                    "geo_verified_candidate_id": vcid,
                    "geo_completion_decision_id": _s(
                        gate.get("geo_completion_decision_id")
                    ),
                    "company_candidate_id": company_id,
                    "semantic_role": "OPERATION",
                    "candidate_status": "VERIFIED_SPARK_STRUCTURAL_OPERATION",
                    "verification_scope": "LEGAL_ADDRESS",
                    "region_code": _s(row.get("region_code")),
                    "normalized_region": _s(row.get("normalized_region")),
                    "federal_district": _s(row.get("federal_district")),
                    "normalized_address": address,
                    "latitude": "",
                    "longitude": "",
                    "address_consistency_status": "SINGLE_VERIFIED_PROVIDER",
                    "support_providers_json": '["SPARK"]',
                    "phase09_snapshot_candidate_ids_json": "[]",
                    "spark_geo_evidence_ids_json": _j([evidence_id]),
                    "phase08_fact_candidate_ids_json": "[]",
                    "approval_status": "CANDIDATE_ONLY",
                    "phase10_policy_id": _s(policy.get("policy_id")),
                    "spark_structure_evidence_ids_json": _j([evidence_id]),
                    "support_evidence_contracts_json": _contracts_json(contracts),
                })
        if review_rows and not accepted and _s(gate.get("completion_status")) == "PRESERVE_UNKNOWN":
            gate["completion_status"] = "MANUAL_REVIEW_REQUIRED"
            gate["manual_action"] = "MANUAL_REVIEW"
            gate["completion_reason"] = (
                "SPARK structural records exist for OPERATION but none are "
                "safe for automatic evidence projection."
            )
        # Observation review is independent of the company-role approval gate.
        if review_rows:
            ids = [_s(row.get("spark_geo_evidence_id")) for row in review_rows]
            queue_v2.append({
                "geo_completion_queue_id": _stable_id(
                    "GVCQ2", company_id, "OPERATION", "STRUCTURAL_OBSERVATION_REVIEW",
                ),
                "geo_completion_decision_id": _s(
                    gate.get("geo_completion_decision_id")
                ),
                "company_candidate_id": company_id,
                "semantic_role": "OPERATION",
                "required_action": "MANUAL_REVIEW",
                "queue_status": "OPEN",
                "phase09_gate_status": _s(gate.get("phase09_gate_status")),
                "phase09_snapshot_candidate_ids_json": _s(
                    gate.get("phase09_snapshot_candidate_ids_json")
                ) or "[]",
                "spark_geo_evidence_ids_json": "[]",
                "candidate_preview_json": "[]",
                "reason": "Structural observations require manual review; accepted locations remain independent.",
                "policy_id": _s(policy.get("policy_id")),
                "spark_structure_evidence_ids_json": _j(ids),
            })

    for gate in gates:
        gate.setdefault("spark_structure_evidence_count", "0")
        gate.setdefault("accepted_spark_structure_evidence_count", "0")
        gate.setdefault("spark_structure_evidence_ids_json", "[]")
        if not _s(gate.get("support_evidence_contracts_json")):
            role = _s(gate.get("semantic_role"))
            contracts = []
            for provider in _loads_list(gate.get("support_providers_json")):
                contract = _default_contract(provider, role)
                if contract:
                    contracts.append(contract)
            gate["support_evidence_contracts_json"] = _contracts_json(contracts)

    enriched_snapshots.extend(new_structural_snapshots)
    enriched_snapshots.sort(key=lambda row: (
        _s(row.get("company_candidate_id")),
        _s(row.get("semantic_role")),
        _s(row.get("geo_verified_candidate_id")),
    ))
    return gates, enriched_snapshots, queue_v2, findings


def summarize_v2(
    legal_spark_evidence: list[dict],
    structural_evidence: list[dict],
    gates: list[dict],
    snapshots: list[dict],
    queue: list[dict],
    findings: list[dict],
    policy: dict,
    structure_metrics: dict[str, object],
) -> dict:
    summary = summarize_v1(
        legal_spark_evidence,
        gates,
        snapshots,
        queue,
        findings,
        policy,
    )
    accepted_structural = [
        row for row in structural_evidence
        if _s(row.get("evidence_status")) == "ACCEPTED"
    ]
    review_structural = [
        row for row in structural_evidence
        if _s(row.get("evidence_status")) == "REVIEW"
    ]
    summary.update({
        "phase10_contract_version": POLICY_VERSION,
        "structural_observation_rows": structure_metrics.get(
            "structure_observations", 0,
        ),
        "normalized_structure_nodes": structure_metrics.get(
            "normalized_structure_nodes", 0,
        ),
        "structural_operation_evidence_rows": len(structural_evidence),
        "accepted_structural_operation_evidence_rows": len(accepted_structural),
        "structural_manual_review_rows": len(review_structural),
        "structural_operation_verified_snapshot_rows": sum(
            _s(row.get("semantic_role")) == "OPERATION"
            and STRUCTURAL_EVIDENCE_TYPE
            in _s(row.get("support_evidence_contracts_json"))
            for row in snapshots
        ),
        "subsidiary_observations": structure_metrics.get(
            "subsidiary_observations", 0,
        ),
        "prevented_subsidiary_leakage": structure_metrics.get(
            "prevented_subsidiary_leakage", 0,
        ),
        "coowner_observations": structure_metrics.get("coowner_observations", 0),
        "count_mismatches": structure_metrics.get("count_mismatches", 0),
        "structural_provenance_complete": structure_metrics.get(
            "provenance_complete", False,
        ),
        "xsd_validation_status": structure_metrics.get(
            "xsd_validation_status", "XSD_NOT_SUPPLIED",
        ),
        "legal_address_projection_from_structure_input": 0,
    })
    return summary
