# User-supplied SPARK evidence (English edition)

SPARK is **not** a live provider API in this workflow. The repeatable `--spark` argument accepts ZIP deliveries of `CompanyStructure` / `ExtendedReport` XML. Each delivery is registered as a whole with an immutable SHA256 and raw artifact ID. Inventory/XML audit runs separately for each delivery, followed by normalized **exact-INN** matching to the cohort.

A company missing from a delivery has no evidence from that delivery; this is not data loss from other sources. An existing malformed ZIP blocks its own delivery, not DaData or RFSD. The same filename with different hashes never overwrites a previous version. An identical hash does not duplicate semantic observations. Original XML bytes, dates and lineage are retained.

Native normalizers and completion policy handle the combined set of typed observations. Conflicts are not hidden by a last-value-wins heuristic.

- `LegalAddress` → `REGISTRATION` only.
- Qualifying branch/separate subdivision evidence → candidate `OPERATION` role.
- Subsidiary/co-owner evidence does **not** automatically become parent `OPERATION` evidence.
- `HEADQUARTERS` remains `UNKNOWN` without explicit qualifying source capability.
- `UNKNOWN` is **not** `FALSE`.

Native evidence types and provenance pointers remain available for subsequent resolution. SPARK finance/staff source semantics are not approved merely because XML parsing succeeds.
