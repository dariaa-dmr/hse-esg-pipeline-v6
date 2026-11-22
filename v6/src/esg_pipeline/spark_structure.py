from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Iterable


CONTRACT_VERSION = "SPARK_STRUCTURE_OBSERVATION_V1"
EVIDENCE_TYPE = "SPARK_STRUCTURAL_OPERATION_LOCATION"


class SourceMethod(StrEnum):
    COMPANY_STRUCTURE = "CompanyStructure"
    EXTENDED_REPORT = "ExtendedReport"


class SourceDataset(StrEnum):
    COMPANY = "COMPANY"
    ROSSTAT = "ROSSTAT"
    EGRUL = "EGRUL"
    FCSM = "FCSM"
    EXTENDED_REPORT = "EXTENDED_REPORT"


class RelationClass(StrEnum):
    BRANCH = "BRANCH"
    REPRESENTATIVE_OFFICE = "REPRESENTATIVE_OFFICE"
    SEPARATE_SUBDIVISION = "SEPARATE_SUBDIVISION"
    SUBDIVISION_OF_SUBDIVISION = "SUBDIVISION_OF_SUBDIVISION"
    SUBSIDIARY = "SUBSIDIARY"
    COOWNER = "COOWNER"
    UNKNOWN = "UNKNOWN"


class IdentityState(StrEnum):
    SAME = "SAME"
    DIFFERENT = "DIFFERENT"
    REVIEW = "REVIEW"


class ProjectionEligibility(StrEnum):
    AUTO_ELIGIBLE_CANDIDATE = "AUTO_ELIGIBLE_CANDIDATE"
    NOT_TARGET_COMPANY_LOCATION = "NOT_TARGET_COMPANY_LOCATION"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


@dataclass(frozen=True, slots=True)
class ArtifactMeta:
    artifact_ref: str
    sha256: str
    capture_timestamp: str | None = None


@dataclass(frozen=True, slots=True)
class ParentIdentity:
    spark_id: str | None
    inn: str | None
    ogrn: str | None
    name: str | None


@dataclass(frozen=True, slots=True)
class StructureObservation:
    structure_observation_id: str
    contract_version: str
    parent_spark_id: str | None
    parent_inn: str | None
    parent_ogrn: str | None
    parent_name: str | None
    node_spark_id: str | None
    node_inn: str | None
    node_ogrn: str | None
    node_name: str | None
    node_full_name: str | None
    source_method: str
    source_dataset: str
    source_actual_date: str | None
    capture_timestamp: str | None
    raw_artifact_ref: str
    raw_artifact_sha256: str
    raw_relation_group: str
    raw_relation_tag: str
    raw_okopf_code: str | None
    raw_okopf_name: str | None
    share_part: str | None
    share_part_rur: str | None
    kpp: str | None
    tosp: str | None
    open_date: str | None
    term_date: str | None
    registration_date: str | None
    address_raw: str | None
    normalized_address_key: str | None
    same_legal_entity: str
    normalized_relation_class: str
    projection_eligibility: str
    review_reason: str | None


@dataclass(frozen=True, slots=True)
class LegalAddressObservation:
    parent_spark_id: str | None
    parent_inn: str | None
    parent_ogrn: str | None
    raw_artifact_ref: str
    raw_artifact_sha256: str
    source_actual_date: str | None
    address_raw: str | None


@dataclass(frozen=True, slots=True)
class NormalizedStructureNode:
    normalized_node_key: str
    parent_inn: str | None
    parent_spark_id: str | None
    node_spark_id: str | None
    node_inn: str | None
    node_ogrn: str | None
    normalized_relation_class: str
    address_raw: str | None
    normalized_address_key: str | None
    kpp: str | None
    tosp: str | None
    same_legal_entity: str
    projection_eligibility: str
    review_reasons: tuple[str, ...]
    provenance: tuple[dict[str, str | None], ...]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    severity: str
    artifact_ref: str | None
    spark_id: str | None = None
    inn: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class CountDiagnostic:
    spark_id: str | None
    inn: str | None
    metric: str
    company_structure_count: int
    extended_report_count: int
    delta: int
    severity: str = "DIAGNOSTIC"


@dataclass(frozen=True, slots=True)
class StructureBundleResult:
    input_sha256: str
    observations: tuple[StructureObservation, ...]
    normalized_nodes: tuple[NormalizedStructureNode, ...]
    legal_addresses: tuple[LegalAddressObservation, ...]
    diagnostics: tuple[Diagnostic, ...]
    count_diagnostics: tuple[CountDiagnostic, ...]
    manifest: tuple[dict[str, object], ...]
    metrics: dict[str, object]


