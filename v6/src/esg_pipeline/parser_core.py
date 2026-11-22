from __future__ import annotations

"""Phase 01 parser.

This module intentionally preserves the proven v5.5 parsing/repair behaviour,
while changing the *state model* around it:

* every source record gets a source_record_id that depends only on the immutable
  raw artifact hash + logical row number;
* legacy_record_id is also emitted for regression/backward comparison;
* parser outputs are partitioned into PASS / REVIEW / FAIL instead of treating
  review as ordinary clean data;
* raw_line and parse diagnostics are retained for No Data Loss.

No external API calls are made here.
"""

import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

import chardet

try:
    import clevercsv  # type: ignore
except Exception:  # optional, exact v5.5 compatibility path
    clevercsv = None

EXPECTED_COLUMNS = [
    "Sector",
    "Industry",
    "Subindustry",
    "CompanyName",
    "CompanyNameOfficial",
    "INN",
    "RegionRegistration",
    "RegionHeadOffice",
    "RegionOperation",
    "Description",
    "URL",
    "Source",
]
EXPECTED_NCOLS = len(EXPECTED_COLUMNS)
INN_RE = re.compile(r"(?<!\d)(\d{10}|\d{12})(?!\d)")
URL_RE = re.compile(r"(?:https?://|www\.|[a-zA-Z0-9-]+\.(?:ru|рф|com|org|net|su|by|kz|io))(?:[^\s,;]*)", re.I)

OUTPUT_METADATA_COLUMNS = [
    "source_record_id",
    "legacy_record_id",
    "source_artifact_sha256",
    "source_file",
    "source_row_no",
    "physical_line",
    "parse_status",
    "processing_outcome",
    "parse_reason",
    "raw_line",
]


@dataclass(frozen=True)
class ParsedDataset:
    pass_rows: list[dict[str, str]]
    review_rows: list[dict[str, str]]
    fail_rows: list[dict[str, str]]
    audit_rows: list[dict[str, str]]
    encoding: str
    delimiter: str
    logical_records_total: int
    header_records: int

    @property
    def data_records_total(self) -> int:
        return len(self.pass_rows) + len(self.review_rows) + len(self.fail_rows)


def detect_encoding(path: str | Path, sample_size: int = 256_000) -> str:
    path = Path(path)
    raw = path.read_bytes()[:sample_size]
    result = chardet.detect(raw) or {}
    enc = result.get("encoding") or "utf-8-sig"
    if enc.lower().replace("_", "-") in {"ascii", "utf-8"}:
        return "utf-8-sig"
    return enc


def _read_text_sample(path: Path, encoding: str, sample_size: int = 128_000) -> str:
    with path.open("r", encoding=encoding, errors="replace", newline="") as f:
        return f.read(sample_size)


def detect_delimiter(path: str | Path, encoding: Optional[str] = None) -> str:
    path = Path(path)
    encoding = encoding or detect_encoding(path)
    sample = _read_text_sample(path, encoding)
    if clevercsv is not None:
        try:
            dialect = clevercsv.Sniffer().sniff(sample)
            if dialect and dialect.delimiter:
                return dialect.delimiter
        except Exception:
            pass
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=[",", ";", "\t", "|"])
        if dialect.delimiter:
            return dialect.delimiter
    except Exception:
        pass

    candidates = [",", ";", "\t", "|"]
    lines = [ln for ln in sample.splitlines()[:50] if ln.strip()]
    scores: dict[str, float] = {}
    for delim in candidates:
        counts = [len(split_quoted_aware(ln, delim)) for ln in lines]
        if not counts:
            scores[delim] = 0
            continue
        near_expected = sum(1 for c in counts if 2 <= c <= EXPECTED_NCOLS + 10)
        variance_penalty = max(counts) - min(counts) if len(counts) > 1 else 0
        scores[delim] = near_expected * 10 - variance_penalty + sum(counts) / max(len(counts), 1)
    return max(scores, key=scores.get) if scores else ","


def strip_bom(value: str) -> str:
    return value.lstrip("\ufeff")


def sanitize_raw_record(text: str) -> str:
    # Exact low-risk behaviour preserved from v5.5.
    text = text.replace("\x00", "")
    text = text.replace("[https://", "https://").replace("[http://", "http://")
    text = re.sub(r"(https?://[^\s\]]+)\]", r"\1", text)
    return text


def count_unescaped_quotes(text: str) -> int:
    count = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == '"':
            if i + 1 < len(text) and text[i + 1] == '"':
                i += 2
                continue
            count += 1
        i += 1
    return count


def split_quoted_aware(text: str, delimiter: str = ",") -> list[str]:
    fields: list[str] = []
    buf: list[str] = []
    in_quotes = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if in_quotes and i + 1 < len(text) and text[i + 1] == '"':
                buf.append('"')
                i += 2
                continue
            in_quotes = not in_quotes
            buf.append(ch)
        elif ch == delimiter and not in_quotes:
            fields.append("".join(buf).strip().strip("\r\n"))
            buf = []
        else:
            buf.append(ch)
        i += 1
    fields.append("".join(buf).strip().strip("\r\n"))
    return fields


