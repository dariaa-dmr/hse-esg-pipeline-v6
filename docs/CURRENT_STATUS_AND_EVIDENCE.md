# Current implementation status and evidence boundaries

**Documentation snapshot: November 30, 2026.** This note describes accepted local checkpoints, not a fresh inspection of the private GitHub branch.

| Area | Observed state | Boundary |
|---|---|---|
| Restored V6 HOTFIX03 + Stage46F–46G | Full restored checkpoint prepared; Windows RC HOLD candidate available | Not an unrestricted production release |
| V6 Windows pre-scale | 209 automated tests PASS on operator's Windows checkpoint (recorded) | Synthetic/offline checks are not a full real-data E2E |
| ESGAIWEB patch chain V1–V8 | Isolated V6 copy installed; 234 tests PASS | Not automatically merged or pushed to GitHub |
| ESGAIWEB → GPH V9 | 18 tests and one synthetic review-only scenario PASS | No DB writes or automatic `company_description` update |
| GPH Budibase Loader V3 | Separately accepted; 7-table DEV snapshot / 32,707 records validated offline | Existing loader remains CREATE-guarded; no automatic UPDATE for descriptions |
| SPARK finance/staff | 755 raw observations extracted from 284 XML files | HOLD remains in force; never claim published verified facts |
| Utilities ESGAIWEB 1201–1500 | All 300 queue rows `done` and `relay_ready` | Independent verification of all full relay texts and claims remains open |
| GEO semantic validity research | 60-company historical pilot and separate 290-company technical run | No independent expert benchmark supporting improvement in precision/recall |

## Definitions for status communication

- **IMPLEMENTED:** code/contract exists.
- **OFFLINE TESTED:** a synthetic or fixture-based verification passed.
- **LIVE SOURCE VALIDATED:** provider data was checked with appropriate real credentials and preserved evidence.
- **EXPERT VERIFIED:** independent review supports the particular corporate claim.
- **AUTHORIZED:** a separate policy decision permits downstream consumption or publication.
- **PUBLISHED:** a verified write was actually applied to the target system.

These labels are **not interchangeable**. Historical documents in this repository may report the status **as of their own checkpoint date**. Their earlier `NOT EXECUTED` statements should not be silently edited into current claims.

## Work currently in progress

1. Real-source pilot for ESGAIWEB descriptions, including source quotations and exact INN identity.
2. Controlled integration of approved descriptions into native V6 snapshots and a separately authorized Budibase update mechanism.
3. SPARK Finance/Staff source semantics and units; RFSD reconciliation; no implicit HOLD removal.
4. Full V6 runs for distinct new-company cohorts and validation of SPARK delivery compatibility.
5. Empirical comparison of geo-role attribution using matched source material and an independent reviewer reference.

No CI, online release, secret access or production database write is implied by these documentation updates.
