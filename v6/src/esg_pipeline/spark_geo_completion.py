from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from .dadata_evidence import normalize_inn
from .geo_normalization import RegionReference, _key

ROLE_ORDER = ("REGISTRATION", "HEADQUARTERS", "OPERATION")

SPARK_EVIDENCE_FIELDS = [
    "spark_geo_evidence_id", "company_candidate_id", "identifier_value", "provider",
    "evidence_type", "semantic_role_claim", "input_row_number", "spark_id",
    "spark_source_file", "spark_report_actual_date", "spark_extraction_status",
    "spark_extraction_confidence", "spark_region_raw", "spark_region_code_raw",
    "spark_city_raw", "spark_address_raw", "spark_latitude_raw", "spark_longitude_raw",
    "region_code", "normalized_region", "federal_district", "normalized_address",
    "latitude", "longitude", "coordinate_status", "evidence_status", "evidence_reason",
    "evidence_fingerprint",
]

COMPLETION_GATE_FIELDS = [
    "geo_completion_decision_id", "company_candidate_id", "semantic_role",
    "phase09_gate_status", "phase09_snapshot_candidate_count", "spark_evidence_count",
    "accepted_spark_evidence_count", "completion_status", "verified_candidate_included",
    "manual_action", "support_providers_json", "phase09_snapshot_candidate_ids_json",
    "spark_geo_evidence_ids_json", "normalized_region", "region_code", "federal_district",
    "verification_scope", "address_consistency_status", "completion_reason", "policy_id",
]

VERIFIED_SNAPSHOT_FIELDS = [
    "geo_verified_candidate_id", "geo_completion_decision_id", "company_candidate_id",
    "semantic_role", "candidate_status", "verification_scope", "region_code",
    "normalized_region", "federal_district", "normalized_address", "latitude", "longitude",
    "address_consistency_status", "support_providers_json",
    "phase09_snapshot_candidate_ids_json", "spark_geo_evidence_ids_json",
    "phase08_fact_candidate_ids_json", "approval_status", "phase10_policy_id",
]

