# HSE ESG Pipeline V6 — evolution and upgrade overview

> **Scope:** English documentation overview based on the locally verified November 22, 2026 Windows pre-scale RC HOLD checkpoint, subsequent offline integration packages V1–V9, and recorded operator acceptance results. This is **not** a live GitHub diff. Runtime code and policy have not been changed by this documentation update.

## Why V6 exists

Earlier editions focused on finding, extracting, normalizing and checking company information. V6 retains the one-pipeline design but makes the distinction between **a source observation**, **evidence supporting a claim**, **a policy decision**, **a candidate snapshot**, and **authorization for use** explicit and inspectable. Successfully parsing a source does **not** make its contents an approved company fact.

## Before → V6 → subsequent extensions

| Capability | Earlier / legacy pipeline | Native V6 | Additional integration work (not automatically merged) |
|---|---|---|---|
| Company identification | INN-first identification and deduplication | Separate company-resolution findings and REVIEW states; exact INN contracts | ESGAIWEB candidate crosswalk and identity checks |
| Sources | Web/discovery, RFSD, SPARK, geocoding, normalization | Typed source observations and immutable provenance; source-specific capabilities | Candidate web claims require independent evidence and authorization |
| Data quality | Structural quality gates and validation | Evidence, role, policy and decision gates; `UNKNOWN`/`REVIEW`/`HOLD` remain distinguishable | Explicit handoff for description review; no bypass of V6 gates |
| Geography | Addresses, coordinates, corporate relations | Registration vs operation vs headquarters roles; no automatic subsidiary-to-parent attribution | Separate historical GEO/Budibase publication audit, not an implicit V6 write |
| Finance and employees | Structured financial/personnel fields | RFSD and SPARK observation-level handling; ambiguous semantics quarantined | SPARK `Finance/2110`, FTS Income and Staff remain on HOLD pending policy resolution |
| Corporate descriptions | LLM-derived narrative | Snapshot → Authorization → constrained generation → validation → derived artifact | ESGAIWEB V1–V9 and manual GPT Gateway, both review-gated |
| Operator workflow | Script-driven operation | React/TypeScript control center + FastAPI read-only API + local CLI + audit trail | GPH V3-compatible, offline-only description review bridge |
| Budibase | Data handoff and existing data model | No direct automatic publication from V6 | Separately accepted 7-table GPH V3 loader; no automatic description UPDATE |
| Verification | Tests and per-stage checks | Hashes, pinned inputs, retry lineage, QG, shadow candidate artifacts | Windows acceptance: V1–V8 234 tests PASS; V9 18 tests PASS; synthetic-only for description bridge |

## What the numerical evidence actually establishes

| Checkpoint | Observed outcome | Do **not** infer |
|---|---|---|
| Historical GEO database cohort | 1,628 companies in the preserved baseline | All locations are independently semantically verified |
| Separate native GEO V2 technical run | 290-company cohort; 949 GEO facts admitted by internal rules (recorded technical result) | 949 expert-confirmed facts or a measured accuracy improvement |
| SPARK XML inventory | 284 XMLs, 755 finance/staff observations with provenance | Finance/staff facts approved for publication |
| Budibase DEV offline backup | Seven tables, 32,707 records, hash validation PASS | A live database import occurred |
| ESGAIWEB extensions V1–V8 | 234/234 local tests PASS on Windows; synthetic V8 smoke PASS | End-to-end real-data publication |
| GPH V9 review bridge | 18/18 local tests PASS; `GPH_V3_COMPATIBILITY_REVIEW_ONLY`; zero DB writes | GPH V3 supports automatic description updates |

The 60-company historical GEO pilot and separate 290-company native technical cohort must not be merged as one experimental sample. Native validation, historical PROD publication and independently reviewed ground truth are distinct evidence levels.

## Scope and next steps

**Implemented or locally verified:** one V6 core; native GEO stages; source/policy and provenance controls; local operator tools; controlled Windows acceptance; offline GPH backup validation; read-only ESGAIWEB/GPH bridge.

**Pending:** matched real-world V6 end-to-end evaluation for new cohorts; semantic policy decision on SPARK finance/staff; review of real ESGAIWEB relay text and URLs; independently approved corporate descriptions; explicit, safeguarded Budibase description UPDATE pathway; expert reference set for research quality claims.

**Safety invariant:** no update to DEV/PROD/Budibase or release approval follows merely from a documentation change, test PASS, `relay_ready`, or synthetic shadow run. No Finance/Staff HOLD is lifted here.

Related pages: [Architecture and gates](ARCHITECTURE_FLOW.md) · [Current evidence and blockers](CURRENT_STATUS_AND_EVIDENCE.md) · [English documentation index](ENGLISH_DOCS_INDEX.md).
