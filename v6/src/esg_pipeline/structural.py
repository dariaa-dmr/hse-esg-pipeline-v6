from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from urllib.parse import urlparse

from .parser_core import EXPECTED_COLUMNS, OUTPUT_METADATA_COLUMNS

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
INN_RE = re.compile(r"^(?:\d{10}|\d{12})$")
MARKDOWN_OR_CSV_CONTAMINATION_RE = re.compile(
    r"(?:\]\(https?://|https?://[^\s)]*%22(?:%2C|,)%22|%22(?:%2C|,)%22)", re.I
)

SEVERITY_RANK = {"INFO": 0, "WARNING": 1, "REVIEW": 2, "FAIL": 3}

ASSESSMENT_EXTRA_COLUMNS = [
    "structural_outcome_shadow",
    "structural_findings_count",
    "structural_fail_count",
    "structural_review_count",
    "structural_warning_count",
    "structural_rule_ids",
]

FINDING_COLUMNS = [
    "source_record_id",
    "source_file",
    "source_row_no",
    "parser_outcome",
    "structural_outcome_shadow",
    "rule_id",
    "severity",
    "field",
    "observed_value",
    "message",
]


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    field: str
    observed_value: str
    message: str

    def __post_init__(self):
        if self.severity not in SEVERITY_RANK:
            raise ValueError(f"unsupported severity: {self.severity}")


@dataclass(frozen=True)
class StructuralAssessment:
    row: dict[str, str]
    parser_outcome: str
    shadow_outcome: str
    findings: tuple[Finding, ...]

    def output_row(self) -> dict[str, str]:
        counts = {s: 0 for s in SEVERITY_RANK}
        for f in self.findings:
            counts[f.severity] += 1
        out = dict(self.row)
        out.update({
            "structural_outcome_shadow": self.shadow_outcome,
            "structural_findings_count": str(len(self.findings)),
            "structural_fail_count": str(counts["FAIL"]),
            "structural_review_count": str(counts["REVIEW"]),
            "structural_warning_count": str(counts["WARNING"]),
            "structural_rule_ids": "|".join(f.rule_id for f in self.findings),
        })
        return out


