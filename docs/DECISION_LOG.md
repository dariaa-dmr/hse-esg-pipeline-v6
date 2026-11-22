## 2026-10-16 — FINAL OPERATORIZATION / SELF-SERVICE HANDOFF

Статус handoff: **PASS_WITH_OPERATOR_BLOCKERS**; R3/R3.1 остаются PASS. Добавлены local shadow operator adapters и synthetic training; бизнес-политики и Windows launcher bytes сохранены. Full pytest 524 passed + 11 subtests, 5 skipped; frontend 33 passed/build PASS; prescale PASS. Separate historical authorization replay = 0 authorized / 445 blocked, не новый рабочий run 445.

real 1628 semantic run = **NOT YET EXECUTED BY DESIGN**; real 445 operator run = **NOT YET EXECUTED BY DESIGN**. Raw SPARK ZIP только зарегистрирован по SHA, identity-only 445 CSV подготовлен из historical Snapshot без семантической обработки. Необходим independent 1628 cohort и qualifying source packages; native employee bundle требует подготовки; live descriptions выключены; projection только inspection, executable mapping/approval отсутствуют.

REAL WINDOWS OPERATOR VALIDATION PASS относится к ранее подтверждённой пользовательской R3.1 сессии. Текущий новый CLI тестировался на Linux Python 3.12.14/Node v24.19.0, а не real Windows; требуется пользовательская training практика. Automated tests ранее не обнаружили search focus loss, long-content viewport issue, Windows readiness/cleanup behavior. Новые DOM/API checks не заменяют live browser/zoom/console QA.

Pipeline external/LLM calls = 0; Budibase/DEV/PROD writes = 0; real 1628 processing = 0. R4/publication не начаты. Подробности: reports/FINAL_SYSTEM_ACCEPTANCE_REPORT_RU.md, reports/operator/TEST_SUMMARY.json, reports/NEW_COHORT_OPERATOR_READINESS_MATRIX.csv; входная инструкция docs/QUICKSTART_RU.md.

### Decisions

Use existing Foundation/Orchestrator/native stages; no parallel engine. Explicit mandatory --shadow; target is label only. No supplied RFSD catalog means acquisition not performed, never NOT_FOUND proof. Retry creates a new child run, pins inputs, preserves failed history. UI remains read-only; local candidate creation only through explicit CLI. Prescale counts unchanged release rows plus separate no-publication checks to permit an existing candidate. Inspection projection is explicitly not an executable apply payload; no environment-local _id inference.

### FUTURE / NOT CURRENT SCOPE

Server-hosted Control Center; remote browser and responsive/mobile access; auth/roles; optional PWA; multi-workspace; publication approval gates; DEV verification before PROD; immutable projection hash; separate explicit PROD approval. None implemented here. Sequence remains handoff → user-operated real 1628 scale validation → publication contour → controlled DEV/PROD rollout → remote/server evolution later.

## 2026-10-14 — R3.1 Windows cleanup follow-up (current)

Status: **PASS_WITH_BLOCKERS**. User Windows PowerShell / Python 3.11.9 / Node v22.22.3 retest confirmed startup, readiness and UI PASS, but Ctrl+C left launcher-owned python.exe on 8000 and node.exe on 5173. Manually stopping those processes freed both ports immediately. BACKEND_EXITED: 4294967295 was expected child-death detection, NOT_A_DEFECT. Exact Windows build, browser and setup path were not supplied.

The launcher now retains a private Windows Job handle for each owned tree. A stdin START gate prevents descendants from spawning until handle-based assignment succeeds. Explicit Python/console handlers request shutdown, including clearing the inherited process-local Ctrl+C ignore flag. Cleanup runs in finally, requests CTRL_BREAK for the owned group, waits for all Job members, escalates through TerminateJobObject only if necessary, waits again and checks loopback listeners. It never kills by port/name or discovers unrelated PIDs. Kill-on-close remains a crash backstop. Runtime errors retain chained tracebacks and inherited child logs. The exact cause of the original operator signal failure cannot be proven from supplied logs alone.

**WINDOWS FIX IMPLEMENTED + AUTOMATED REGRESSION PASS; REAL WINDOWS RETEST REQUIRED.** Linux orchestration/mocks and Windows-only tests do not constitute WINDOWS E2E PASS. Windows kernel/console tests are skipped here. No new visual browser validation is claimed. Prior automated tests had not detected the real Ctrl+C cleanup failure; earlier R3.1 evidence likewise records search focus loss, long-content viewport and Windows readiness/cleanup issues missed by automation.

Classification: **OPERATOR-FACING USABILITY / WINDOWS RUNTIME VALIDATION**. Keep separate from automated architecture validation, synthetic integration, historical 445 replay and real 1628 scale validation. Business logic, policies, Snapshot, Description Authorization, GEO and Release/Budibase are unchanged. Pipeline external/LLM calls, Budibase/DEV/PROD writes and real 1628 processing remain 0. R4 is not started.

Operator retest: run `py -3.11 .\scripts\start.py`, wait for READY, press Ctrl+C, wait for CLEANUP_TREE_STOPPED for both trees and CLEANUP_PORTS_FREE: 8000,5173, then immediately run the same command again. Required evidence: startup PASS, cleanup PASS, restart PASS. Keep the complete console log if any step fails. No ExecutionPolicy change or manual server startup is required.

Evidence: reports/r3_1_cleanup/ (before scripts, user reproduction JSON, automated logs, environment and invariants). Current test counts are in reports/R3_1_TEST_SUMMARY.json. Previous sections below are historical and do not override this current blocker.

# Decisions · 2026-10-13

