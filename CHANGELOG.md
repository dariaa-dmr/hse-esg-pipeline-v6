## 2026-10-10 — Description Authorization Policy v1

Отдельный deterministic authorization в существующем Description builder; input/prompt/validator v2, per-fact provenance и reason codes, строгая проверка unsupported claims. 50 новых tests; 351 passed, 11 subtests passed. Yandex transport и upstream policies неизменны.

# Changelog

## Phase 11 v0.11.0 — GEO approval policy + approved facts shadow

- Added versioned `GEO_SOURCE_REGISTRY_V1` with extensible VERIFIED/UNVERIFIED trust tiers and role capabilities.
- Added `GEO_APPROVAL_POLICY_V1`: one active verified role-capable source is sufficient for approval; a second verified source is corroboration, not a requirement.
- Added explicit REGISTRATION / HEADQUARTERS / OPERATION approval semantics.
- Added multiple approved OPERATION locations as independent facts.
- Added region-precision approval when verified registration providers agree on region but disagree on legal-address text.
- Added conservative temporal freshness support using explicit effective/update/publication dates; tied or missing dates do not auto-select a singular fact.
- Added `geo_approval_decisions.csv`, `geo_approved_fact_snapshot.csv`, `geo_approval_review_queue.csv`, `geo_approval_findings.csv`, source-registry snapshot and policy snapshot.
- Added 10 Phase11 unit/E2E tests, 22 Quality Gates per calibration run, schema validation, SQLite checks and release-level artifact verification.
- Added historical 173 derived expectation: 141 registration candidates expected approved from verified evidence, 32 source-only registration targets remain manual verification, HQ/operation remain UNKNOWN. No fresh historical rerun is claimed because the raw Phase10 verified snapshot is unavailable.
- No final/PROD fact writes, Budibase writes, routing changes, network calls, description inputs, SOURCE_RECORD promotions, UNKNOWN filling or automatic verified-conflict resolution.

## Phase 10 v0.10.0 — SPARK verified GEO evidence completion shadow

- Added offline SPARK legal-address evidence ingestion with exact INN matching and immutable provenance.
- Anchored `SparkRegion/SparkCity/SparkAddress/SparkLatitude/SparkLongitude/SparkRegionCode` to the frozen legacy `LegalAddresses/Address` extraction contract.
- SPARK legal-address evidence can support REGISTRATION only; HQ/OPERATION promotion is forbidden.
- Added verified-provider reconciliation: SPARK-only completion, Dadata+SPARK agreement, same-region/address-review reduction, and true Dadata-vs-SPARK region conflict.
- Added six Phase10 output artifacts, policy, schemas, CLI commands, 14 unit/E2E tests, real `3.csv` calibration and synthetic verified-provider calibration.
- Recovered the exact historical 173-row source and identified 32 registration roles lacking Dadata evidence. No historical SPARK closures are claimed because raw SPARK GEO rows for those targets were not available.
- Added 25 Phase10 Quality Gates proving upstream immutability, exact INN matching, registration-only SPARK semantics, conflict non-selection, candidate-only outputs, and zero downstream writes/calls.
- No approved/final GEO facts, description inputs, external calls, routing changes or Budibase writes were introduced.

## Phase 09 v0.9.2 — verified source priority

- Added trusted provider tier: `DADATA`, `SPARK`.
- Classified `SOURCE_RECORD` as unverified provenance.
- Unverified-only facts now require `MANUAL_VERIFICATION_REQUIRED`.
- Source-vs-Dadata conflicts now use `VERIFIED_SOURCE_PREFERRED` and retain Dadata.
- Dadata-vs-SPARK disagreement remains `MANUAL_ADJUDICATION_REQUIRED`.
- Frozen historical 173 recalibrated to 122 verified, 19 verified-source-preferred, 32 manual verification, 346 unknown.
- No approved/final GEO writes, external calls, routing changes or Budibase writes.

## Phase 09 v0.9.1 — compliance correction

- Corrected `NEXT_PHASE_SPEC.md` and `PACKAGE_LINEAGE.md` so Phase09 is the current package, not the future phase.
- Added Phase09 entries `SC-015`–`SC-018` to the semantic change register.
- Added explicit policy boundary: candidate/unapproved GEO cannot be consumed by descriptions.
- Added `description_requires_approved_geo = true` and disabled approved-GEO/description-output surfaces in Phase09.
- Added `UNAPPROVED_GEO_NOT_EXPOSED_TO_DESCRIPTION` Quality Gate.
- Added two unit tests for description-boundary PASS and policy hard-stop behavior.
- No GEO gate mapping, historical conflict result, candidate snapshot semantics, or manual adjudication state was changed.
- All 19 historical registration conflicts remain blocked with zero auto-resolution.

## Phase 09 — GEO Candidate Gate / Adjudication Shadow