QUEUE_FIELDS = [
    "geo_completion_queue_id", "geo_completion_decision_id", "company_candidate_id",
    "semantic_role", "required_action", "queue_status", "phase09_gate_status",
    "phase09_snapshot_candidate_ids_json", "spark_geo_evidence_ids_json",
    "candidate_preview_json", "reason", "policy_id",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "semantic_role", "severity", "rule_id",
    "message", "details_json",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def _j(values) -> str:
    return json.dumps(sorted({str(v) for v in values if str(v).strip()}), ensure_ascii=False)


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


def _norm_address(value: object) -> str:
    text = _s(value).replace("\x00", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" ,;\t\r\n")


def _address_key(value: object) -> str:
    text = _norm_address(value).lower().replace("ё", "е")
    text = text.replace("—", "-").replace("–", "-")
    text = re.sub(r"[«»\"'`.,:;()\[\]{}]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _coordinate_pair(lat_value: object, lon_value: object) -> tuple[str, str, str]:
    lat_s, lon_s = _s(lat_value), _s(lon_value)
    if not lat_s and not lon_s:
        return "MISSING", "", ""
    if not lat_s or not lon_s:
        return "PARTIAL", lat_s, lon_s
    try:
        lat = float(lat_s.replace(",", "."))
        lon = float(lon_s.replace(",", "."))
    except ValueError:
        return "INVALID_FORMAT", lat_s, lon_s
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return "INVALID_FORMAT", lat_s, lon_s
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return "OUT_OF_RANGE", lat_s, lon_s
    return "VALID", f"{lat:.12g}", f"{lon:.12g}"


def _get(row: dict, *names: str) -> str:
    for name in names:
        if name in row and _s(row.get(name)):
            return _s(row.get(name))
    return ""


def read_spark_bundle(path: Path | None) -> list[dict[str, str]]:
    if path is None:
        return []
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _finding(company_id: str, role: str, severity: str, rule_id: str, message: str, details: dict) -> dict:
    return {
        "finding_id": _stable_id("SGCF", company_id, role, rule_id, json.dumps(details, ensure_ascii=False, sort_keys=True)),
        "company_candidate_id": company_id,
        "semantic_role": role,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def _postposed_region_prefix_matches(ref: RegionReference, address: str) -> list:
    """Resolve only a complete FIRST address component such as 'Пермский кр.'.

    Derived from the pinned region reference, not an INN/company lookup.
    No match on a street, partial prefix, or a different region's text.
    This supplements (never replaces) the normal reference address match.
    """
    first_component = _key(_s(address).split(",", 1)[0])
    if not first_component:
        return []
    matches = {}
    for match in ref.by_code.values():
        name = match.region_name
        suffix_variants = []
        if name.startswith("Республика "):
            suffix_variants = [name[len("Республика "):] + " респ"]
        elif name.endswith(" Республика"):
            suffix_variants = [name[:-len(" Республика")] + " респ"]
        elif name.endswith(" край"):
            suffix_variants = [name[:-len(" край")] + " кр"]
        elif name.endswith(" автономный округ"):
            stem = name[:-len(" автономный округ")]
            suffix_variants = [stem + " а окр", stem + " а о"]
        if any(_key(variant) == first_component for variant in suffix_variants):
            matches[match.region_code] = match
    return list(matches.values())


def normalize_spark_geo_evidence(
    spark_rows: list[dict],
    company_candidates: list[dict],
    ref: RegionReference,
    policy: dict,
) -> tuple[list[dict], list[dict]]:
    """Normalize offline SPARK legal-address rows into registration-role evidence only.

    SPARK fields originate from `.//LegalAddresses/Address` in the frozen legacy parser.
    Exact INN matching is mandatory. No HQ/OPERATION inference is performed.
    """
    accepted_statuses = {str(v).strip().lower() for v in policy.get("accepted_extraction_statuses", ["ok", "success", "succeeded"])}
    require_exact_inn = policy.get("exact_inn_match_required") is True
    company_by_inn: dict[str, str] = {}
    duplicate_company_inns: set[str] = set()
    for row in company_candidates:
        if _s(row.get("identifier_type")).upper() != "INN":
            continue
        inn = normalize_inn(row.get("identifier_value"))
        cid = _s(row.get("company_candidate_id"))
        if not inn or not cid:
            continue
        if inn in company_by_inn and company_by_inn[inn] != cid:
            duplicate_company_inns.add(inn)
        company_by_inn[inn] = cid

    evidence_rows: list[dict] = []
    findings: list[dict] = []
    accepted_fingerprints: set[str] = set()

    for idx, raw in enumerate(spark_rows, 1):
        inn = normalize_inn(_get(raw, "INN", "inn", "Inn", "identifier_value"))
        company_id = company_by_inn.get(inn, "")
        spark_id = _get(raw, "SparkID", "spark_id")
        source_file = _get(raw, "SparkSourceFile", "spark_source_file", "source_file")
        report_date = _get(raw, "SparkReportActualDate", "spark_report_actual_date", "report_date")
        extraction_status = _get(raw, "SparkExtractionStatus", "spark_extraction_status", "extraction_status")
        extraction_confidence = _get(raw, "SparkExtractionConfidence", "spark_extraction_confidence", "extraction_confidence")
        region_raw = _get(raw, "SparkRegion", "spark_region", "region")
        region_code_raw = _get(raw, "SparkRegionCode", "spark_region_code", "region_code")
        city_raw = _get(raw, "SparkCity", "spark_city", "city")
        address_raw = _get(raw, "SparkAddress", "spark_address", "address")
        lat_raw = _get(raw, "SparkLatitude", "spark_latitude", "latitude")
        lon_raw = _get(raw, "SparkLongitude", "spark_longitude", "longitude")
        coord_status, lat_norm, lon_norm = _coordinate_pair(lat_raw, lon_raw)

        name_match = ref.exact(region_raw) if region_raw else None
        code_text = re.sub(r"\D", "", region_code_raw)
        code_match = ref.by_code.get(code_text.zfill(2)) if code_text and len(code_text) <= 2 else None
        address_matches = ref.address_matches(address_raw) if address_raw else []
        for prefix_match in _postposed_region_prefix_matches(ref, address_raw):
            if all(existing.region_code != prefix_match.region_code for existing in address_matches):
                address_matches.append(prefix_match)
        address_match = address_matches[0] if len(address_matches) == 1 else None

        status = "ACCEPTED"
        reason = "SPARK_LEGAL_ADDRESS_ACCEPTED"
        selected = name_match or code_match or address_match

        if not inn:
            status, reason = "REVIEW", "SPARK_INN_MISSING_OR_INVALID"
        elif inn in duplicate_company_inns:
            status, reason = "REVIEW", "SPARK_INN_MAPS_TO_MULTIPLE_COMPANIES"
        elif require_exact_inn and not company_id:
            status, reason = "UNMATCHED", "SPARK_INN_NOT_IN_COMPANY_CANDIDATES"
        elif extraction_status and extraction_status.lower() not in accepted_statuses:
            status, reason = "REVIEW", "SPARK_EXTRACTION_STATUS_NOT_ACCEPTED"
        elif name_match and code_match and name_match.region_code != code_match.region_code:
            status, reason = "REVIEW", "SPARK_REGION_NAME_CODE_MISMATCH"
            selected = None
        elif not selected:
            status, reason = "REVIEW", "SPARK_REGION_UNRESOLVED"
        elif len(address_matches) > 1 and not (name_match or code_match):
            status, reason = "REVIEW", "SPARK_ADDRESS_REGION_AMBIGUOUS"
            selected = None

        fingerprint_payload = {
            "inn": inn,
            "spark_id": spark_id,
            "source_file": source_file,
            "report_date": report_date,
            "region": selected.region_name if selected else region_raw,
            "address": _norm_address(address_raw),
            "latitude": lat_norm,
            "longitude": lon_norm,
        }
        fingerprint = hashlib.sha256(json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if status == "ACCEPTED" and fingerprint in accepted_fingerprints:
            status, reason = "DUPLICATE_REDUNDANT", "SPARK_DUPLICATE_EVIDENCE_ROW"
        elif status == "ACCEPTED":
            accepted_fingerprints.add(fingerprint)

        evidence_id = _stable_id("SGE", inn, idx, fingerprint)
        evidence = {
            "spark_geo_evidence_id": evidence_id,
            "company_candidate_id": company_id,
            "identifier_value": inn,
            "provider": "SPARK",
            "evidence_type": "SPARK_LEGAL_ADDRESS",
            "semantic_role_claim": "REGISTRATION",
            "input_row_number": str(idx),
            "spark_id": spark_id,
            "spark_source_file": source_file,
            "spark_report_actual_date": report_date,
            "spark_extraction_status": extraction_status,
            "spark_extraction_confidence": extraction_confidence,
            "spark_region_raw": region_raw,
            "spark_region_code_raw": region_code_raw,
            "spark_city_raw": city_raw,
            "spark_address_raw": address_raw,
            "spark_latitude_raw": lat_raw,
            "spark_longitude_raw": lon_raw,
            "region_code": selected.region_code if selected else "",
            "normalized_region": selected.region_name if selected else "",
            "federal_district": selected.federal_district if selected else "",
            "normalized_address": _norm_address(address_raw),
            "latitude": lat_norm if coord_status == "VALID" else "",
            "longitude": lon_norm if coord_status == "VALID" else "",
            "coordinate_status": coord_status,
            "evidence_status": status,
            "evidence_reason": reason,
            "evidence_fingerprint": fingerprint,
        }
        evidence_rows.append(evidence)

        if status in {"REVIEW", "UNMATCHED"}:
            findings.append(_finding(
                company_id, "REGISTRATION", "REVIEW", reason,
                "SPARK legal-address evidence could not be safely used as verified registration evidence.",
                {"inn": inn, "input_row_number": idx, "spark_region": region_raw, "spark_region_code": region_code_raw, "spark_address": address_raw},
            ))
        if coord_status not in {"MISSING", "VALID"}:
            findings.append(_finding(
                company_id, "REGISTRATION", "REVIEW", "SPARK_COORDINATE_PAIR_INVALID",
                "SPARK coordinates are contextual only and the supplied pair is incomplete or invalid.",
                {"inn": inn, "coordinate_status": coord_status, "latitude": lat_raw, "longitude": lon_raw},
            ))

    return evidence_rows, findings


def _region_key(row: dict) -> str:
    # Compare providers on the canonical normalized region name. Phase09 Dadata
    # snapshots intentionally do not carry the reference region_code, while
    # SPARK evidence may carry it; using code-first would create false
    # conflicts for the same normalized region.
    name = _s(row.get("normalized_region"))
    if name:
        return name.lower().replace("ё", "е")
    code = _s(row.get("region_code"))
    return f"code:{code}" if code else ""


def complete_verified_geo(
    phase09_gates: list[dict],
    phase09_snapshot: list[dict],
    spark_evidence: list[dict],
    policy: dict,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Combine Phase09 trusted candidates with offline SPARK legal-address evidence.

    Output remains CANDIDATE_ONLY. Dadata/SPARK region disagreement is a true verified conflict.
    Source-record evidence is not read here and therefore cannot regain eligibility.
    """
    if policy.get("mode") != "shadow" or policy.get("gating") is not False:
        raise ValueError("Phase10 requires shadow/non-routing mode")
    forbidden = ("network_enabled", "budibase_writes", "routing_changes", "write_final_facts", "approved_geo_output_enabled", "description_consumption_enabled")
    if any(policy.get(k) is not False for k in forbidden):
        raise ValueError("Phase10 policy enables forbidden downstream/final behavior")
    if policy.get("spark_legal_address_supports_registration") is not True:
        raise ValueError("Phase10 requires explicit SPARK legal-address -> REGISTRATION rule")
    if policy.get("spark_legal_address_supports_headquarters") is not False or policy.get("spark_legal_address_supports_operation") is not False:
        raise ValueError("SPARK legal address must not imply HQ/OPERATION")
    if policy.get("verified_provider_conflict_requires_manual") is not True:
        raise ValueError("Verified provider conflicts must remain manual")

    policy_id = _s(policy.get("policy_id"))
    snap_by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in phase09_snapshot:
        snap_by_key[(_s(row.get("company_candidate_id")), _s(row.get("semantic_role")))].append(row)
    spark_by_company: dict[str, list[dict]] = defaultdict(list)
    for row in spark_evidence:
        if _s(row.get("evidence_status")) == "ACCEPTED" and _s(row.get("company_candidate_id")):
            spark_by_company[_s(row.get("company_candidate_id"))].append(row)

    gates: list[dict] = []
    verified_snapshot: list[dict] = []
    queue: list[dict] = []
    findings: list[dict] = []

    for p9 in phase09_gates:
        company_id = _s(p9.get("company_candidate_id"))
        role = _s(p9.get("semantic_role"))
        decision_id = _stable_id("GCOMP", company_id, role)
        p9_status = _s(p9.get("gate_status"))
        p9_snaps = snap_by_key.get((company_id, role), [])
        spark_rows = spark_by_company.get(company_id, []) if role == "REGISTRATION" else []
        spark_all_count = sum(1 for r in spark_evidence if _s(r.get("company_candidate_id")) == company_id)
        spark_ids = [_s(r.get("spark_geo_evidence_id")) for r in spark_rows]
        p9_ids = [_s(r.get("geo_snapshot_candidate_id")) for r in p9_snaps]
        providers: set[str] = set()
        for row in p9_snaps:
            providers.update(v.upper() for v in _loads_list(row.get("trusted_support_providers_json") or row.get("support_providers_json")))
        if spark_rows:
            providers.add("SPARK")

        status = "PRESERVE_UNKNOWN"
        included = False
        manual_action = ""
        region_name = region_code = district = ""
        scope = ""
        addr_status = "NOT_APPLICABLE"
        reason = "No verified candidate exists for this role."
        chosen_address = chosen_lat = chosen_lon = ""
        phase08_fact_ids: list[str] = []
        for row in p9_snaps:
            if _s(row.get("geo_fact_candidate_id")):
                phase08_fact_ids.append(_s(row.get("geo_fact_candidate_id")))

        if role != "REGISTRATION":
            if p9_status == "PRESERVE_UNKNOWN":
                status, reason = "PRESERVE_UNKNOWN", "No verified role-specific evidence; UNKNOWN remains UNKNOWN."
            elif p9_status in {"MANUAL_REVIEW_REQUIRED", "MANUAL_ADJUDICATION_REQUIRED", "MANUAL_VERIFICATION_REQUIRED"}:
                status = p9_status
                manual_action = {
                    "MANUAL_REVIEW_REQUIRED": "MANUAL_REVIEW",
                    "MANUAL_ADJUDICATION_REQUIRED": "MANUAL_ADJUDICATION",
                    "MANUAL_VERIFICATION_REQUIRED": "MANUAL_VERIFICATION",
                }[p9_status]
                reason = "Phase09 manual state carried forward; SPARK legal address cannot support this role."
            elif p9_snaps:
                # Future-proof: preserve already verified non-registration facts from Phase09; current frozen runs have none.
                status, included = "VERIFIED_PHASE09_CARRY_FORWARD", True
                first = p9_snaps[0]
                region_name, region_code = _s(first.get("normalized_region")), ""
                chosen_address, chosen_lat, chosen_lon = _s(first.get("normalized_address")), _s(first.get("latitude")), _s(first.get("longitude"))
                scope = "LEGAL_ADDRESS" if chosen_address else "REGION"
                addr_status = "SINGLE_VERIFIED_PROVIDER"
                reason = "Verified Phase09 candidate carried forward without SPARK role inference."
        else:
            p9_regions = {_region_key(r) for r in p9_snaps if _region_key(r)}
            spark_regions = {_region_key(r) for r in spark_rows if _region_key(r)}
            all_regions = p9_regions | spark_regions

            if len(p9_regions) > 1 or len(spark_regions) > 1 or len(all_regions) > 1:
                status = "VERIFIED_PROVIDER_CONFLICT"
                manual_action = "MANUAL_ADJUDICATION"
                reason = "Verified registration evidence contains more than one normalized region; no provider is auto-selected."
                findings.append(_finding(
                    company_id, role, "REVIEW", "VERIFIED_PROVIDER_REGION_CONFLICT",
                    "Dadata/SPARK or repeated verified SPARK evidence disagrees on registration region.",
                    {"phase09_regions": sorted(p9_regions), "spark_regions": sorted(spark_regions)},
                ))
            elif p9_snaps and spark_rows and len(all_regions) == 1:
                first_p9, first_sp = p9_snaps[0], spark_rows[0]
                region_name = _s(first_p9.get("normalized_region")) or _s(first_sp.get("normalized_region"))
                region_code = _s(first_sp.get("region_code"))
                district = _s(first_sp.get("federal_district"))
                d_addr = _s(first_p9.get("normalized_address"))
                s_addrs = sorted({_s(r.get("normalized_address")) for r in spark_rows if _s(r.get("normalized_address"))})
                if d_addr and s_addrs and all(_address_key(d_addr) == _address_key(a) for a in s_addrs):
                    status, included = "VERIFIED_PROVIDER_AGREEMENT", True
                    scope = "LEGAL_ADDRESS"
                    addr_status = "AGREED"
                    chosen_address = d_addr
                    chosen_lat, chosen_lon = _s(first_p9.get("latitude")), _s(first_p9.get("longitude"))
                    reason = "Dadata and SPARK agree on registration region and normalized legal-address text."
                else:
                    status, included = "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW", True
                    scope = "REGION"
                    addr_status = "VERIFIED_ADDRESS_DISAGREEMENT_OR_INCOMPARABLE"
                    reason = "Dadata and SPARK agree on registration region, but legal-address text is not identical enough for automatic address selection."
                    findings.append(_finding(
                        company_id, role, "INFO", "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW",
                        "Registration region is corroborated by Dadata and SPARK; address-level selection remains unresolved.",
                        {"dadata_address": d_addr, "spark_addresses": s_addrs},
                    ))
            elif p9_snaps and not spark_rows:
                first = p9_snaps[0]
                status, included = "VERIFIED_DADATA_ONLY", True
                region_name = _s(first.get("normalized_region"))
                chosen_address, chosen_lat, chosen_lon = _s(first.get("normalized_address")), _s(first.get("latitude")), _s(first.get("longitude"))
                scope = "LEGAL_ADDRESS" if chosen_address else "REGION"
                addr_status = "SINGLE_VERIFIED_PROVIDER"
                reason = "Registration candidate remains supported by verified Dadata evidence; no accepted SPARK evidence was supplied."
            elif spark_rows and not p9_snaps:
                first = spark_rows[0]
                status, included = "VERIFIED_SPARK_ONLY", True
                region_name, region_code, district = _s(first.get("normalized_region")), _s(first.get("region_code")), _s(first.get("federal_district"))
                addresses = sorted({_s(r.get("normalized_address")) for r in spark_rows if _s(r.get("normalized_address"))})
                if len(addresses) == 1:
                    chosen_address = addresses[0]
                    chosen_lat, chosen_lon = _s(first.get("latitude")), _s(first.get("longitude"))
                    scope = "LEGAL_ADDRESS"
                    addr_status = "SINGLE_VERIFIED_PROVIDER"
                else:
                    scope = "REGION"
                    addr_status = "SPARK_MULTIPLE_ADDRESSES_REVIEW"
                    if len(addresses) > 1:
                        findings.append(_finding(
                            company_id, role, "INFO", "SPARK_MULTIPLE_LEGAL_ADDRESSES_SAME_REGION",
                            "SPARK rows agree on registration region but contain multiple legal-address strings; region is retained without selecting an address.",
                            {"spark_addresses": addresses},
                        ))
                reason = "Previously unverified registration now has accepted SPARK legal-address evidence."
            else:
                if p9_status == "PRESERVE_UNKNOWN":
                    status, reason = "PRESERVE_UNKNOWN", "No Dadata/SPARK registration evidence; UNKNOWN remains UNKNOWN."
                elif p9_status == "MANUAL_REVIEW_REQUIRED":
                    status, manual_action = "MANUAL_REVIEW_REQUIRED", "MANUAL_REVIEW"
                    reason = "No accepted verified provider evidence clears the Phase09 review state."
                elif p9_status == "MANUAL_ADJUDICATION_REQUIRED":
                    status, manual_action = "MANUAL_ADJUDICATION_REQUIRED", "MANUAL_ADJUDICATION"
                    reason = "Phase09 verified-provider conflict remains unresolved."
                else:
                    status, manual_action = "MANUAL_VERIFICATION_REQUIRED", "MANUAL_VERIFICATION"
                    reason = "Only unverified/no usable registration evidence is available."

        gate = {
            "geo_completion_decision_id": decision_id,
            "company_candidate_id": company_id,
            "semantic_role": role,
            "phase09_gate_status": p9_status,
            "phase09_snapshot_candidate_count": str(len(p9_snaps)),
            "spark_evidence_count": str(spark_all_count if role == "REGISTRATION" else 0),
            "accepted_spark_evidence_count": str(len(spark_rows)),
            "completion_status": status,
            "verified_candidate_included": "1" if included else "0",
            "manual_action": manual_action,
            "support_providers_json": _j(providers),
            "phase09_snapshot_candidate_ids_json": _j(p9_ids),
            "spark_geo_evidence_ids_json": _j(spark_ids),
            "normalized_region": region_name,
            "region_code": region_code,
            "federal_district": district,
            "verification_scope": scope,
            "address_consistency_status": addr_status,
            "completion_reason": reason,
            "policy_id": policy_id,
        }
        gates.append(gate)

        if included:
            vcid = _stable_id("GVCS", company_id, role, region_code or region_name, scope, status)
            verified_snapshot.append({
                "geo_verified_candidate_id": vcid,
                "geo_completion_decision_id": decision_id,
                "company_candidate_id": company_id,
                "semantic_role": role,
                "candidate_status": status,
                "verification_scope": scope,
                "region_code": region_code,
                "normalized_region": region_name,
                "federal_district": district,
                "normalized_address": chosen_address,
                "latitude": chosen_lat,
                "longitude": chosen_lon,
                "address_consistency_status": addr_status,
                "support_providers_json": _j(providers),
                "phase09_snapshot_candidate_ids_json": _j(p9_ids),
                "spark_geo_evidence_ids_json": _j(spark_ids),
                "phase08_fact_candidate_ids_json": _j(phase08_fact_ids),
                "approval_status": "CANDIDATE_ONLY",
                "phase10_policy_id": policy_id,
            })

        if manual_action:
            qid = _stable_id("GVCQ", company_id, role, manual_action)
            previews = []
            for row in p9_snaps:
                previews.append({
                    "provider": "PHASE09_TRUSTED",
                    "region": _s(row.get("normalized_region")),
                    "address": _s(row.get("normalized_address")),
                    "snapshot_id": _s(row.get("geo_snapshot_candidate_id")),
                })
            for row in spark_rows:
                previews.append({
                    "provider": "SPARK",
                    "region": _s(row.get("normalized_region")),
                    "address": _s(row.get("normalized_address")),
                    "evidence_id": _s(row.get("spark_geo_evidence_id")),
                    "report_date": _s(row.get("spark_report_actual_date")),
                })
            queue.append({
                "geo_completion_queue_id": qid,
                "geo_completion_decision_id": decision_id,
                "company_candidate_id": company_id,
                "semantic_role": role,
                "required_action": manual_action,
                "queue_status": "OPEN",
                "phase09_gate_status": p9_status,
                "phase09_snapshot_candidate_ids_json": _j(p9_ids),
                "spark_geo_evidence_ids_json": _j(spark_ids),
                "candidate_preview_json": json.dumps(previews, ensure_ascii=False, sort_keys=True),
                "reason": reason,
                "policy_id": policy_id,
            })

    return gates, verified_snapshot, queue, findings


def summarize(
    spark_evidence: list[dict],
    gates: list[dict],
    snapshot: list[dict],
    queue: list[dict],
    findings: list[dict],
    policy: dict,
) -> dict:
    status_counts = Counter(_s(r.get("completion_status")) for r in gates)
    evidence_counts = Counter(_s(r.get("evidence_status")) for r in spark_evidence)
    role_counts: dict[str, dict[str, int]] = {}
    for role in ROLE_ORDER:
        role_counts[role] = dict(Counter(_s(r.get("completion_status")) for r in gates if _s(r.get("semantic_role")) == role))
    return {
        "policy_id": _s(policy.get("policy_id")),
        "mode": _s(policy.get("mode")),
        "spark_input_rows": len(spark_evidence),
        "spark_evidence_status_counts": dict(evidence_counts),
        "completion_gate_rows": len(gates),
        "completion_status_counts": dict(status_counts),
        "completion_status_by_role": role_counts,
        "verified_candidate_snapshot_rows": len(snapshot),
        "manual_queue_rows": len(queue),
        "finding_counts": dict(Counter(_s(r.get("severity")) for r in findings)),
        "verified_provider_conflicts": status_counts.get("VERIFIED_PROVIDER_CONFLICT", 0),
        "verified_spark_only": status_counts.get("VERIFIED_SPARK_ONLY", 0),
        "verified_dadata_only": status_counts.get("VERIFIED_DADATA_ONLY", 0),
        "verified_provider_agreement": status_counts.get("VERIFIED_PROVIDER_AGREEMENT", 0),
        "verified_region_agreement_address_review": status_counts.get("VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW", 0),
        "manual_verification_required": status_counts.get("MANUAL_VERIFICATION_REQUIRED", 0),
        "unknown_preserved": status_counts.get("PRESERVE_UNKNOWN", 0),
        "spark_to_headquarters_promotions": 0,
        "spark_to_operation_promotions": 0,
        "source_record_promotions": 0,
        "approved_geo_outputs": 0,
        "description_inputs_emitted": 0,
        "network_calls": 0,
        "budibase_writes": 0,
        "routing_changes": 0,
        "final_geo_writes": 0,
    }