def load_policy(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _text(row: dict[str, str], key: str) -> str:
    return str(row.get(key, "") or "").strip()


def _positive_int(value: str) -> bool:
    try:
        return int(str(value).strip()) >= 1
    except Exception:
        return False


def _url_is_lexically_valid(value: str, allowed_schemes: set[str]) -> bool:
    value = value.strip()
    if not value:
        return True
    if any(ch.isspace() for ch in value):
        return False
    if any(ch in value for ch in "[]<>{}\""):
        return False
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    return parsed.scheme.lower() in allowed_schemes and bool(parsed.netloc)


def _add(findings: list[Finding], rule_id: str, severity: str, field: str, observed: str, message: str) -> None:
    findings.append(Finding(rule_id, severity, field, observed, message))


def assess_record(row: dict[str, str], policy: dict) -> StructuralAssessment:
    findings: list[Finding] = []
    parser_outcome = _text(row, "processing_outcome") or "UNKNOWN"
    rules = policy.get("rules", {})

    # Parser FAIL remains FAIL in shadow assessment. This is not a new gate; it mirrors upstream state.
    if parser_outcome == "FAIL":
        _add(findings, "UPSTREAM_PARSER_FAIL", "FAIL", "processing_outcome", parser_outcome,
             "Record is already FAIL at the parser stage; structural validation cannot promote it.")

    lineage = rules.get("lineage", {})
    source_record_id = _text(row, "source_record_id")
    if lineage.get("source_record_id_required", True) and not source_record_id:
        _add(findings, "LINEAGE_SOURCE_RECORD_ID_MISSING", "FAIL", "source_record_id", "", "source_record_id is required for traceability.")

    source_hash = _text(row, "source_artifact_sha256")
    if lineage.get("source_artifact_sha256_required", True) and not HEX64_RE.fullmatch(source_hash):
        _add(findings, "LINEAGE_SOURCE_HASH_INVALID", "FAIL", "source_artifact_sha256", source_hash, "Expected a 64-character SHA256 linking the record to immutable raw input.")

    source_row_no = _text(row, "source_row_no")
    if lineage.get("source_row_no_required", True) and not _positive_int(source_row_no):
        _add(findings, "LINEAGE_SOURCE_ROW_INVALID", "FAIL", "source_row_no", source_row_no, "source_row_no must be a positive integer.")

    physical_line = _text(row, "physical_line")
    if lineage.get("physical_line_required", True) and not _positive_int(physical_line):
        _add(findings, "LINEAGE_PHYSICAL_LINE_INVALID", "REVIEW", "physical_line", physical_line, "physical_line should be a positive integer for forensic traceability.")

    raw_line = str(row.get("raw_line", "") or "")
    if lineage.get("raw_line_required", True) and not raw_line:
        _add(findings, "LINEAGE_RAW_LINE_MISSING", "REVIEW", "raw_line", "", "Raw source record should be retained for No Data Loss.")

    inn_rule = rules.get("inn", {})
    inn = _text(row, "INN")
    if not inn:
        _add(findings, "INN_MISSING", inn_rule.get("invalid_severity", "FAIL"), "INN", "", "INN is required for the current company collection contract.")
    elif not INN_RE.fullmatch(inn):
        _add(findings, "INN_INVALID_LEXICAL_FORM", inn_rule.get("invalid_severity", "FAIL"), "INN", inn, "INN must contain exactly 10 or 12 digits; no numeric coercion is allowed.")

    names_rule = rules.get("names", {})
    company_name = _text(row, "CompanyName")
    official_name = _text(row, "CompanyNameOfficial")
    if not company_name and not official_name:
        _add(findings, "COMPANY_NAMES_BOTH_MISSING", names_rule.get("missing_both_severity", "FAIL"), "CompanyName|CompanyNameOfficial", "", "At least one company name is required.")
    elif not company_name:
        _add(findings, "COMPANY_NAME_MISSING", names_rule.get("missing_one_severity", "WARNING"), "CompanyName", "", "CompanyName is empty; CompanyNameOfficial is available, so this is not identity-blocking.")
    elif not official_name:
        _add(findings, "COMPANY_NAME_OFFICIAL_MISSING", names_rule.get("missing_one_severity", "WARNING"), "CompanyNameOfficial", "", "CompanyNameOfficial is empty; CompanyName is available, so this is not identity-blocking.")

    taxonomy_rule = rules.get("taxonomy", {})
    for field in taxonomy_rule.get("required_fields", ["Sector", "Industry", "Subindustry"]):
        if not _text(row, field):
            _add(findings, f"TAXONOMY_{field.upper()}_MISSING", taxonomy_rule.get("missing_severity", "REVIEW"), field, "", f"{field} is empty; canonical hierarchy validation is deferred to Phase 03.")

    reg_rule = rules.get("region_registration", {})
    if reg_rule.get("required_for_collection_contract", True) and not _text(row, "RegionRegistration"):
        _add(findings, "REGION_REGISTRATION_MISSING", reg_rule.get("missing_severity", "REVIEW"), "RegionRegistration", "", "RegionRegistration is required by the current collection contract; do not infer it from INN in this stage.")

    source_rule = rules.get("source", {})
    source = _text(row, "Source")
    if source_rule.get("required", True) and not source:
        _add(findings, "SOURCE_MISSING", source_rule.get("missing_severity", "REVIEW"), "Source", "", "Source field is required for provenance.")
    if source and MARKDOWN_OR_CSV_CONTAMINATION_RE.search(source):
        _add(findings, "SOURCE_POSSIBLE_MARKDOWN_CSV_CONTAMINATION", "REVIEW", "Source", source,
             "Source contains a high-confidence markdown/CSV spill pattern; review the original raw_line before using it as provenance.")

    desc_rule = rules.get("description", {})
    if not _text(row, "Description"):
        _add(findings, "DESCRIPTION_MISSING", desc_rule.get("missing_severity", "WARNING"), "Description", "", "Description is empty. This is not identity-blocking and later descriptions must remain derived output.")

    url_rule = rules.get("url", {})
    url = _text(row, "URL")
    if url and not _url_is_lexically_valid(url, set(url_rule.get("allowed_schemes", ["http", "https"]))):
        _add(findings, "URL_MALFORMED", url_rule.get("malformed_severity", "REVIEW"), "URL", url, "Non-empty URL is not a lexically valid absolute HTTP(S) URL.")

    # RegionHeadOffice and RegionOperation deliberately have no missing-value rule.
    # Empty means UNKNOWN, not a structural defect and never implies registration.

    highest = max((SEVERITY_RANK[f.severity] for f in findings), default=0)
    if parser_outcome == "FAIL" or highest >= SEVERITY_RANK["FAIL"]:
        shadow_outcome = "FAIL"
    elif parser_outcome == "REVIEW" or highest >= SEVERITY_RANK["REVIEW"]:
        shadow_outcome = "REVIEW"
    else:
        shadow_outcome = "PASS"
    return StructuralAssessment(row=dict(row), parser_outcome=parser_outcome, shadow_outcome=shadow_outcome, findings=tuple(findings))


def read_rows(path: Path) -> list[dict[str, str]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def assess_rows(rows: list[dict[str, str]], policy: dict) -> list[StructuralAssessment]:
    return [assess_record(row, policy) for row in rows]


def assessment_fieldnames() -> list[str]:
    return EXPECTED_COLUMNS + OUTPUT_METADATA_COLUMNS + ASSESSMENT_EXTRA_COLUMNS


def write_assessments(path: Path, assessments: list[StructuralAssessment]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=assessment_fieldnames(), extrasaction="ignore")
        w.writeheader()
        w.writerows(a.output_row() for a in assessments)
    tmp.replace(path)


def write_findings(path: Path, assessments: list[StructuralAssessment]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    for a in assessments:
        for f in a.findings:
            rows.append({
                "source_record_id": _text(a.row, "source_record_id"),
                "source_file": _text(a.row, "source_file"),
                "source_row_no": _text(a.row, "source_row_no"),
                "parser_outcome": a.parser_outcome,
                "structural_outcome_shadow": a.shadow_outcome,
                **asdict(f),
            })
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FINDING_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    return len(rows)


def summarize(assessments: list[StructuralAssessment], policy: dict) -> dict:
    outcomes = {"PASS": 0, "REVIEW": 0, "FAIL": 0}
    severities = {s: 0 for s in SEVERITY_RANK}
    rules: dict[str, int] = {}
    parser = {"PASS": 0, "REVIEW": 0, "FAIL": 0, "UNKNOWN": 0}
    for a in assessments:
        outcomes[a.shadow_outcome] = outcomes.get(a.shadow_outcome, 0) + 1
        parser[a.parser_outcome if a.parser_outcome in parser else "UNKNOWN"] += 1
        for f in a.findings:
            severities[f.severity] += 1
            rules[f.rule_id] = rules.get(f.rule_id, 0) + 1
    changed = sum(1 for a in assessments if a.parser_outcome in {"PASS", "REVIEW", "FAIL"} and a.parser_outcome != a.shadow_outcome)
    return {
        "policy_id": policy.get("policy_id"),
        "mode": policy.get("mode", "shadow"),
        "gating": bool(policy.get("gating", False)),
        "records": len(assessments),
        "parser_outcomes": parser,
        "shadow_outcomes": outcomes,
        "records_with_shadow_outcome_change": changed,
        "finding_severities": severities,
        "finding_rules": dict(sorted(rules.items())),
    }


def assess_source_header(path: Path) -> dict:
    """Inspect the first logical source record without modifying the file.

    This is a dataset-level shadow diagnostic. It deliberately does not gate
    Phase02 because historical sources may need explicit mapping/migration later.
    """
    from .parser_core import detect_encoding, detect_delimiter, iter_logical_records, parse_record

    path = Path(path)
    encoding = detect_encoding(path)
    delimiter = detect_delimiter(path, encoding)
    first = next(iter(iter_logical_records(path, encoding, delimiter)), None)
    if first is None:
        return {
            "status": "EMPTY_FILE",
            "shadow_severity": "REVIEW",
            "encoding": encoding,
            "delimiter": delimiter,
            "observed": [],
            "expected": EXPECTED_COLUMNS,
        }
    record_no, physical_line, raw = first
    parsed, reason = parse_record(raw, delimiter)
    observed = [str(x or '').strip().lstrip('\ufeff') for x in (parsed or [])]
    exact = observed == EXPECTED_COLUMNS
    normalized = {re.sub(r"\s+", "", x).lower() for x in observed}
    expected_norm = {x.lower() for x in EXPECTED_COLUMNS}
    overlap = len(normalized & expected_norm)
    if exact:
        status = "EXACT"
        severity = "INFO"
    elif overlap >= max(5, len(EXPECTED_COLUMNS)//2):
        status = "HEADER_LIKE_NON_EXACT"
        severity = "REVIEW"
    else:
        status = "MISSING_OR_UNRECOGNIZED"
        severity = "REVIEW"
    return {
        "status": status,
        "shadow_severity": severity,
        "encoding": encoding,
        "delimiter": delimiter,
        "record_no": record_no,
        "physical_line": physical_line,
        "parse_reason": reason,
        "observed": observed,
        "expected": EXPECTED_COLUMNS,
        "expected_name_overlap": overlap,
    }
