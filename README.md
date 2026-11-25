# AI ESG Data Pipeline · Version 6

**Evidence-aware company data engineering for ESG research.**

This repository presents **V6**, a research and engineering continuation of [AI ESG Data Pipeline](https://github.com/dariaa-dmr/ai-esg-data-pipeline). It develops the company-data workflow further: from collecting candidate records to verifying identity and sources, preserving provenance, interpreting geographical evidence, producing governed snapshots, and preparing data for downstream systems.

> **Scope note:** V6 is maintained as a separate codebase. The relationship is a continuation of the research and workflow, not an assertion of shared APIs, interchangeable modules, or a backwards-compatible upgrade of the linked repository.

## Why V6?

Raw corporate data is often incomplete, contradictory, duplicated, or difficult to trace to an admissible source. V6 is designed to preserve that uncertainty rather than turn every extracted value into an authoritative fact.

The central principle is **evidence before publication**. Candidate data, review decisions, approved facts and publishable artifacts have different meanings and different permission boundaries.

## What the pipeline covers

| Layer | Purpose |
| --- | --- |
| Cohort intake and identity | Register companies and preserve tax identifiers as identity keys. |
| Parsing and structural checks | Validate source structures and preserve original evidence. |
| Source and taxonomy checks | Link claims to sources and check sector/industry/subindustry references. |
| Company resolution | Distinguish a verified legal entity from a similar name or unresolved match. |
| Geographic evidence | Classify registration, headquarters and operations without silently merging their meanings. |
| Semantic gates and review | Separate `VERIFIED`, `REVIEW` and `UNKNOWN` conditions. |
| Snapshot and authorization | Build traceable candidate views while withholding unsupported facts. |
| Description handoff | Use controlled, separately reviewed AI-generated text rather than treating generation as source evidence. |
| Budibase handoff | Prepare validated outputs for a separately authorized loader; no implicit production write. |

### Conceptual data flow

```text
Source files / company cohort
           |
           v
Intake -> Parsing -> Structure & taxonomy checks
           |
           v
Identity and source provenance -> GEO evidence -> Semantic review
           |
           v
Candidate snapshot -> Authorization / quality gates
           |
           +----> Operator review and AI description handoff
           |
           +----> Guarded export and separate Budibase loader
```

**This is an architectural overview, not a claim that every live provider or downstream publishing path is enabled in the checked-in source.**

## Repository layout

```text
app/               Local operator interface and read API
v6/                Core pipeline code, policies, schemas and reference vocabularies
scripts/           Local launcher, diagnostics and operator commands
docs/              Architecture, lineage and operational documentation
tests/             Automated checks
requirements.txt   Python dependency specification
```

The repository deliberately excludes private company datasets, credentials, live run outputs, local databases and other operating secrets.

## Local quick start

Requirements for the recorded launcher baseline: **Python 3.11+** and **Node.js 20.19+**. Network access may be needed during dependency installation; no live company collection is implied by installation.

```bash
python scripts/start.py --setup
python scripts/start.py
```

Local UI: `http://127.0.0.1:5173`
Local read API: `http://127.0.0.1:8000/docs`

Run read-only diagnostics and local exercises using the commands supported by the checked-out version:

```bash
python scripts/control.py verify
python scripts/control.py diagnostics
python scripts/control.py inspect
python scripts/control.py e2e
```

The `e2e` operator exercise is **synthetic**; it does not constitute a real end-to-end bulk cohort run. See [Operations](docs/OPERATIONS.md) and check the installed version before running commands against any source package.

## Validation and release status

**Checkpoint: 25 November 2026.** The local Budibase loader acceptance exercise completed successfully on a fully isolated instance: 7 tables, 7 synthetic records, 6 verified relationship pairs, one controlled UPDATE and a no-change replay. This establishes **local adapter compatibility**, not live DEV/PROD authorization or universal UPSERT readiness.

Other evidence and unresolved gates are recorded in [Project status](PROJECT_STATUS.md) and [Local validation](docs/LOCAL_VALIDATION.md).

> **No production publication is authorized by this README.** Unreviewed GEO, disputed finance/staff semantics and unverified generated descriptions must not be promoted to facts or written into a production database.

## Documentation

- [Project lineage](docs/PROJECT_LINEAGE.md) — how V6 extends the original project conceptually.
- [Architecture](docs/ARCHITECTURE.md) — actual code boundaries and data flow.
- [Operations](docs/OPERATIONS.md) — local startup and validation workflow.
- [Local validation](docs/LOCAL_VALIDATION.md) — completed synthetic tests and remaining limits.
- [Safety and provenance](docs/SAFETY_AND_PROVENANCE.md) — interpretation and publishing constraints.
- [Project status](PROJECT_STATUS.md) — current checkpoint and remaining blockers.

Older localized operator notes and historical evidence may remain in their original language for auditability; they are not silently rewritten or replaced by this English overview.

## Related project

**Previous chapter:** [AI ESG Data Pipeline](https://github.com/dariaa-dmr/ai-esg-data-pipeline)
**This chapter:** V6 — evidence policy, semantic validation, snapshots, governance and controlled handoffs.
