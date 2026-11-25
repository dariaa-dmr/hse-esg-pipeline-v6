# Project Status — V6

**Document checkpoint:** 25 November 2026
**Status:** local tooling and isolated Budibase acceptance validated; full live V6 cohort processing and production publication not established.

This is a concise, current-facing status page. Historical checkpoints and detailed test logs remain separate; a synthetic acceptance result must never be interpreted as approval for real-data publication.

## Confirmed checkpoints

| Area | Observed result | Evidence boundary |
| --- | --- | --- |
| Source-only Git handoff | Local source export, audit and user-reported private-repository push completed by 22 November | Current remote commit and access not independently inspected here. |
| Control Center / Pipeline source | Existing V6, React/TypeScript interface, FastAPI read API, SQLite registry, policies and tests | Actual installed Windows tree may be newer than any historical source-only snapshot. |
| Windows operator regression | 209 tests passed, zero network attempts in a user-reported local checkpoint | This is not a 1,628-company live run. |
| Local Budibase schema | 7 tables and 6 bidirectional relationship pairs verified | Completely separate local Budibase installation. |
| Local Budibase row acceptance | 7 synthetic rows; company CREATE reconciled; controlled UPDATE read back; link record create/read-back; no-change replay | Verified on localhost only, without real corporate records. |
| Backup / read-back | Before/after local table backups and read-back checks passed | Local evidence files remain on the operator's computer. |
| GPT description integration | Offline manual gateway/handoff; Yandex disabled in the operator installation | Description responses still require independent validation; not automatically authorized for publication. |

## Open gates — do not overstate readiness

1. **Finance and staff semantics:** SPARK Finance 2110, tax income and staff-number units/meaning require confirmed policy decisions; protected evidence must not be silently promoted.
2. **Real cohort E2E:** a fully authorized fresh 1,628-company live V6 run is not established by the evidence cited here. Distinguish existing validated GEO content from a new V6 intake.
3. **Loader coverage:** the isolated local adapter passed a narrow synthetic CREATE/UPDATE/relationships/no-change replay. Original V3 CREATE-response reconciliation and guarded UPDATE execution are not universally implemented by that fact alone.
4. **Production:** DEV/PROD writes and real-company publication require separate approvals, appropriate backups and independent read-back evidence.
5. **Repository linkage:** the linked predecessor's current README and this repository's current remote HEAD were not inspected for this English documentation overlay.

## Handoff policy

- Keep candidate evidence, review states and approved facts separate.
- Keep input sources, run lineage, snapshots and quality-gate reports immutable or hash-checkable.
- Avoid committing any API keys, real SPARK XML, RFSD private datasets, database exports, local runtime folders or generated company profiles.
- A local `PASS` is scoped to the test performed, not to production readiness.

See [Architecture](docs/ARCHITECTURE.md), [Local validation](docs/LOCAL_VALIDATION.md) and [Safety & provenance](docs/SAFETY_AND_PROVENANCE.md).