def _clean_field(value: object) -> str:
    text = "" if value is None else str(value)
    text = strip_bom(text).strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    return text.strip()


def _parse_with_csv_reader(text: str, delimiter: str, escapechar: Optional[str] = None) -> Optional[list[str]]:
    try:
        reader = csv.reader(
            [text], delimiter=delimiter, quotechar='"', doublequote=True,
            escapechar=escapechar, strict=False,
        )
        row = next(reader)
        return [_clean_field(x) for x in row]
    except Exception:
        return None


def _reconstruct_tail_after_inn(before_inn: list[str], inn: str, after_inn: list[str], delimiter: str) -> list[str]:
    if len(before_inn) == 5:
        prefix = before_inn
    elif len(before_inn) > 5:
        prefix = before_inn[:4] + [delimiter.join(before_inn[4:])]
    else:
        prefix = [""] * (5 - len(before_inn)) + before_inn

    if len(after_inn) == 6:
        suffix = after_inn
    elif len(after_inn) > 6:
        fixed = after_inn[:3]
        tail = after_inn[3:]
        url_idx = next((i for i, v in enumerate(tail) if URL_RE.search(v or "")), None)
        if url_idx is not None:
            description = delimiter.join(tail[:url_idx]).strip()
            url = tail[url_idx].strip()
            source = delimiter.join(tail[url_idx + 1:]).strip()
            suffix = fixed + [description, url, source]
        else:
            description = delimiter.join(tail[:-2]).strip() if len(tail) >= 2 else delimiter.join(tail).strip()
            url = tail[-2].strip() if len(tail) >= 2 else ""
            source = tail[-1].strip() if len(tail) >= 1 else ""
            suffix = fixed + [description, url, source]
    else:
        suffix = after_inn + [""] * (6 - len(after_inn))

    return [_clean_field(x) for x in (prefix + [inn] + suffix)]


def repair_fields(fields: list[str], delimiter: str = ",") -> tuple[Optional[list[str]], str]:
    fields = [_clean_field(f) for f in fields]
    if len(fields) == EXPECTED_NCOLS:
        return fields, "parsed_exactly"

    inn_idx = None
    inn_value = ""
    for i, field in enumerate(fields):
        m = INN_RE.search(field or "")
        if m:
            inn_idx = i
            inn_value = m.group(1)
            break
    if inn_idx is not None:
        before_inn = fields[:inn_idx]
        after_inn = fields[inn_idx + 1:]
        repaired = _reconstruct_tail_after_inn(before_inn, inn_value, after_inn, delimiter)
        if len(repaired) == EXPECTED_NCOLS:
            review_suffix = "_needs_review" if (len(fields) != EXPECTED_NCOLS or len(before_inn) < 5 or len(after_inn) < 6) else ""
            return repaired, f"repaired_by_inn_anchor{review_suffix}_original_cols={len(fields)}"

    if len(fields) > EXPECTED_NCOLS:
        repaired = fields[:EXPECTED_NCOLS - 1] + [delimiter.join(fields[EXPECTED_NCOLS - 1:])]
        return [_clean_field(x) for x in repaired], f"merged_excess_into_source_original_cols={len(fields)}"

    if len(fields) < EXPECTED_NCOLS:
        repaired = fields + [""] * (EXPECTED_NCOLS - len(fields))
        return [_clean_field(x) for x in repaired], f"padded_missing_fields_original_cols={len(fields)}"

    return None, f"unrepairable_original_cols={len(fields)}"


def parse_record(text: str, delimiter: str = ",") -> tuple[Optional[list[str]], str]:
    raw = sanitize_raw_record(text)
    attempts: list[tuple[str, Optional[list[str]]]] = [
        ("csv_reader", _parse_with_csv_reader(raw, delimiter, escapechar=None)),
        ("csv_reader_escape", _parse_with_csv_reader(raw, delimiter, escapechar="\\")),
        ("quoted_aware_split", split_quoted_aware(raw, delimiter)),
    ]
    seen: set[tuple[str, ...]] = set()
    reasons: list[str] = []
    for method, fields in attempts:
        if fields is None:
            reasons.append(f"{method}:failed")
            continue
        key = tuple(fields)
        if key in seen:
            continue
        seen.add(key)
        repaired, reason = repair_fields(fields, delimiter)
        reasons.append(f"{method}:{reason}")
        if repaired is not None and len(repaired) == EXPECTED_NCOLS:
            return repaired, f"{method}:{reason}"
    return None, ";".join(reasons) or "no_parser_succeeded"


