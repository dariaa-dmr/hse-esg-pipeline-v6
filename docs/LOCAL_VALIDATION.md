# Local validation — 25 November 2026

This page records operator-reported, **isolated local** Budibase acceptance of the V3-backed loading workflow. The original machine-produced evidence file was located at:

```text
C:\Users\User\BB_LOCAL_V3_LINK_ACCEPT_20261125\RECOVERY_LOCAL_DISPLAY_V1\FINAL_ACCEPTANCE\LOCAL_ACCEPTANCE_EVIDENCE.json
```

That file is not embedded in this documentation overlay. No production database or confidential corporate row is included.

## Verified outcomes

| Check | Local result |
| --- | --- |
| Tables | 7 of 7 verified |
| Relationship pairs | 6 of 6 verified, both directions |
| Synthetic records | 7 total: one company, one address, one region, one subindustry and three junction records |
| CREATE | Company record confirmed by independent reconciliation; reference and junction records verified by read-back |
| UPDATE | One controlled synthetic company-name PUT; independent read-back and unrelated field preservation PASS |
| Backup | Pre-write and final local backups PASS |
| Idempotent replay | V3 planner produced `CREATES=0`, `UPDATES=0` on the reconciled synthetic state |
| Target isolation | Localhost-only requests, `REMOTE_ESG_REQUESTS=0` |

**Acceptance line:** `LOCAL_FINAL_ACCEPTANCE=PASS TABLES=7 ROWS=7 LINK_PAIRS=6`.

## Distinguish what passed from what remains open

- Original V3 company CREATE returned an **unknown write outcome**. Read-only reconciliation subsequently confirmed exactly one row. The original journal remains incomplete, and that initial apply run must not be relabeled PASS.
- A first junction CREATE returned HTTP 500 and created no row. A separate local recovery adapter added a synthetic display-field value and subsequently created and verified the link. The HTTP 500 root cause was not independently established.
- Original V3 UPDATE execution remains intentionally restricted; the UPDATE acceptance used a narrow local-only executor.
- An idempotent **plan** was proven. General concurrent execution, crash recovery and live production rollback have not been proven.

The local acceptance is substantial evidence for the delivery of guarded loader scripts, backup and validation utilities, but not an authorization to write to actual Budibase DEV or PROD environments.
