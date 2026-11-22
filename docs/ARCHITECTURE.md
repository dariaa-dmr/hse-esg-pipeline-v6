# R1 architecture

React + TypeScript → FastAPI read API → existing V6 read models → SQLite + hash-checked artifacts.
CLI → existing Foundation + offline stage functions → registered inputs / outputs + QG.
There is one V6 core in `v6/src/esg_pipeline`. R1 adds productization, bulk_intake and control_read modules. Original core, policies, schemas and tests are unchanged and verified against the V2 archive.

`runtime/pipeline_registry.sqlite` is the existing schema/location contract. The reserved runtime/registry directory does not contain another database. Keeping the existing DB path avoids an unnecessary migration.

API performs SELECT queries using SQLite mode=ro. No POST/PUT/PATCH/DELETE application routes exist. No provider credentials are read by the R1 launcher or API. Browser uses local assets and relative /api requests; no CDN or OpenAI service is needed at runtime. Setup needs Python/npm package access. Existing Yandex transport remains frozen, and R1 never invokes it.

Registered imported historical snapshots get new local artifact IDs. Embedded historical IDs remain unchanged in their bytes. UI shows pointers and explicitly marks that external historical IDs may be unavailable; it does not invent registry ancestry. The historical archives are independently preserved.

Orchestration uses the original pipeline_runs/stage_runs/stage_inputs/stage_outputs/quality_checks. Each R1 execution creates a new run; retry links parent_run_id. Failed/waiting dependencies skip downstream. SUCCEEDED_WITH_REVIEW remains eligible; company REVIEW/UNKNOWN do not automatically fail the pipeline. The existing Phase01→Phase11 CSV shadow chain uses its own upstream artifact selection and QG contracts. R1 does not replace its business logic.

Intake is raw-only. ZIP members are not extracted into arbitrary paths. Symlinks, unsafe paths and oversized input are rejected. INN is a string, never padded. Method classification follows existing SPARK layouts with additional ambiguity checks. Full XSD validation is not claimed. Files must contain one Response/Data/Report each; namespaces/other roots are reported as unexpected structure. Method filenames containing SparkID rather than INN are permitted only if they do not contain a 10/12-digit INN-like hint; schema method markers and Report.INN remain required.

Permissions 0444 and exclusive destinations prevent ordinary overwrite; hash checks detect mutation before use. This is not OS-level WORM storage against an administrator. One local operator is the supported R1 deployment; authentication, remote hosting and crash reconciliation are not implemented.

## R2 operational additions — 2026-10-13
No baseline core duplication. `operations.py` owns kernel locks, transactional operator reconciliation and diagnostic read model. `operational_exercise.py` connects existing V6 functions using synthetic inputs; it does not reimplement evidence decisions. `productization.py` supports reference binding for newly created Snapshot and preserves full exception trace. API remains GET-only; actions use the local CLI.
Recovery option B selected: historical stages have different side-effect boundaries, so automatically resuming a partially completed stage is not proven safe. Record prior state, terminalize incomplete work, retain outputs and create a fresh linked run. One supported operator at a time; no distributed scheduler.
UI renders typed status badges and structured fields, lineage, QG and missing provenance. Registered Snapshot can be inspected with explicit run scope. Browser visual quality is unverified.