RELATION_GROUPS: dict[str, tuple[str, SourceDataset, RelationClass]] = {
    "AffiliatedCompaniesRosstat": (
        "AffiliatedCompanyRosstat", SourceDataset.ROSSTAT, RelationClass.SUBSIDIARY,
    ),
    "AffiliatedCompaniesFCSM": (
        "AffiliatedCompanyFCSM", SourceDataset.FCSM, RelationClass.SUBSIDIARY,
    ),
    "AffiliatedCompaniesEGRUL": (
        "AffiliatedCompanyEGRUL", SourceDataset.EGRUL, RelationClass.SUBSIDIARY,
    ),
    "CoownersFCSM": ("CoownerFCSM", SourceDataset.FCSM, RelationClass.COOWNER),
    "CoownersRosstat": (
        "CoownerRosstat", SourceDataset.ROSSTAT, RelationClass.COOWNER,
    ),
    "CoownersEGRUL": (
        "CoownerEGRUL", SourceDataset.EGRUL, RelationClass.COOWNER,
    ),
    "Branches": ("Branch", SourceDataset.COMPANY, RelationClass.BRANCH),
    "BranchesRosstat": (
        "BranchRosstat", SourceDataset.ROSSTAT, RelationClass.BRANCH,
    ),
    "BranchesEGRUL": (
        "BranchEGRUL", SourceDataset.EGRUL, RelationClass.BRANCH,
    ),
}

STRUCTURAL_OKOPF: dict[str, RelationClass] = {
    "30001": RelationClass.REPRESENTATIVE_OFFICE,
    "30002": RelationClass.BRANCH,
    "30003": RelationClass.SEPARATE_SUBDIVISION,
    "30004": RelationClass.SUBDIVISION_OF_SUBDIVISION,
}

KNOWN_REPORT_CHILDREN = {
    "SparkID", "INN", "OGRN", "OKPO", "ShortName", "Status",
    "EGRPOIncluded", "EGRULLikvidation", "OKATO", "OKOPF",
    "AffiliatedCompaniesRosstat", "AffiliatedCompaniesFCSM",
    "AffiliatedCompaniesEGRUL", "CoownersFCSM", "CoownersRosstat",
    "CoownersEGRUL", "Branches", "BranchesRosstat", "BranchesEGRUL",
    "NonprofitOrganizationsRosstat", "EventsList",
}

STRUCTURE_COUNT_FIELDS = {
    "CountCoownerFCSM", "CountCoownerRosstat", "CountCoownerEGRUL",
    "CountBranch", "CountBranchRosstat", "CountBranchEGRUL",
    "CountAffiliatedCompanyFCSM", "CountAffiliatedCompanyRosstat",
    "CountAffiliatedCompanyEGRUL", "NonprofitOrganizationRosstat",
}

COUNT_GROUP_TO_FIELD = {
    "CoownersFCSM": "CountCoownerFCSM",
    "CoownersRosstat": "CountCoownerRosstat",
    "CoownersEGRUL": "CountCoownerEGRUL",
    "Branches": "CountBranch",
    "BranchesRosstat": "CountBranchRosstat",
    "BranchesEGRUL": "CountBranchEGRUL",
    "AffiliatedCompaniesFCSM": "CountAffiliatedCompanyFCSM",
    "AffiliatedCompaniesRosstat": "CountAffiliatedCompanyRosstat",
    "AffiliatedCompaniesEGRUL": "CountAffiliatedCompanyEGRUL",
}


