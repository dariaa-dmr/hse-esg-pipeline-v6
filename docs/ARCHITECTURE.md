# V6 Architecture

## System boundary

The repository contains a local operator interface (React/TypeScript), a FastAPI **read API**, one core V6 implementation under `v6/`, local orchestration tools, policy/schema assets, and an SQLite run and artifact registry. It is not the separate FastAPI/Celery/RabbitMQ discovery platform.

```text
                +------------------------+
                | React operator console |
                +-----------+------------+
                            | read-only HTTP
                +-----------v------------+
                | FastAPI read interface |
                +-----------+------------+
                            |
                +-----------v------------+
                | SQLite registry +      |
                | immutable run artifacts|
                +------------------------+

Operator CLI -> V6 stage runners -> evidence/QG -> snapshots
                                           |
                              explicitly gated handoffs
                                           |
                              separate Budibase loader
```

The API/CLI split is important: the operator UI is not an unreviewed write API. The original V6 stages use registered input/output artifacts, policy snapshots, checksums and stage-run lineage. Candidate-only evidence does not automatically become an approved fact.

## Data semantics

- **Identity:** source records must be attached to the correct company; tax identifiers are keys rather than display-only values.
- **GEO:** registration, headquarters and operational locations have different semantics; multiple operations are possible while contradictory singular-role evidence requires adjudication.
- **Provenance:** retain source IDs, derivation decisions, applicable policies and source timestamps when available.
- **Quality gates:** structural and semantic failures are not equivalent to missing data or a review decision.
- **Snapshot:** `REVIEW` and `UNKNOWN` do not become publishable facts solely because a renderer can display them.
- **Descriptions:** AI-written descriptions are downstream artifacts and need validation; they are not independent primary sources.

## Downstream Budibase boundary

Budibase publication is a **separate governed operation** with its own backup, dry-run, approval, mutation journal and read-back process. On 25 November 2026 the independent local test environment accepted seven synthetic records and a no-change replay, but this does not grant DEV/PROD write permissions.

## Historical reference

Earlier R1–R3 stages are documented in the repository history. Keep their original reports as historical evidence rather than rewriting past test results to reflect a later checkpoint.
