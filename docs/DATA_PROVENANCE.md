## 2026-10-16 — FINAL OPERATORIZATION / SELF-SERVICE HANDOFF

Статус handoff: **PASS_WITH_OPERATOR_BLOCKERS**; R3/R3.1 остаются PASS. Добавлены local shadow operator adapters и synthetic training; бизнес-политики и Windows launcher bytes сохранены. Full pytest 524 passed + 11 subtests, 5 skipped; frontend 33 passed/build PASS; prescale PASS. Separate historical authorization replay = 0 authorized / 445 blocked, не новый рабочий run 445.

real 1628 semantic run = **NOT YET EXECUTED BY DESIGN**; real 445 operator run = **NOT YET EXECUTED BY DESIGN**. Raw SPARK ZIP только зарегистрирован по SHA, identity-only 445 CSV подготовлен из historical Snapshot без семантической обработки. Необходим independent 1628 cohort и qualifying source packages; native employee bundle требует подготовки; live descriptions выключены; projection только inspection, executable mapping/approval отсутствуют.

REAL WINDOWS OPERATOR VALIDATION PASS относится к ранее подтверждённой пользовательской R3.1 сессии. Текущий новый CLI тестировался на Linux Python 3.12.14/Node v24.19.0, а не real Windows; требуется пользовательская training практика. Automated tests ранее не обнаружили search focus loss, long-content viewport issue, Windows readiness/cleanup behavior. Новые DOM/API checks не заменяют live browser/zoom/console QA.

Pipeline external/LLM calls = 0; Budibase/DEV/PROD writes = 0; real 1628 processing = 0. R4/publication не начаты. Подробности: reports/FINAL_SYSTEM_ACCEPTANCE_REPORT_RU.md, reports/operator/TEST_SUMMARY.json, reports/NEW_COHORT_OPERATOR_READINESS_MATRIX.csv; входная инструкция docs/QUICKSTART_RU.md.

### Future inputs

spark_daromiasnikova.zip: SHA256 1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf; 16390188 bytes; attachment libfile_cf6441f4c50c8191b0f21128b210169a. Opaque immutable registration only; no raw/XML audit or semantic run in handoff. Expected 1628 cohort missing. Metadata: reports/operator/FUTURE_INPUTS.json.

445 seed: original validation/immutable_inputs/v2_snapshot.jsonl → INN + preferred_name_candidate only; no verified enrichment reused. Provenance/hash: reports/operator/COHORT_445_INPUT_PREPARATION.json. Training: 4 synthetic identities, synthetic XML; validation/operator_training/SHA256SUMS.json. Native source types/roles remain explicit.

# Data provenance

CURRENT_BASELINE.json binds the latest single implementation package and the compared historical checkpoints. V2_SHA256SUMS.json is an untouched historical manifest, not the R1 manifest. R1_SHA256SUMS.txt inventories this deliverable.

Historical input Snapshot artifact ART_f469af7479eb40c3a7af93d91fc7d912:
SHA256 25839f9357ed6a3fd78ee5b5da45fdf42c6591a42a752a6bc0d1a330758e9cbe.
Its 445 rows remain unchanged. Local registration assigns new artifact IDs while preserving the original bytes and embedded pointers. The original 457-company corpus and the 1628 target cohort are different scopes.

D01 source and regression test match the recovered fix package. RFSD raw recovery report is preserved; its 533691331-byte Parquet is not bundled with R1, and its historical absolute path is not repaired. R1 does not claim a new raw RFSD audit. Original identity/taxonomy P1/P2 provenance remains pointer-based, not manufactured observation IDs.

Raw delivery intake records each file ordinal, path, SHA256, bytes, Report.INN, method and status. Duplicates are retained in inventory. Exact ZIP bytes are copied for ZIP input. Folder input is stored in a deterministic ZIP envelope preserving member bytes and relative paths. A folder's filesystem timestamps/permissions are not evidence and are not carried into that envelope. The cohort itself is hash-bound and registered.