class SparkStructureParseError(ValueError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _s(value: object) -> str:
    return str(value or "").strip()


def normalize_numeric_identifier(
    value: str | None,
    *,
    allowed_lengths: set[int] | None = None,
) -> str | None:
    if value is None:
        return None
    normalized = re.sub(r"\s+", "", value)
    if not normalized or not normalized.isdigit():
        return None
    if allowed_lengths is not None and len(normalized) not in allowed_lengths:
        return None
    return normalized


def normalize_inn(value: str | None) -> str | None:
    return normalize_numeric_identifier(value, allowed_lengths={10, 12})


def normalize_ogrn(value: str | None) -> str | None:
    return normalize_numeric_identifier(value, allowed_lengths={13, 15})


def normalize_kpp(value: str | None) -> str | None:
    return normalize_numeric_identifier(value, allowed_lengths={9})


def normalize_tosp(value: str | None) -> str | None:
    return normalize_numeric_identifier(value)


def normalize_address_key(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = unicodedata.normalize("NFKC", value).strip().lower().replace("ё", "е")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized or None


def canonical_decimal(value: str | None) -> str | None:
    if value is None:
        return None
    raw = value.strip().replace(" ", "").replace(",", ".")
    if not raw:
        return None
    try:
        parsed = Decimal(raw)
    except InvalidOperation:
        return None
    text = format(parsed, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _text(parent: ET.Element, name: str) -> str | None:
    node = parent.find(name)
    if node is None or node.text is None:
        return None
    value = node.text.strip()
    return value or None


def _parse_xml(xml_bytes: bytes) -> ET.Element:
    try:
        return ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise SparkStructureParseError(f"Malformed XML: {exc}") from exc


def _reports(root: ET.Element) -> list[ET.Element]:
    if root.tag != "Response":
        raise SparkStructureParseError(f"Unexpected root tag: {root.tag}")
    reports = root.findall("./Data/Report")
    if not reports:
        raise SparkStructureParseError("Response/Data/Report is missing")
    return reports


def _parent_identity(report: ET.Element, *, extended: bool = False) -> ParentIdentity:
    return ParentIdentity(
        spark_id=_text(report, "SparkID"),
        inn=normalize_inn(_text(report, "INN")),
        ogrn=normalize_ogrn(_text(report, "OGRN")),
        name=_text(report, "ShortNameRus" if extended else "ShortName"),
    )


def _identity_state(
    parent: ParentIdentity,
    node_inn: str | None,
    node_ogrn: str | None,
) -> IdentityState:
    if not parent.inn or not parent.ogrn or not node_inn or not node_ogrn:
        return IdentityState.REVIEW
    if node_inn == parent.inn and node_ogrn == parent.ogrn:
        return IdentityState.SAME
    return IdentityState.DIFFERENT


def _relation_class(
    *,
    base_class: RelationClass,
    okopf_code: str | None,
) -> tuple[RelationClass, str | None]:
    if base_class is not RelationClass.BRANCH:
        return base_class, None
    if okopf_code is None:
        return RelationClass.UNKNOWN, "MISSING_STRUCTURAL_TYPE"
    resolved = STRUCTURAL_OKOPF.get(okopf_code)
    if resolved is None:
        return RelationClass.UNKNOWN, "UNKNOWN_STRUCTURAL_TYPE"
    return resolved, None


def _projection_for_relation(
    *,
    base_class: RelationClass,
    identity: IdentityState,
    relation_class: RelationClass,
    address: str | None,
    type_reason: str | None,
) -> tuple[ProjectionEligibility, str | None]:
    if base_class in {RelationClass.SUBSIDIARY, RelationClass.COOWNER}:
        return ProjectionEligibility.NOT_TARGET_COMPANY_LOCATION, None
    if type_reason is not None:
        return ProjectionEligibility.MANUAL_REVIEW_REQUIRED, type_reason
    if not address:
        return ProjectionEligibility.MANUAL_REVIEW_REQUIRED, "MISSING_ADDRESS"
    if identity is IdentityState.REVIEW:
        return ProjectionEligibility.MANUAL_REVIEW_REQUIRED, "IDENTITY_INCOMPLETE"
    if identity is IdentityState.DIFFERENT:
        return ProjectionEligibility.MANUAL_REVIEW_REQUIRED, "IDENTITY_CONFLICT"
    if relation_class is RelationClass.UNKNOWN:
        return ProjectionEligibility.MANUAL_REVIEW_REQUIRED, "UNKNOWN_STRUCTURAL_TYPE"
    return ProjectionEligibility.AUTO_ELIGIBLE_CANDIDATE, None


def parse_company_structure(
    xml_bytes: bytes,
    artifact: ArtifactMeta,
) -> tuple[list[ParentIdentity], list[StructureObservation], list[Diagnostic]]:
    root = _parse_xml(xml_bytes)
    parents: list[ParentIdentity] = []
    observations: list[StructureObservation] = []
    diagnostics: list[Diagnostic] = []

    for report_index, report in enumerate(_reports(root), start=1):
        parent = _parent_identity(report)
        parents.append(parent)
        if not parent.spark_id:
            diagnostics.append(Diagnostic(
                "MISSING_PARENT_SPARK_ID", "ERROR", artifact.artifact_ref,
                inn=parent.inn,
            ))
        if not parent.inn or not parent.ogrn:
            diagnostics.append(Diagnostic(
                "MISSING_PARENT_IDENTITY", "ERROR", artifact.artifact_ref,
                spark_id=parent.spark_id, inn=parent.inn,
            ))

        for child in list(report):
            if child.tag not in KNOWN_REPORT_CHILDREN and any(
                token in child.tag for token in ("Branch", "Affiliated", "Coowner")
            ):
                diagnostics.append(Diagnostic(
                    "UNKNOWN_RELATION_GROUP", "ERROR", artifact.artifact_ref,
                    spark_id=parent.spark_id, inn=parent.inn, detail=child.tag,
                ))

        for group_name, (expected_tag, dataset, base_class) in RELATION_GROUPS.items():
            container = report.find(group_name)
            if container is None:
                continue
            container_actual_date = container.attrib.get("ActualDate")
            for node_index, node in enumerate(list(container), start=1):
                if node.tag != expected_tag:
                    diagnostics.append(Diagnostic(
                        "UNKNOWN_RELATION_NODE", "ERROR", artifact.artifact_ref,
                        spark_id=parent.spark_id, inn=parent.inn,
                        detail=f"{group_name}/{node.tag}",
                    ))
                    continue

                raw_okopf = node.find("OKOPF")
                okopf_code = None
                okopf_name = None
                if raw_okopf is not None:
                    okopf_code = (
                        raw_okopf.attrib.get("CodeNew")
                        or raw_okopf.attrib.get("Code")
                    )
                    okopf_name = raw_okopf.attrib.get("Name")

                node_inn = normalize_inn(_text(node, "INN"))
                node_ogrn = normalize_ogrn(_text(node, "OGRN"))
                identity = _identity_state(parent, node_inn, node_ogrn)
                relation_class, type_reason = _relation_class(
                    base_class=base_class,
                    okopf_code=okopf_code,
                )
                address = _text(node, "Address")
                eligibility, review_reason = _projection_for_relation(
                    base_class=base_class,
                    identity=identity,
                    relation_class=relation_class,
                    address=address,
                    type_reason=type_reason,
                )
                observation_id = "SSO_" + hashlib.sha256(
                    "|".join([
                        artifact.artifact_ref,
                        str(report_index),
                        parent.spark_id or "",
                        group_name,
                        str(node_index),
                        _text(node, "SparkID") or "",
                    ]).encode("utf-8")
                ).hexdigest()[:24]
                observations.append(StructureObservation(
                    structure_observation_id=observation_id,
                    contract_version=CONTRACT_VERSION,
                    parent_spark_id=parent.spark_id,
                    parent_inn=parent.inn,
                    parent_ogrn=parent.ogrn,
                    parent_name=parent.name,
                    node_spark_id=_text(node, "SparkID"),
                    node_inn=node_inn,
                    node_ogrn=node_ogrn,
                    node_name=_text(node, "Name"),
                    node_full_name=_text(node, "FullName"),
                    source_method=SourceMethod.COMPANY_STRUCTURE.value,
                    source_dataset=dataset.value,
                    source_actual_date=(
                        _text(node, "ActualDate") or container_actual_date
                    ),
                    capture_timestamp=artifact.capture_timestamp,
                    raw_artifact_ref=artifact.artifact_ref,
                    raw_artifact_sha256=artifact.sha256,
                    raw_relation_group=group_name,
                    raw_relation_tag=node.tag,
                    raw_okopf_code=okopf_code,
                    raw_okopf_name=okopf_name,
                    share_part=canonical_decimal(_text(node, "SharePart")),
                    share_part_rur=canonical_decimal(_text(node, "SharePartRUR")),
                    kpp=normalize_kpp(_text(node, "KPP")),
                    tosp=normalize_tosp(_text(node, "TOSP")),
                    open_date=_text(node, "OpenDate"),
                    term_date=_text(node, "TermDate"),
                    registration_date=_text(node, "RegDate"),
                    address_raw=address,
                    normalized_address_key=normalize_address_key(address),
                    same_legal_entity=identity.value,
                    normalized_relation_class=relation_class.value,
                    projection_eligibility=eligibility.value,
                    review_reason=review_reason,
                ))
    return parents, observations, diagnostics


def parse_extended_report(
    xml_bytes: bytes,
    artifact: ArtifactMeta,
) -> tuple[
    list[ParentIdentity],
    list[LegalAddressObservation],
    dict[str, dict[str, int]],
    list[Diagnostic],
]:
    root = _parse_xml(xml_bytes)
    parents: list[ParentIdentity] = []
    legal_addresses: list[LegalAddressObservation] = []
    structure_counts: dict[str, dict[str, int]] = {}
    diagnostics: list[Diagnostic] = []

    for report in _reports(root):
        parent = _parent_identity(report, extended=True)
        parents.append(parent)
        report_actual_date = report.attrib.get("ActualDate")
        key = parent.spark_id or f"INN:{parent.inn or 'UNKNOWN'}"
        if not parent.spark_id:
            diagnostics.append(Diagnostic(
                "MISSING_PARENT_SPARK_ID", "ERROR", artifact.artifact_ref,
                inn=parent.inn,
            ))
        if not parent.inn or not parent.ogrn:
            diagnostics.append(Diagnostic(
                "MISSING_PARENT_IDENTITY", "ERROR", artifact.artifact_ref,
                spark_id=parent.spark_id, inn=parent.inn,
            ))

        legal = report.find("LegalAddresses")
        if legal is not None:
            for node in list(legal):
                if node.tag != "Address":
                    diagnostics.append(Diagnostic(
                        "UNKNOWN_LEGAL_ADDRESS_NODE", "ERROR", artifact.artifact_ref,
                        spark_id=parent.spark_id, inn=parent.inn, detail=node.tag,
                    ))
                    continue
                raw = (
                    node.attrib.get("Address")
                    or (node.text.strip() if node.text else None)
                )
                legal_addresses.append(LegalAddressObservation(
                    parent_spark_id=parent.spark_id,
                    parent_inn=parent.inn,
                    parent_ogrn=parent.ogrn,
                    raw_artifact_ref=artifact.artifact_ref,
                    raw_artifact_sha256=artifact.sha256,
                    source_actual_date=(
                        node.attrib.get("ActualDate") or report_actual_date
                    ),
                    address_raw=raw,
                ))

        info = report.find("StructureInfo")
        counts: dict[str, int] = {}
        if info is not None:
            for child in list(info):
                if child.tag not in STRUCTURE_COUNT_FIELDS:
                    diagnostics.append(Diagnostic(
                        "UNKNOWN_STRUCTURE_COUNT", "WARNING", artifact.artifact_ref,
                        spark_id=parent.spark_id, inn=parent.inn, detail=child.tag,
                    ))
                    continue
                try:
                    counts[child.tag] = int((child.text or "0").strip())
                except ValueError:
                    diagnostics.append(Diagnostic(
                        "INVALID_STRUCTURE_COUNT", "ERROR", artifact.artifact_ref,
                        spark_id=parent.spark_id, inn=parent.inn, detail=child.tag,
                    ))
        structure_counts[key] = counts
    return parents, legal_addresses, structure_counts, diagnostics


def _observation_fallback_key(obs: StructureObservation) -> str:
    material = {
        "parent_inn": obs.parent_inn,
        "raw_relation_group": obs.raw_relation_group,
        "raw_relation_tag": obs.raw_relation_tag,
        "node_inn": obs.node_inn,
        "node_ogrn": obs.node_ogrn,
        "kpp": obs.kpp,
        "tosp": obs.tosp,
        "address": obs.normalized_address_key,
        "artifact": obs.raw_artifact_ref,
    }
    encoded = json.dumps(
        material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "OBS:" + hashlib.sha256(encoded).hexdigest()


def _node_key(obs: StructureObservation) -> str:
    parent = obs.parent_inn or f"SPARK:{obs.parent_spark_id or 'UNKNOWN'}"
    if obs.node_spark_id:
        return f"{parent}|SPARK:{obs.node_spark_id}"
    return f"{parent}|{_observation_fallback_key(obs)}"


def build_normalized_structure_nodes(
    observations: Iterable[StructureObservation],
) -> list[NormalizedStructureNode]:
    groups: dict[str, list[StructureObservation]] = defaultdict(list)
    for obs in observations:
        groups[_node_key(obs)].append(obs)

    out: list[NormalizedStructureNode] = []
    for key in sorted(groups):
        rows = groups[key]
        first = rows[0]
        relation_classes = {r.normalized_relation_class for r in rows}
        addresses = {r.normalized_address_key for r in rows if r.normalized_address_key}
        identity_states = {r.same_legal_entity for r in rows}
        eligibilities = {r.projection_eligibility for r in rows}
        review_reasons = {r.review_reason for r in rows if r.review_reason}
        if len(relation_classes) > 1:
            review_reasons.add("RELATION_CLASS_CONFLICT")
        if len(addresses) > 1:
            review_reasons.add("ADDRESS_CONFLICT")
        if len(identity_states) > 1:
            review_reasons.add("IDENTITY_CONFLICT")
        if len(eligibilities) > 1:
            review_reasons.add("PROJECTION_ELIGIBILITY_CONFLICT")

        provenance = tuple({
            "source_method": r.source_method,
            "source_dataset": r.source_dataset,
            "source_actual_date": r.source_actual_date,
            "raw_relation_group": r.raw_relation_group,
            "raw_relation_tag": r.raw_relation_tag,
            "raw_artifact_ref": r.raw_artifact_ref,
            "raw_artifact_sha256": r.raw_artifact_sha256,
        } for r in sorted(
            rows,
            key=lambda x: (
                x.source_dataset,
                x.raw_relation_group,
                x.raw_artifact_ref,
            ),
        ))
        out.append(NormalizedStructureNode(
            normalized_node_key=key,
            parent_inn=first.parent_inn,
            parent_spark_id=first.parent_spark_id,
            node_spark_id=first.node_spark_id,
            node_inn=first.node_inn,
            node_ogrn=first.node_ogrn,
            normalized_relation_class=(
                first.normalized_relation_class
                if len(relation_classes) == 1 else RelationClass.UNKNOWN.value
            ),
            address_raw=first.address_raw if len(addresses) <= 1 else None,
            normalized_address_key=(
                first.normalized_address_key if len(addresses) <= 1 else None
            ),
            kpp=first.kpp,
            tosp=first.tosp,
            same_legal_entity=(
                first.same_legal_entity
                if len(identity_states) == 1 else IdentityState.REVIEW.value
            ),
            projection_eligibility=(
                first.projection_eligibility
                if len(eligibilities) == 1
                else ProjectionEligibility.MANUAL_REVIEW_REQUIRED.value
            ),
            review_reasons=tuple(sorted(review_reasons)),
            provenance=provenance,
        ))
    return out


def _load_input(input_path: Path) -> tuple[list[tuple[str, bytes]], str]:
    if input_path.is_dir():
        files = [
            (p.relative_to(input_path).as_posix(), p.read_bytes())
            for p in sorted(input_path.rglob("*"))
            if p.is_file()
        ]
        material = "".join(
            f"{name}:{_sha256(data)}\n" for name, data in files
        ).encode("utf-8")
        return files, _sha256(material)
    if zipfile.is_zipfile(input_path):
        blob = input_path.read_bytes()
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            files = [
                (name, zf.read(name))
                for name in sorted(zf.namelist())
                if not name.endswith("/")
            ]
        return files, _sha256(blob)
    raise ValueError("SPARK structure input must be a directory or ZIP archive")


def structure_content_manifest_sha256(input_path: str | Path) -> str:
    """Hash the logical bundle contents independent of folder/ZIP container metadata."""
    files, _ = _load_input(Path(input_path))
    material = "".join(
        f"{name}:{_sha256(data)}\n" for name, data in files
    ).encode("utf-8")
    return _sha256(material)


def _method_hint(name: str, data: bytes) -> str | None:
    if not name.lower().endswith(".xml"):
        return None
    if name.lower().startswith("extendedreport_"):
        return SourceMethod.EXTENDED_REPORT.value
    prefix = data[:3000]
    if (
        b"<LegalAddresses" in prefix
        or b"<ShortNameRus>" in prefix
        or b"<StructureInfo" in data
    ):
        return SourceMethod.EXTENDED_REPORT.value
    if b"<ShortName>" in prefix:
        return SourceMethod.COMPANY_STRUCTURE.value
    return "UNKNOWN"


def _filename_inn(name: str) -> str | None:
    stem = Path(name).stem
    return stem if re.fullmatch(r"\d{10}|\d{12}", stem) else None


def parse_structure_bundle(
    input_path: str | Path,
    *,
    capture_timestamp: str | None = None,
) -> StructureBundleResult:
    input_path = Path(input_path)
    files, input_sha256 = _load_input(input_path)
    manifest: list[dict[str, object]] = []
    observations: list[StructureObservation] = []
    legal_addresses: list[LegalAddressObservation] = []
    diagnostics: list[Diagnostic] = []
    cs_counts: dict[str, Counter[str]] = defaultdict(Counter)
    er_counts: dict[str, dict[str, int]] = {}
    cs_parents: dict[str, list[ParentIdentity]] = defaultdict(list)
    er_parents: dict[str, list[ParentIdentity]] = defaultdict(list)

    lower_names = {name.lower() for name, _ in files}
    has_primary_xsd = any(
        name.endswith("companystructure.xsd")
        or name.endswith("extendedreport.xsd")
        for name in lower_names
    )
    has_common_types_xsd = any(
        name.endswith("commontypes.xsd") for name in lower_names
    )
    if has_primary_xsd and not has_common_types_xsd:
        diagnostics.append(Diagnostic(
            "MISSING_XSD_DEPENDENCY",
            "WARNING",
            None,
            detail=(
                "CommonTypes.xsd is required by the supplied SPARK XSD files; "
                "hard XSD validation is unavailable"
            ),
        ))

    for name, data in files:
        manifest.append({"path": name, "size": len(data), "sha256": _sha256(data)})
        hint = _method_hint(name, data)
        if hint is None:
            continue
        artifact = ArtifactMeta(name, _sha256(data), capture_timestamp)
        try:
            if hint == SourceMethod.COMPANY_STRUCTURE.value:
                parents, rows, diag = parse_company_structure(data, artifact)
                observations.extend(rows)
                diagnostics.extend(diag)
                for parent in parents:
                    key = parent.spark_id or f"INN:{parent.inn or 'UNKNOWN'}"
                    cs_parents[key].append(parent)
                for obs in rows:
                    key = obs.parent_spark_id or f"INN:{obs.parent_inn or 'UNKNOWN'}"
                    cs_counts[key][obs.raw_relation_group] += 1
                file_inn = _filename_inn(name)
                if file_inn:
                    for parent in parents:
                        if parent.inn != file_inn:
                            diagnostics.append(Diagnostic(
                                "REPORT_INN_MISMATCH", "ERROR", name,
                                spark_id=parent.spark_id, inn=parent.inn,
                                detail=f"filename_inn={file_inn}",
                            ))
            elif hint == SourceMethod.EXTENDED_REPORT.value:
                parents, addresses, counts, diag = parse_extended_report(
                    data, artifact,
                )
                legal_addresses.extend(addresses)
                diagnostics.extend(diag)
                for parent in parents:
                    key = parent.spark_id or f"INN:{parent.inn or 'UNKNOWN'}"
                    er_parents[key].append(parent)
                er_counts.update(counts)
            else:
                diagnostics.append(Diagnostic("UNEXPECTED_SCHEMA", "ERROR", name))
        except SparkStructureParseError as exc:
            diagnostics.append(Diagnostic(
                "MALFORMED_OR_UNEXPECTED_XML", "ERROR", name, detail=str(exc),
            ))

    all_keys = sorted(set(cs_parents) | set(er_parents))
    for key in all_keys:
        if key not in cs_parents:
            parent = er_parents[key][0]
            diagnostics.append(Diagnostic(
                "MISSING_METHOD_PAIR_COMPANY_STRUCTURE", "ERROR", None,
                spark_id=parent.spark_id, inn=parent.inn,
            ))
        if key not in er_parents:
            parent = cs_parents[key][0]
            diagnostics.append(Diagnostic(
                "MISSING_METHOD_PAIR_EXTENDED_REPORT", "ERROR", None,
                spark_id=parent.spark_id, inn=parent.inn,
            ))
        if len(cs_parents.get(key, [])) > 1:
            parent = cs_parents[key][0]
            diagnostics.append(Diagnostic(
                "DUPLICATE_COMPANY_STRUCTURE", "ERROR", None,
                spark_id=parent.spark_id, inn=parent.inn,
                detail=str(len(cs_parents[key])),
            ))
        if len(er_parents.get(key, [])) > 1:
            parent = er_parents[key][0]
            diagnostics.append(Diagnostic(
                "DUPLICATE_EXTENDED_REPORT", "ERROR", None,
                spark_id=parent.spark_id, inn=parent.inn,
                detail=str(len(er_parents[key])),
            ))
        if key in cs_parents and key in er_parents:
            left = cs_parents[key][0]
            right = er_parents[key][0]
            if left.inn != right.inn or left.ogrn != right.ogrn:
                diagnostics.append(Diagnostic(
                    "PARENT_MISMATCH", "ERROR", None,
                    spark_id=left.spark_id,
                    inn=left.inn,
                    detail=(
                        f"CS=({left.inn},{left.ogrn}) "
                        f"ER=({right.inn},{right.ogrn})"
                    ),
                ))

    count_diagnostics: list[CountDiagnostic] = []
    for key in sorted(set(cs_counts) & set(er_counts)):
        parent = cs_parents.get(key, [None])[0]
        for group, field in COUNT_GROUP_TO_FIELD.items():
            cs_count = cs_counts[key][group]
            er_count = er_counts[key].get(field, 0)
            if cs_count == er_count:
                continue
            item = CountDiagnostic(
                spark_id=getattr(parent, "spark_id", None),
                inn=getattr(parent, "inn", None),
                metric=group,
                company_structure_count=cs_count,
                extended_report_count=er_count,
                delta=er_count - cs_count,
            )
            count_diagnostics.append(item)
            diagnostics.append(Diagnostic(
                "SOURCE_COUNT_MISMATCH", "WARNING", None,
                spark_id=item.spark_id,
                inn=item.inn,
                detail=f"{group}: CS={cs_count}, ER={er_count}",
            ))

    normalized_nodes = build_normalized_structure_nodes(observations)
    branch_observations = [
        row for row in observations
        if row.raw_relation_group.startswith("Branches")
    ]
    subsidiary_observations = [
        row for row in observations
        if row.normalized_relation_class == RelationClass.SUBSIDIARY.value
    ]
    manual_review = [
        row for row in branch_observations
        if row.projection_eligibility
        == ProjectionEligibility.MANUAL_REVIEW_REQUIRED.value
    ]
    auto_eligible = [
        row for row in branch_observations
        if row.projection_eligibility
        == ProjectionEligibility.AUTO_ELIGIBLE_CANDIDATE.value
    ]
    diagnostics_by_code = Counter(item.code for item in diagnostics)
    metrics: dict[str, object] = {
        "company_structure_reports": sum(len(v) for v in cs_parents.values()),
        "extended_report_reports": sum(len(v) for v in er_parents.values()),
        "paired_company_keys": sum(
            1 for key in all_keys if key in cs_parents and key in er_parents
        ),
        "structure_observations": len(observations),
        "normalized_structure_nodes": len(normalized_nodes),
        "cross_source_nodes_with_multiple_provenance": sum(
            len(row.provenance) > 1 for row in normalized_nodes
        ),
        "branch_observations": len(branch_observations),
        "auto_eligible_operation_observations": len(auto_eligible),
        "manual_review_operation_observations": len(manual_review),
        "subsidiary_observations": len(subsidiary_observations),
        "prevented_subsidiary_leakage": sum(
            row.projection_eligibility
            == ProjectionEligibility.NOT_TARGET_COMPANY_LOCATION.value
            for row in subsidiary_observations
        ),
        "coowner_observations": sum(
            row.normalized_relation_class == RelationClass.COOWNER.value
            for row in observations
        ),
        "count_mismatches": len(count_diagnostics),
        "diagnostics_by_code": dict(sorted(diagnostics_by_code.items())),
        "provenance_complete": all(
            row.raw_artifact_ref and row.raw_artifact_sha256
            for row in observations
        ),
        "xsd_validation_status": (
            "AVAILABLE"
            if has_primary_xsd and has_common_types_xsd
            else (
                "BLOCKED_MISSING_COMMON_TYPES_XSD"
                if has_primary_xsd else "XSD_NOT_SUPPLIED"
            )
        ),
        "legal_address_observations_context_only": len(legal_addresses),
        "legal_address_projection_from_structure_input": 0,
    }
    return StructureBundleResult(
        input_sha256=input_sha256,
        observations=tuple(observations),
        normalized_nodes=tuple(normalized_nodes),
        legal_addresses=tuple(legal_addresses),
        diagnostics=tuple(diagnostics),
        count_diagnostics=tuple(count_diagnostics),
        manifest=tuple(manifest),
        metrics=metrics,
    )


def observation_fingerprint(row: StructureObservation) -> str:
    material = {
        "contract_version": row.contract_version,
        "parent_inn": row.parent_inn,
        "parent_ogrn": row.parent_ogrn,
        "parent_spark_id": row.parent_spark_id,
        "node_spark_id": row.node_spark_id,
        "node_inn": row.node_inn,
        "node_ogrn": row.node_ogrn,
        "node_kpp": row.kpp,
        "node_tosp": row.tosp,
        "relation_group": row.raw_relation_group,
        "relation_class": row.normalized_relation_class,
        "address": row.normalized_address_key,
        "source_dataset": row.source_dataset,
        "source_artifact": row.raw_artifact_ref,
        "source_artifact_sha256": row.raw_artifact_sha256,
    }
    payload = json.dumps(
        material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def canonicalize_structure_input(source: Path, destination: Path) -> Path:
    """Materialize one immutable SPARK structure input artifact.

    ZIP input is copied byte-for-byte. A folder is deterministically packaged
    into a ZIP with sorted paths and fixed metadata so the resulting SHA256 is
    stable for identical contents.
    """
    source = Path(source).resolve()
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_file() and zipfile.is_zipfile(source):
        destination.write_bytes(source.read_bytes())
        return destination
    if not source.is_dir():
        raise ValueError("SPARK structure input must be a ZIP archive or folder")

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(p for p in source.rglob("*") if p.is_file()):
            relative = path.relative_to(source).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            zf.writestr(info, path.read_bytes())
    return destination


def write_jsonl(path: Path, rows: Iterable[object]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(asdict(row), ensure_ascii=False, sort_keys=True)
                + "\n"
            )