1. Select Description_Authorization_Policy_v2.zip as single cumulative code baseline; preserve historical Phase11 as ancestor, not active code. Evidence: 256 manifest entries verified, 392 tests + 11 subtests, checkpoint comparison and D01 exact match.
2. Keep existing Foundation/SQLite path/schema. A new registry would split lineage; it is unnecessary.
3. Put read models/intake/orchestration in V6 modules and expose thin FastAPI endpoints. Frontend has no authorization or trust decisions.
4. Register imported historical artifacts under new local IDs. Retain original pointers in bytes and explicitly disclose incomplete external resolution. Do not rewrite historical Snapshot IDs.
5. Disable all live generation, publication and remote database operations in R1 control entry points. Existing frozen source APIs remain available to developers, but are not exposed by the Control Center.
6. Report WAITING_FOR_REAL_1628_INPUT. Do not substitute old SPARK archives or 445 snapshots for the delivery.
7. Preserve semantic output determinism separately from run metadata: run IDs/timestamps change; registered content is immutable and identical inputs produce identical authorization/intake payloads.
8. Support local single-operator deployment. Do not introduce network hosting, authentication or a distributed scheduler without a concrete requirement.

## 2026-10-13 R2
- New assignment replaces real 1628 intake; real cohort prohibited in this step.
- Preserve baseline and immutable archives; modify only R1 operational modules/new modules. No Phase12.
- Choose explicit recovery (B), not auto-resume. Atomic pre-state audit in existing quality_checks; no second registry.
- Keep read-only HTTP routes. CLI handles permitted local run/recovery commands under exclusive lock.
- Startup no longer implicitly replays history. Operator explicitly requests exercise/replay.
- Pin all installed transitive Python dependencies and retain npm lock. Linux tested; Windows unverified.
- Browser action rejected by cloud URL policy: no workaround; acceptance PASS_WITH_BLOCKERS.


## PRODUCTIZATION R3 — 2026-10-14

R3 PASS, offline V2 pre-scale only. Full pytest 488 + 11 subtests; frontend 19/build PASS. Native GEO typed support and optional explicit financial description scope integrated; Authorization Policy V2 and capability registries unchanged. Two original implementation deltas are hash-bound in v6/R3_IMPLEMENTATION_DELTA.json; baseline archive unchanged. Unified `.venv/bin/python scripts/control.py prescale`: PASS; historical 445 → 0 authorized/445 blocked; repeated semantic readiness and historical bundles deterministic. Current broken pointers 0; historical missing sources explicitly classified, not fabricated. Five data categories require real qualifying external input; no live source/LLM calls or Budibase/DEV/PROD writes. Browser QA BLOCKED_EXTERNAL by prior security boundary, no workaround. Architecture/contract/historical replay/synthetic positive validation are separate from real scale validation, which is NOT PERFORMED. No Phase12; stop after R3. Details: reports/PRODUCTIZATION_R3_REPORT_RU.md, R3_DATA_CONTRACT_MATRIX.csv, R3_GAP_REGISTER.csv, R3_PROVENANCE_AUDIT.json, R3_TEST_SUMMARY.json.


## PRODUCTIZATION R3.1 — 2026-10-14

OPERATOR-FACING USABILITY / WINDOWS RUNTIME VALIDATION. Status PASS_WITH_BLOCKERS: Windows fixes implemented, automated regression PASS; REAL WINDOWS RETEST REQUIRED. Actual user evidence: PowerShell, Python3.11.9, Node22.22.3; manual backend/frontend/UI PASS but launcher READINESS_TIMEOUT, temporary orphan 5173, missing Node traceback, search focus loss, long content overflow. Prior automated tests did not detect search focus loss, viewport overflow, or Windows readiness/cleanup. New tests: 500 pytest + 11 subtests; 1 Windows kernel test skipped; frontend31/build PASS; Linux real lifecycle PASS. Prescale PASS and historical0/445 unchanged. All v6 sources/policies/contracts byte-identical to R3. Real browser/zoom/console validation pending; no security workaround. Real source/LLM calls and Budibase/DEV/PROD writes0; real1628 processing0. R3 remains PASS. R3.1 is distinct from architecture/synthetic/historical/real-scale validation. See reports/PRODUCTIZATION_R3_1_REPORT_RU.md and reports/R3_1_OPERATOR_QA.md.

### FUTURE / NOT CURRENT SCOPE

Documented direction only: server-hosted Control Center; remote/responsive/mobile browser access; authentication/roles; optional PWA; multi-workspace; publication approval gates; DEV verification before PROD; immutable projection hash; separate explicit PROD approval. None implemented in R3.1. Sequence remains R3.1 operator UX/Windows hotfix → separately authorized R4 real1628 scale validation → publication contour → controlled DEV/PROD rollout → remote/server evolution later.


## 2026-10-21 — WINDOWS LIVE VALIDATION HOTFIX02

PASS_PENDING_WINDOWS_HOTFIX02_REVALIDATION. User real Windows reproduction: UTF-8 artifact read as cp1251 at Snapshot after RFSD succeeded. Explicit text encodings audited across v6/src and scripts; native synthetic flow including candidate/cache retry validated with forced cp1251. CLI handoff now waits and propagates child exit code; no suppressed traceback. Real Windows exit-code root cause not asserted without local retest. Full evidence and minimal code-only update: reports/WINDOWS_LIVE_HOTFIX02_REPORT_RU.md and docs/WINDOWS_HOTFIX02_REVALIDATION_RU.md. Policies/semantics and packaged runtime preserved. Provider calls, publication writes, real 445/1628 = 0. No R4. Automated Linux simulations are distinct from REAL WINDOWS OPERATOR VALIDATION.
