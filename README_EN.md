# HSE ESG Pipeline V6

Evidence-first processing and quality-controlled handoff for Russian company data.

> **Status:** Research/engineering candidate with locally verified offline functionality, source provenance and policy gates. **Not a production publication authorization.** The documentation below reflects the recorded November 2026 Windows RC HOLD and isolated V1–V9 integration checkpoints. The private repository's current HEAD was not available during preparation of this patch.

## What the system does

V6 is a **single** ETL pipeline: it registers source inputs, parses company records, checks identity and taxonomy, extracts evidence from supported sources (including SPARK, RFSD and DaData), applies policy gates, builds candidate snapshots and exposes inspectable artifacts to a local operator.

A value found in a document is **not automatically** an authorized fact. V6 records source, identity, evidence type, geographic role and review/hold reasons; publication is a separate activity.

## Start here

| For | Read |
|---|---|
| New readers | [What changed from legacy to V6](docs/UPGRADE_OVERVIEW.md) |
| Architects/reviewers | [Architecture and control-gate diagrams](docs/ARCHITECTURE_FLOW.md) |
| Quality assurance | [Evidence, tests and open restrictions](docs/CURRENT_STATUS_AND_EVIDENCE.md) |
| Operators | [English documentation index](docs/ENGLISH_DOCS_INDEX.md) |
| Local operator first run | [Windows quickstart](docs/en/QUICKSTART.md) and [provider setup](docs/en/LIVE_PROVIDERS_SETUP.md) |
| Data consumers | [Native V6 core](v6/README.md) when present in the checkout |

## Key changes

- Typed company identity and source-specific evidence, not unqualified scraped fields.
- Provenance-aware decisions and quality gates; explicit `REVIEW`, `UNKNOWN` and `HOLD` states.
- Distinct `REGISTRATION`, `OPERATION` and `HEADQUARTERS` geographic roles.
- Candidate snapshots and a gated derived-description route.
- A local React/TypeScript Control Center, FastAPI read-only API and operator CLI.
- Immutable inputs, hashes, traceable retries and separate read-only handoff to downstream systems.

## At a glance: project evolution

| Dimension | Earlier pipeline | V6 | Extended work (review-only where applicable) |
|---|---|---|---|
| Trust | Parsing + structural validation | Source evidence → policy → snapshot | ESGAIWEB candidate claims + human review |
| Geography | Addresses and coordinates | Typed registration / operation / HQ roles | Separate GEO publication reconciliation |
| Description | LLM narrative from structured rows | Authorized facts + deterministic validation | V1–V9 external/manual description handoff |
| Database | Downstream handoff | No implicit write authorization | Separate GPH V3 and guarded offline staging |

```mermaid
flowchart LR
  S[Source observations] --> V[Identity + evidence checks]
  V --> P{Native policy gate}
  P -->|Permitted| N[Candidate Snapshot]
  P -->|Insufficient evidence| H[REVIEW / HOLD]
  N --> D[Description authorization]
  D --> R[Review-only handoff]
  R -.-> B[Separate Budibase approval]
  classDef warning fill:#fff3dc,stroke:#ac7a16,color:#4d3000
  class H warning
```

The full [version-to-version comparison](docs/UPGRADE_OVERVIEW.md) and [architecture diagrams](docs/ARCHITECTURE_FLOW.md) explain the scope and limits in detail.

## Historical checkpoint and extension status

- Native Windows pre-scale RC HOLD is a **checkpoint**, not a blanket claim of live production readiness.
- On a separate Windows test copy, ESGAIWEB patches V1–V8 passed 234 automated tests; V9 passed 18 more and a synthetic review-only scenario.
- The seven-table DEV Budibase snapshot (32,707 rows) passed offline backup hash validation through the **separate** GPH V3 tools.
- The accepted GPH Loader V3 does **not** authorize `company_description` updates; V9 cannot write to Budibase.
- SPARK Finance/Staff raw observations remain quarantined pending source semantics approval. Unknown or inconsistent values must not silently become facts.

See the [full status matrix](docs/CURRENT_STATUS_AND_EVIDENCE.md). None of these test outcomes proves expert-verified GEO precision/recall, production writes, or publication of descriptions.

## Reproducibility and safety

Use the exact instructions corresponding to your checked-out checkpoint. Do not copy provider credentials, runtime vaults, private source packages or licensed XML into public repositories. Historical Russian runbooks/reports should be treated as dated evidence, not silently rewritten as current release status.

This English documentation patch does **not** modify pipeline code, policies, schemas, provider configurations or databases.