SOURCE_REPORTED ≠ VERIFIED; REVIEW ≠ VERIFIED; UNKNOWN ≠ FALSE; ESTIMATE ≠ FACT. SPARK legal-address evidence remains registration-only; structural operation requires typed capability. Subsidiary/coowner never establishes parent operation; headquarters requires explicit supported capability. Description V2 remains independent by category and denies SOURCE_REPORTED/REVIEW/UNKNOWN/CONFLICT. Cross-environment identity is normalized INN, never Budibase _id.

## R2 provenance — 2026-10-13
R1 archive SHA256 ede6b44b94262345f902321b59d7698bbca212e617e3ca405996dc6d7e4124c6. CURRENT_BASELINE unchanged. 23 preexisting files under runtime/runs, runtime/artifacts and data/immutable compared to the initial R2 inventory; changed = 0.
Synthetic operational CSV and historical synthetic RFSD fixture are explicitly labeled under validation/operational. First experiment had mismatching fixture identifiers; retained, then separately named synthetic_linked.csv used. Synthetic numeric values are NOT company facts validated on real data.
Actual synthetic run RUN_20261013T165353_607310_0000; input-only authorization child RUN_20261013T165353_788180_0000. Full input/output/quality bindings remain in existing SQLite.
Historical 445 replay is a separate experiment; no claim about real 1628 coverage. Pointer-based P1/P2 restrictions preserved; unresolved original pointers remain unresolved. Real 1628 NOT PERFORMED. No new source collection, generation or publication.


## PRODUCTIZATION R3 — 2026-10-14

R3 PASS, offline V2 pre-scale only. Full pytest 488 + 11 subtests; frontend 19/build PASS. Native GEO typed support and optional explicit financial description scope integrated; Authorization Policy V2 and capability registries unchanged. Two original implementation deltas are hash-bound in v6/R3_IMPLEMENTATION_DELTA.json; baseline archive unchanged. Unified `.venv/bin/python scripts/control.py prescale`: PASS; historical 445 → 0 authorized/445 blocked; repeated semantic readiness and historical bundles deterministic. Current broken pointers 0; historical missing sources explicitly classified, not fabricated. Five data categories require real qualifying external input; no live source/LLM calls or Budibase/DEV/PROD writes. Browser QA BLOCKED_EXTERNAL by prior security boundary, no workaround. Architecture/contract/historical replay/synthetic positive validation are separate from real scale validation, which is NOT PERFORMED. No Phase12; stop after R3. Details: reports/PRODUCTIZATION_R3_REPORT_RU.md, R3_DATA_CONTRACT_MATRIX.csv, R3_GAP_REGISTER.csv, R3_PROVENANCE_AUDIT.json, R3_TEST_SUMMARY.json.


## FINAL LIVE SOURCE INTEGRATION — 2026-10-16

Восстановление после потери несохранённой рабочей копии. Checkpoints CP00 (inputs), CP01 (providers/vault), CP02 (native flow/RFSD), CP03 (validated implementation), final сохраняются отдельно. Результаты потерянной копии не считаются текущей валидацией; тесты запущены повторно.

RFSD — фактически имеющийся stable local source, partition 2025, revision bde9b8b129a8be582b66de4e30ed79c9187a8515, dataset 3.1.0, SHA256 e26b5f7b1e3739c3c16ef80d9141d78e9020f77b4f642da43690db7dcc8de84a. Registered immutable artifact + data/stable/source_registry.json; metadata/source contract сохранены. No network refresh. Parquet schema/hash validation не является real-cohort обработкой.

Employees: в текущих project artifacts нет квалифицированного raw employee-source adapter/формата для автоматического acquisition. Native synthetic policy examples не являются реальными extracts. SOURCE_NOT_AVAILABLE; нужен реальный поддерживаемый документ/формат с INN, периодом, единицей, population/entity scope, measurement semantics и provenance для отдельной policy review. Нельзя подставлять RFSD revenue в employee metric.

Dadata raw request/response/meta lineage, independent SPARK versions, native policy/Snapshot и Authorization V2 сохранены. Description — immutable derived companion, never evidence, approved=false. Candidate/inspection не publication. Проверки Linux deterministic fake transport отделены от REAL WINDOWS CREDENTIAL VALIDATION (pending). Historical replay отдельно не запускался; real 445/1628 acquisition = 0. Paid source/LLM calls = 0; DEV/PROD/Budibase writes = 0.
