from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

LOCATION_FIELDS = [
    "location_candidate_id", "company_candidate_id", "candidate_type", "precision",
    "country", "region_code", "normalized_region", "federal_district",
    "normalized_address", "latitude", "longitude", "coordinate_provider",
    "normalization_status", "coordinate_status", "dadata_response_id",
]

LINK_FIELDS = [
    "location_candidate_id", "geo_evidence_id", "company_candidate_id",
    "source_record_id", "provider", "evidence_type", "evidence_role_claim",
    "relationship_type", "evidence_raw_value", "segment_raw_value",
    "normalized_value", "segment_index",
]

FINDING_FIELDS = [
    "finding_id", "company_candidate_id", "geo_evidence_id", "source_record_id",
    "severity", "rule_id", "message", "details_json",
]


def _s(value: object) -> str:
    return str(value or "").strip()


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "|".join(_s(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"


def stable_location_candidate_id(*parts: object) -> str:
    return _stable_id("LOCC", *parts)


def stable_geo_normalization_finding_id(*parts: object) -> str:
    return _stable_id("GEONF", *parts)


def _key(value: object) -> str:
    text = _s(value).lower().replace("ё", "е")
    text = text.replace("—", "-").replace("–", "-")
    text = re.sub(r"[«»\"'`.,:()\[\]{}]", " ", text)
    text = text.replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _normalize_address_text(value: object) -> str:
    text = _s(value).replace("\x00", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" ,;\t\r\n")


@dataclass(frozen=True)
class RegionMatch:
    region_code: str
    region_name: str
    federal_district: str


class RegionReference:
    def __init__(self, rows: list[dict[str, str]]):
        self.rows = rows
        self.by_code: dict[str, RegionMatch] = {}
        alias_targets: dict[str, set[RegionMatch]] = defaultdict(set)
        for row in rows:
            match = RegionMatch(_s(row.get("region_code")), _s(row.get("region_name")), _s(row.get("federal_district")))
            if not match.region_code or not match.region_name:
                continue
            self.by_code[match.region_code] = match
            aliases = {_s(row.get("region_name"))}
            aliases.update(a.strip() for a in _s(row.get("aliases")).split("|") if a.strip())
            for alias in aliases:
                k = _key(alias)
                if k:
                    alias_targets[k].add(match)
        self.alias_targets = alias_targets
        self.unambiguous_aliases = {k: next(iter(v)) for k, v in alias_targets.items() if len(v) == 1}
        self.ambiguous_aliases = {k: v for k, v in alias_targets.items() if len(v) > 1}
        self._address_aliases = sorted(self.unambiguous_aliases.items(), key=lambda kv: len(kv[0]), reverse=True)

    @classmethod
    def load(cls, path: Path) -> "RegionReference":
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            return cls(list(csv.DictReader(handle)))

    def exact(self, raw: object) -> RegionMatch | None:
        return self.unambiguous_aliases.get(_key(raw))

    def address_matches(self, address: object) -> list[RegionMatch]:
        hay = f" {_key(address)} "
        found: dict[str, RegionMatch] = {}
        for alias, match in self._address_aliases:
            needle = f" {alias} "
            if needle in hay:
                found[match.region_code] = match
        return list(found.values())


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _finding(evidence: dict, severity: str, rule_id: str, message: str, details: dict) -> dict:
    return {
        "finding_id": stable_geo_normalization_finding_id(
            _s(evidence.get("geo_evidence_id")), rule_id,
            json.dumps(details, ensure_ascii=False, sort_keys=True),
        ),
        "company_candidate_id": _s(evidence.get("company_candidate_id")),
        "geo_evidence_id": _s(evidence.get("geo_evidence_id")),
        "source_record_id": _s(evidence.get("source_record_id")),
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "details_json": json.dumps(details, ensure_ascii=False, sort_keys=True),
    }


def _split_operation(raw: str, ref: RegionReference) -> list[tuple[str, RegionMatch | None]]:
    """Deterministic split. Comma is only a delimiter when every comma-token is an exact known region alias."""
    raw = _s(raw)
    if not raw:
        return []
    base_parts = [p.strip() for p in re.split(r"[;|\n]+", raw) if p.strip()]
    result: list[tuple[str, RegionMatch | None]] = []
    for part in base_parts:
        exact = ref.exact(part)
        if exact:
            result.append((part, exact))
            continue
        comma_parts = [p.strip() for p in part.split(",") if p.strip()]
        comma_matches = [ref.exact(p) for p in comma_parts]
        if len(comma_parts) > 1 and all(comma_matches):
            result.extend(zip(comma_parts, comma_matches))
        else:
            result.append((part, None))
    return result


def _coord_pair(evidence: dict) -> tuple[str, str, str, tuple[float, float] | None]:
    lat_s, lon_s = _s(evidence.get("latitude")), _s(evidence.get("longitude"))
    if not lat_s and not lon_s:
        return "MISSING", lat_s, lon_s, None
    if not lat_s or not lon_s:
        return "PARTIAL", lat_s, lon_s, None
    try:
        lat, lon = float(lat_s.replace(",", ".")), float(lon_s.replace(",", "."))
    except ValueError:
        return "INVALID_FORMAT", lat_s, lon_s, None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return "INVALID_FORMAT", lat_s, lon_s, None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return "OUT_OF_RANGE", lat_s, lon_s, None
    return "VALID", lat_s, lon_s, (lat, lon)


def normalize_geo_evidence(
    evidence_rows: list[dict],
    ref: RegionReference,
    policy: dict,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Normalize Phase06 evidence into location candidates only; never create final company-role facts."""
    candidates: dict[str, dict] = {}
    links: list[dict] = []
    findings: list[dict] = []
    address_candidate_by_response: dict[tuple[str, str], str] = {}
    pending_coords: list[dict] = []

    def add_link(candidate_id: str, evidence: dict, relationship_type: str, *, raw_value: str, segment_value: str, normalized_value: str, segment_index: int = 1) -> None:
        links.append({
            "location_candidate_id": candidate_id,
            "geo_evidence_id": _s(evidence.get("geo_evidence_id")),
            "company_candidate_id": _s(evidence.get("company_candidate_id")),
            "source_record_id": _s(evidence.get("source_record_id")),
            "provider": _s(evidence.get("provider")),
            "evidence_type": _s(evidence.get("evidence_type")),
            "evidence_role_claim": _s(evidence.get("semantic_role_claim")),
            "relationship_type": relationship_type,
            "evidence_raw_value": raw_value,
            "segment_raw_value": segment_value,
            "normalized_value": normalized_value,
            "segment_index": str(segment_index),
        })

    for evidence in evidence_rows:
        etype = _s(evidence.get("evidence_type"))
        company_id = _s(evidence.get("company_candidate_id"))
        evidence_id = _s(evidence.get("geo_evidence_id"))

        if etype == "SOURCE_REGION_CLAIM":
            raw = _s(evidence.get("raw_region_text"))
            role = _s(evidence.get("semantic_role_claim"))
            segments = _split_operation(raw, ref) if role == "OPERATION" else [(raw, ref.exact(raw))]
            for idx, (segment, match) in enumerate(segments, 1):
                if match:
                    candidate_id = stable_location_candidate_id(company_id, "REGION", match.region_code)
                    candidate = candidates.setdefault(candidate_id, {
                        "location_candidate_id": candidate_id,
                        "company_candidate_id": company_id,
                        "candidate_type": "REGION",
                        "precision": "REGION",
                        "country": "",
                        "region_code": match.region_code,
                        "normalized_region": match.region_name,
                        "federal_district": match.federal_district,
                        "normalized_address": "",
                        "latitude": "",
                        "longitude": "",
                        "coordinate_provider": "",
                        "normalization_status": "NORMALIZED",
                        "coordinate_status": "NOT_APPLICABLE",
                        "dadata_response_id": "",
                    })
                    add_link(candidate_id, evidence, "NORMALIZED_REGION_FROM_SOURCE_CLAIM", raw_value=raw, segment_value=segment, normalized_value=match.region_name, segment_index=idx)
                else:
                    unresolved_key = _key(segment) or segment
                    candidate_id = stable_location_candidate_id(company_id, "REGION_UNRESOLVED", unresolved_key)
                    candidates.setdefault(candidate_id, {
                        "location_candidate_id": candidate_id,
                        "company_candidate_id": company_id,
                        "candidate_type": "REGION",
                        "precision": "REGION",
                        "country": "",
                        "region_code": "",
                        "normalized_region": "",
                        "federal_district": "",
                        "normalized_address": "",
                        "latitude": "",
                        "longitude": "",
                        "coordinate_provider": "",
                        "normalization_status": "UNRECOGNIZED_REGION",
                        "coordinate_status": "NOT_APPLICABLE",
                        "dadata_response_id": "",
                    })
                    add_link(candidate_id, evidence, "UNRESOLVED_REGION_FROM_SOURCE_CLAIM", raw_value=raw, segment_value=segment, normalized_value="", segment_index=idx)
                    findings.append(_finding(
                        evidence, "REVIEW", "GEO_REGION_UNRECOGNIZED",
                        "Source region claim did not match an explicit region reference alias; raw value is preserved without fuzzy correction.",
                        {"raw_value": raw, "segment": segment, "role_claim": role},
                    ))
            if role == "OPERATION" and len(segments) > 1:
                findings.append(_finding(
                    evidence, "INFO", "GEO_OPERATION_MULTI_VALUE_SPLIT",
                    "Operation source claim was deterministically split into multiple location candidates.",
                    {"raw_value": raw, "segments": [s for s, _ in segments]},
                ))
            continue

        if etype == "DADATA_LEGAL_ADDRESS":
            address = _normalize_address_text(evidence.get("address_text"))
            response_id = _s(evidence.get("dadata_response_id"))
            matches = ref.address_matches(address)
            if len(matches) == 1:
                match = matches[0]
                status = "NORMALIZED"
                region_code, region_name, fd = match.region_code, match.region_name, match.federal_district
            elif len(matches) == 0:
                status = "ADDRESS_REGION_UNRESOLVED"
                region_code = region_name = fd = ""
                findings.append(_finding(
                    evidence, "REVIEW", "GEO_ADDRESS_REGION_UNRESOLVED",
                    "Dadata legal address was preserved but no unique explicit region reference could be extracted.",
                    {"address": address},
                ))
            else:
                status = "ADDRESS_REGION_AMBIGUOUS"
                region_code = region_name = fd = ""
                findings.append(_finding(
                    evidence, "REVIEW", "GEO_ADDRESS_REGION_AMBIGUOUS",
                    "Dadata legal address matched more than one canonical region; no region was selected.",
                    {"address": address, "matches": [m.region_name for m in matches]},
                ))
            candidate_id = stable_location_candidate_id(company_id, "ADDRESS", _key(address))
            candidates[candidate_id] = {
                "location_candidate_id": candidate_id,
                "company_candidate_id": company_id,
                "candidate_type": "LEGAL_ADDRESS",
                "precision": "ADDRESS",
                "country": "",
                "region_code": region_code,
                "normalized_region": region_name,
                "federal_district": fd,
                "normalized_address": address,
                "latitude": "",
                "longitude": "",
                "coordinate_provider": "",
                "normalization_status": status,
                "coordinate_status": "MISSING",
                "dadata_response_id": response_id,
            }
            address_candidate_by_response[(company_id, response_id)] = candidate_id
            add_link(candidate_id, evidence, "NORMALIZED_DADATA_LEGAL_ADDRESS", raw_value=_s(evidence.get("address_text")), segment_value=address, normalized_value=address)
            continue

        if etype == "DADATA_LEGAL_ADDRESS_COORDINATES":
            pending_coords.append(evidence)
            continue

        findings.append(_finding(
            evidence, "INFO", "GEO_EVIDENCE_TYPE_NOT_NORMALIZED",
            "Evidence type is outside the Phase07 normalization contract and was left untouched.",
            {"evidence_type": etype},
        ))

    # Coordinates are evaluated after address candidates exist.
    for evidence in pending_coords:
        company_id = _s(evidence.get("company_candidate_id"))
        response_id = _s(evidence.get("dadata_response_id"))
        pair_status, lat_s, lon_s, pair = _coord_pair(evidence)
        candidate_id = address_candidate_by_response.get((company_id, response_id))
        if not candidate_id:
            findings.append(_finding(
                evidence, "REVIEW", "GEO_COORDINATES_WITHOUT_ADDRESS_CANDIDATE",
                "Legal-address coordinates cannot be promoted to a location candidate without the legal-address evidence they belong to.",
                {"latitude": lat_s, "longitude": lon_s, "pair_status": pair_status},
            ))
            continue
        candidate = candidates[candidate_id]
        if pair_status == "VALID" and pair:
            lat, lon = pair
            existing = (candidate.get("latitude"), candidate.get("longitude"))
            if existing[0] and existing[1] and (float(existing[0]), float(existing[1])) != (lat, lon):
                candidate["latitude"] = candidate["longitude"] = ""
                candidate["coordinate_provider"] = ""
                candidate["coordinate_status"] = "CONFLICT"
                candidate["normalization_status"] = "REVIEW_COORDINATE_CONFLICT"
                findings.append(_finding(
                    evidence, "REVIEW", "GEO_COORDINATE_CONFLICT",
                    "Conflicting coordinate evidence exists for the same normalized legal-address candidate; no coordinate pair was selected.",
                    {"existing": list(existing), "incoming": [lat, lon]},
                ))
            else:
                candidate["latitude"] = format(lat, ".12g")
                candidate["longitude"] = format(lon, ".12g")
                candidate["coordinate_provider"] = _s(evidence.get("provider")) or "DADATA"
                candidate["coordinate_status"] = "VALID"
            add_link(candidate_id, evidence, "COORDINATES_FOR_LEGAL_ADDRESS", raw_value=f"{lat_s},{lon_s}", segment_value=f"{lat_s},{lon_s}", normalized_value=f"{candidate.get('latitude')},{candidate.get('longitude')}")
        elif pair_status == "PARTIAL":
            candidate["coordinate_status"] = "PARTIAL"
            findings.append(_finding(
                evidence, "REVIEW", "GEO_PARTIAL_COORDINATE_PAIR",
                "Only one coordinate component is present; coordinates were not attached to the normalized location candidate.",
                {"latitude": lat_s, "longitude": lon_s},
            ))
        elif pair_status in {"INVALID_FORMAT", "OUT_OF_RANGE"}:
            candidate["coordinate_status"] = pair_status
            findings.append(_finding(
                evidence, "REVIEW", "GEO_INVALID_COORDINATE_PAIR",
                "Coordinate pair failed deterministic numeric/range validation and was not attached to the location candidate.",
                {"latitude": lat_s, "longitude": lon_s, "pair_status": pair_status},
            ))

    # deterministic order
    candidate_rows = sorted(candidates.values(), key=lambda r: (r["company_candidate_id"], r["candidate_type"], r["location_candidate_id"]))
    link_rows = sorted(links, key=lambda r: (r["location_candidate_id"], r["geo_evidence_id"], int(r["segment_index"] or 0), r["relationship_type"]))
    finding_rows = sorted(findings, key=lambda r: (r["severity"], r["rule_id"], r["finding_id"]))
    return candidate_rows, link_rows, finding_rows


def summarize(candidates: list[dict], links: list[dict], findings: list[dict], policy: dict) -> dict:
    sev = Counter(r.get("severity") for r in findings)
    rules = Counter(r.get("rule_id") for r in findings)
    statuses = Counter(r.get("normalization_status") for r in candidates)
    coord = Counter(r.get("coordinate_status") for r in candidates)
    return {
        "policy_id": policy.get("policy_id"),
        "mode": policy.get("mode"),
        "gating": policy.get("gating"),
        "network_calls": 0,
        "routing_changes": 0,
        "location_candidates": len(candidates),
        "region_candidates": sum(1 for r in candidates if r.get("candidate_type") == "REGION"),
        "legal_address_candidates": sum(1 for r in candidates if r.get("candidate_type") == "LEGAL_ADDRESS"),
        "evidence_links": len(links),
        "normalized_region_candidates": sum(1 for r in candidates if r.get("normalized_region")),
        "unresolved_region_candidates": sum(1 for r in candidates if r.get("candidate_type") == "REGION" and not r.get("normalized_region")),
        "valid_coordinate_candidates": sum(1 for r in candidates if r.get("coordinate_status") == "VALID"),
        "normalization_status_counts": dict(sorted(statuses.items())),
        "coordinate_status_counts": dict(sorted(coord.items())),
        "finding_severity_counts": dict(sorted(sev.items())),
        "finding_rule_counts": dict(sorted(rules.items())),
        "forbidden_inference_counts": {
            "region_from_inn": 0,
            "hq_from_registration": 0,
            "operation_from_registration": 0,
            "legal_address_to_headquarters": 0,
            "legal_address_to_operation": 0,
            "final_role_assignments": 0,
        },
    }