- Added mechanical gate mapping from Phase08 `RESOLVED / UNKNOWN / REVIEW / CONFLICT`.
- Added `AUTO_ELIGIBLE_CANDIDATE / PRESERVE_UNKNOWN / MANUAL_REVIEW_REQUIRED / MANUAL_ADJUDICATION_REQUIRED`.
- Added a shadow `geo_candidate_snapshot.csv` containing only Phase08-resolved fact candidates.
- Added manual adjudication queue and blank decision template.
- Added validator for future human decisions; validator never applies decisions.
- Preserved multiple OPERATION candidates without collapsing them.
- Blocked all REVIEW and CONFLICT candidates from automatic snapshot promotion.
- Frozen historical regression preserves all 19 registration conflicts as manual adjudication items with zero auto-resolution.
- Added Phase09 policy, schemas, tests, CLI commands, user/synthetic calibration and historical gate regression.
- No network calls, Budibase writes, routing changes, final GEO writes, UNKNOWN filling, REVIEW promotion or CONFLICT auto-resolution were introduced.

## Phase 08 — GEO Semantic Resolution Shadow

- Added candidate Company+Location+Role facts with direct evidence lineage.
- Added explicit per-company `REGISTRATION / HEADQUARTERS / OPERATION` resolution rows.
- Added `RESOLVED / UNKNOWN / REVIEW / CONFLICT` semantics.
- Dadata legal address may directly support REGISTRATION only; it cannot support HQ/operation.
- Multiple operation locations are valid and do not create a conflict.
- Multiple distinct HQ claims create a conflict; no winner is selected.
- Source registration vs Dadata legal-address region disagreement creates a registration conflict.
- `UNKNOWN` produces no fact candidates and is never filled by fallback.
- Coordinates cannot create semantic roles.
- Added stable `GFACT_*` fact IDs and `GSEM_*` semantic finding IDs.
- Added Phase08 policy, schemas, E2E/unit tests, user/synthetic/historical calibration and CLI commands.
- Historical 173-row calibration surfaced 19 registration evidence conflicts while retaining 173/173 HQ UNKNOWN and 173/173 operation UNKNOWN.
- No network calls, routing changes, final GEO writes, Budibase writes or upstream mutations were introduced.


## Phase 07 — GEO Location Normalization Shadow

- Added deterministic `locations_candidate.csv` and `location_evidence_links.csv`.
- Added explicit region reference snapshot with current-PROD display-name compatibility and frozen legacy vocabulary fallback.
- Added exact/alias-only region normalization; fuzzy matching remains forbidden.
- Added deterministic multi-value `RegionOperation` splitting. Comma splits only when every token is independently recognized.
- Added legal-address candidates from Dadata legal-address evidence without HQ/operation promotion.
- Added complete coordinate-pair validation, range checking and address-bound coordinate linkage.
- Added REVIEW outcomes for unrecognized regions, ambiguous/unresolved address regions, partial/invalid coordinates and coordinates without address evidence.
- Added role-independent location deduplication with evidence links preserving independent registration/HQ/operation source claims.
- Added stable `LOCC_*` IDs and `GEONF_*` normalization-finding IDs.
- Added Phase 07 policy, schemas, tests, historical calibration and CLI commands.
- No network, API-token reads, business routing changes, Budibase writes, final role facts, or upstream mutations were introduced.

## Phase 06 — GEO Evidence Shadow

- Added typed `geo_evidence.csv` for source geographic claims and Dadata legal-address evidence.
- Added `geo_source_coverage.csv` with explicit `ASSERTED` vs `UNKNOWN` role coverage.
- Added stable `GEOE_*` evidence IDs and `GEOF_*` finding IDs.
- Added explicit policy prohibitions against `HQ=registration`, `operation=registration`, `operation=INN region`, and promotion of legal address to HQ/operation.
- Preserved raw `RegionOperation` text without splitting or normalization.
- Dadata legal address and Dadata coordinates carry no HQ/operation semantic role.
- Dadata evidence is deduplicated per company/response; source claims remain source-record specific.
- Added INFO-only detection of source rows asserting the same raw value for registration/HQ/operation.
- Added REVIEW detection for partial Dadata coordinates and coordinates without legal address.
- Added historical 173-row GEO calibration.
- Added Phase 06 CLI commands, schemas, policy, tests, calibration artifacts, and documentation.
- No network, API-token reads, routing changes, Budibase writes, or upstream mutations were introduced.

## Phase 05 — Company Resolution Shadow

Added deterministic candidate-company resolution after Dadata evidence.

### Added
- stable taxonomy-independent `company_candidate_id` from identifier type + INN;
- one candidate per valid INN;
- source-record → company-candidate lineage table;
- multi-label preservation;
- verification statuses separated from provider/legal statuses;
- deterministic name-core diagnostics;
- explicit prohibition of name-only merges;
- company-resolution policy, schemas, tests and calibration fixtures;
- `phase05-run` and `phase05-append` CLI commands.

### Intentionally unchanged
- no business routing;
- no source-row deletion;
- no Dadata online calls;
- no GEO logic;
- no Budibase interaction;
- no approved-release promotion.

### Previous phases
Phases 01–04 remain included cumulatively in this package.