def iter_logical_records(path: str | Path, encoding: str, delimiter: str = ",", expected_cols: int = EXPECTED_NCOLS, max_record_lines: int = 10) -> Iterator[tuple[int, int, str]]:
    path = Path(path)
    record_no = 0
    buffer: list[str] = []
    first_line_no = 1
    with path.open("r", encoding=encoding, errors="replace", newline="") as f:
        for line_no, line in enumerate(f, start=1):
            if not buffer:
                first_line_no = line_no
            buffer.append(line)
            text = "".join(buffer)
            delim_count = text.count(delimiter)
            quotes_even = (count_unescaped_quotes(text) % 2 == 0)
            physical_lines = len(buffer)
            enough_separators = delim_count >= expected_cols - 1
            if quotes_even or enough_separators or physical_lines >= max_record_lines:
                if text.strip():
                    record_no += 1
                    yield record_no, first_line_no, text
                buffer = []
    if buffer and "".join(buffer).strip():
        record_no += 1
        yield record_no, first_line_no, "".join(buffer)


def _looks_like_header(row: list[str]) -> bool:
    normalized = [re.sub(r"\s+", "", x).lower() for x in row]
    expected = [x.lower() for x in EXPECTED_COLUMNS]
    hits = sum(1 for x, y in zip(normalized, expected) if x == y.lower())
    return hits >= max(5, EXPECTED_NCOLS // 2)


def normalize_inn(value: object) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _norm_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def make_legacy_record_id(source_file: object, source_row_no: object, inn: object, sector: object, industry: object, subindustry: object) -> str:
    parts = [source_file, source_row_no, normalize_inn(inn), sector, industry, subindustry]
    payload = "|".join(_norm_text(p) for p in parts)
    return hashlib.sha1(payload.encode("utf-8", "replace")).hexdigest()[:20]


def make_source_record_id(source_artifact_sha256: str, logical_record_no: int) -> str:
    payload = f"SOURCE_RECORD_V1|{source_artifact_sha256.lower()}|{logical_record_no}"
    return "SR_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def parse_file(path: Path, source_artifact_sha256: str, *, delimiter: str | None = None, encoding: str | None = None) -> ParsedDataset:
    path = Path(path)
    encoding = encoding or detect_encoding(path)
    delimiter = delimiter or detect_delimiter(path, encoding)

    pass_rows: list[dict[str, str]] = []
    review_rows: list[dict[str, str]] = []
    fail_rows: list[dict[str, str]] = []
    audit_rows: list[dict[str, str]] = []
    header_records = 0
    logical_total = 0
    header_seen = False

    for record_no, physical_line, raw_record in iter_logical_records(path, encoding, delimiter):
        logical_total += 1
        parsed, reason = parse_record(raw_record, delimiter)
        if parsed is not None and not header_seen and _looks_like_header(parsed):
            header_seen = True
            header_records += 1
            audit_rows.append({
                "source_row_no": str(record_no),
                "physical_line": str(physical_line),
                "processing_outcome": "HEADER",
                "parse_status": "header",
                "parse_reason": reason,
                "source_record_id": "",
                "legacy_record_id": "",
            })
            continue

        if parsed is not None:
            base = {col: _clean_field(parsed[i]) for i, col in enumerate(EXPECTED_COLUMNS)}
            parse_status = "clean_exact" if "parsed_exactly" in reason else "clean_repaired"
            if "padded_missing_fields" in reason or "needs_review" in reason:
                parse_status = "clean_repaired_needs_review"
            outcome = "REVIEW" if parse_status == "clean_repaired_needs_review" else "PASS"
        else:
            partial = split_quoted_aware(sanitize_raw_record(raw_record), delimiter)
            partial = (partial + [""] * EXPECTED_NCOLS)[:EXPECTED_NCOLS]
            base = {col: _clean_field(partial[i]) for i, col in enumerate(EXPECTED_COLUMNS)}
            parse_status = "dirty"
            outcome = "FAIL"

        source_record_id = make_source_record_id(source_artifact_sha256, record_no)
        legacy_record_id = make_legacy_record_id(
            path.name, record_no, base.get("INN"), base.get("Sector"),
            base.get("Industry"), base.get("Subindustry"),
        )
        row = dict(base)
        row.update({
            "source_record_id": source_record_id,
            "legacy_record_id": legacy_record_id,
            "source_artifact_sha256": source_artifact_sha256,
            "source_file": path.name,
            "source_row_no": str(record_no),
            "physical_line": str(physical_line),
            "parse_status": parse_status,
            "processing_outcome": outcome,
            "parse_reason": reason,
            "raw_line": raw_record.rstrip("\r\n"),
        })
        if outcome == "PASS":
            pass_rows.append(row)
        elif outcome == "REVIEW":
            review_rows.append(row)
        else:
            fail_rows.append(row)

        audit_rows.append({
            "source_row_no": str(record_no),
            "physical_line": str(physical_line),
            "processing_outcome": outcome,
            "parse_status": parse_status,
            "parse_reason": reason,
            "source_record_id": source_record_id,
            "legacy_record_id": legacy_record_id,
        })

    return ParsedDataset(
        pass_rows=pass_rows,
        review_rows=review_rows,
        fail_rows=fail_rows,
        audit_rows=audit_rows,
        encoding=encoding,
        delimiter=delimiter,
        logical_records_total=logical_total,
        header_records=header_records,
    )


def write_rows(path: Path, rows: list[dict[str, str]], *, fieldnames: list[str] | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = EXPECTED_COLUMNS + OUTPUT_METADATA_COLUMNS
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
