# HSE ESG Pipeline V6 — architecture and control gates

These GitHub-rendered diagrams summarize the **data flow and authorization boundaries**. They are explanatory, not executable pipeline configuration.

## 1. Native pipeline and downstream boundaries

```mermaid
flowchart TD
  A[Company cohort: INN as text] --> B[Registered intake + immutable input]
  B --> C[Parsing / source adapters]
  C --> D[Structural and taxonomy checks]
  D --> E[SPARK / RFSD / DaData observations]
  E --> F[Identity + typed GEO / finance evidence]
  F --> G{Evidence and policy gates}
  G -->|Supported and permitted| H[Approved candidate facts]
  G -->|Unknown / conflicting / restricted| X[REVIEW / UNKNOWN / HOLD]
  H --> I[Company Snapshot candidate]
  X --> I
  I --> J{Description authorization}
  J -->|Eligible facts only| K[Constrained description preparation]
  J -->|No eligible facts| L[Blocked; no generated claim]
  K --> M[Validator + derived description]
  M --> N[Independent review / authorization]
  I --> O[Read-only projection / handoff]
  N --> O
  O -.-> P[Separately governed Budibase loader]
  classDef hold fill:#fff3dc,stroke:#bf822b,color:#593b05
  classDef guarded fill:#e7f2ff,stroke:#2c6097,color:#142a45
  class X,L hold
  class G,J,N,O guarded
```

A dotted handoff to Budibase is **not** a publication route. The accepted GPH Loader V3 does not permit `company_description` updates; V9 produces review-only artifacts.

## 2. External description candidates and manual GPT Gateway

```mermaid
flowchart LR
  W[ESGAIWEB relay + source URLs] --> C[Identity crosswalk]
  G[Manual GPT ZIP / JSONL exchange] --> C
  C --> E[Claim evidence and provenance review]
  E --> A{Native V6 authorization}
  A -->|Eligible| D[V7 candidate release]
  A -->|Review / hold| H[No publication]
  D --> V[V8: dry-run description crosswalk]
  V --> R[V9: GPH V3 compatibility / REVIEW ONLY]
  R --> H
  classDef hold fill:#fff3dc,stroke:#bf822b,color:#593b05
  class H hold
```

Neither external text generation route can make itself an authoritative source. Unverified identity, source mismatch or restricted topics remain blocked.

## 3. Operational components

```mermaid
flowchart LR
  UI[React + TypeScript Control Center] --> API[FastAPI read-only service]
  API --> DB[(SQLite pipeline registry)]
  API --> ART[Hash-checked artifacts]
  CLI[Local operator CLI] --> PIPE[V6 native stages]
  PIPE --> DB
  PIPE --> ART
  PIPE --> QG[Quality gates / review queue]
  QG --> UI
```

The project remains a **single V6 core**; local productization, historical checkpoint readers and integration adapters are not alternate pipelines. Browser/UI and Windows checks were performed in specific checkpoints, not universally across all environments.

**Source baseline:** November 22, 2026 `WINDOWS_PRESCALE_RC_HOLD` checkpoint plus offline integration acceptance through V9. See [Evidence status](CURRENT_STATUS_AND_EVIDENCE.md) for what has and has not been proven.
