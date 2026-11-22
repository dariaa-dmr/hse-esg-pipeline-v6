# Current checkpoint — WINDOWS LIVE VALIDATION HOTFIX 01

**PASS_PENDING_WINDOWS_HOTFIX_REVALIDATION** (2026-10-21). Two operator defects fixed; full offline acceptance PASS. User real Windows retest pending. No real 1628/445, provider/LLM calls, DEV/PROD/Budibase writes.

See reports/WINDOWS_LIVE_HOTFIX01_REPORT_RU.md and docs/WINDOWS_HOTFIX01_REVALIDATION_RU.md. Previous status follows as history.

---

# Current checkpoint — SELF SERVICE LIVE READY

Status: **PASS_PENDING_REAL_CREDENTIAL_VALIDATION**.

Dadata/Yandex integration implemented; offline tests/build/prescale PASS. Windows real credentials pending. Employees SOURCE_NOT_AVAILABLE; publication disabled. Real 1628/445 processing = 0, source/LLM calls = 0, DEV/PROD/Budibase writes = 0. R3.1 remains closed/PASS; R4 not started.

See reports/FINAL_SYSTEM_ACCEPTANCE_REPORT_RU.md and docs/LIVE_PROVIDERS_SETUP_RU.md.

---

## 2026-10-16 — FINAL OPERATORIZATION / SELF-SERVICE HANDOFF

Статус handoff: **PASS_WITH_OPERATOR_BLOCKERS**; R3/R3.1 остаются PASS. Добавлены local shadow operator adapters и synthetic training; бизнес-политики и Windows launcher bytes сохранены. Full pytest 524 passed + 11 subtests, 5 skipped; frontend 33 passed/build PASS; prescale PASS. Separate historical authorization replay = 0 authorized / 445 blocked, не новый рабочий run 445.

real 1628 semantic run = **NOT YET EXECUTED BY DESIGN**; real 445 operator run = **NOT YET EXECUTED BY DESIGN**. Raw SPARK ZIP только зарегистрирован по SHA, identity-only 445 CSV подготовлен из historical Snapshot без семантической обработки. Необходим independent 1628 cohort и qualifying source packages; native employee bundle требует подготовки; live descriptions выключены; projection только inspection, executable mapping/approval отсутствуют.

REAL WINDOWS OPERATOR VALIDATION PASS относится к ранее подтверждённой пользовательской R3.1 сессии. Текущий новый CLI тестировался на Linux Python 3.12.14/Node v24.19.0, а не real Windows; требуется пользовательская training практика. Automated tests ранее не обнаружили search focus loss, long-content viewport issue, Windows readiness/cleanup behavior. Новые DOM/API checks не заменяют live browser/zoom/console QA.

Pipeline external/LLM calls = 0; Budibase/DEV/PROD writes = 0; real 1628 processing = 0. R4/publication не начаты. Подробности: reports/FINAL_SYSTEM_ACCEPTANCE_REPORT_RU.md, reports/operator/TEST_SUMMARY.json, reports/NEW_COHORT_OPERATOR_READINESS_MATRIX.csv; входная инструкция docs/QUICKSTART_RU.md.

## 2026-10-15 — FINAL VALIDATION: R3.1 PASS

**REAL WINDOWS OPERATOR VALIDATION — PASS.**

Пользователь подтвердил чистый retest исправленного checkpoint на реальной Windows-машине: startup PASS; readiness PASS; Ctrl+C cleanup PASS; освобождение портов 8000/5173 PASS; immediate restart PASS. Блокер Windows cleanup закрыт. Итоговый статус R3.1 повышен до **PASS** на основании пользовательского подтверждения от 2026-10-15 (19:14, Europe/Moscow).

Перед чистым retest пользователь обнаружил и вручную завершил старые процессы предыдущей `--setup` session и устранил stale runtime state. Это остатки предыдущей сессии, а не failure текущего cleanup fix. Ранее наблюдавшийся BACKEND_EXITED после ручного завершения backend остаётся ожидаемым child-death detection, NOT_A_DEFECT.

Окружение из ранее предоставленного operator evidence: Windows PowerShell, Python 3.11.9, Node v22.22.3. Точная версия Windows и browser/version для этого retest не предоставлены. Источник результата — прямое подтверждение пользователя; новые console logs к сообщению не приложены. Вывод относится к этой реально проверенной Windows-сессии, не ко всем конфигурациям Windows.

Эта запись отделена от automated Windows simulation/mocks и Linux subprocess tests. Windows-only tests, пропущенные в Linux, не объявляются выполненными. Сохранённые automated результаты: pytest 512 passed + 11 subtests, 5 skipped; frontend 31 passed; build PASS; prescale PASS; historical replay 0 authorized / 445 blocked. Эти тесты не являются основанием для real Windows PASS. Новая отдельная проверка browser viewport/zoom/console этим retest не заявляется. Ранее automation не обнаружила search focus loss, long-content viewport issue и Windows readiness/cleanup behavior; исторические evidence сохранены.

Изменены только финальные validation/documentation status в пяти запрошенных документах. Implementation bytes cleanup fix, бизнес-логика V6, policies, Snapshot, Description Authorization, GEO и Release/Budibase не изменены относительно `HSE_ESG_V6_PRODUCTIZATION_R3_1_CLEANUP_FIX_20261014.zip` (SHA256 `42f5848c2b4d1e96450a100c50a1d4a64b6e55d52205ffba0be306a361a587a3`). Код и тесты не менялись; повторные тесты для этой документальной правки не запускались.

External/LLM calls = 0; Budibase/DEV/PROD writes = 0; real 1628 processing = 0. R4 не начат. Работа остановлена после фиксации R3.1 PASS.

Предыдущие записи PASS_WITH_BLOCKERS / RETEST_REQUIRED ниже и в неизменённых historical test summaries/QA/defect register описывают состояние до этого retest и не задают текущий статус. Старые SHA256 manifests сохранены как evidence исходных checkpoints; для нового документационного архива используется новый внешний SHA256. Текущая запись имеет приоритет только для финального validation status, не изменяя исторические результаты.

---

## 2026-10-14 — R3.1 Windows cleanup follow-up (historical; superseded 2026-10-15)

Status: **PASS_WITH_BLOCKERS**. User Windows PowerShell / Python 3.11.9 / Node v22.22.3 retest confirmed startup, readiness and UI PASS, but Ctrl+C left launcher-owned python.exe on 8000 and node.exe on 5173. Manually stopping those processes freed both ports immediately. BACKEND_EXITED: 4294967295 was expected child-death detection, NOT_A_DEFECT. Exact Windows build, browser and setup path were not supplied.

The launcher now retains a private Windows Job handle for each owned tree. A stdin START gate prevents descendants from spawning until handle-based assignment succeeds. Explicit Python/console handlers request shutdown, including clearing the inherited process-local Ctrl+C ignore flag. Cleanup runs in finally, requests CTRL_BREAK for the owned group, waits for all Job members, escalates through TerminateJobObject only if necessary, waits again and checks loopback listeners. It never kills by port/name or discovers unrelated PIDs. Kill-on-close remains a crash backstop. Runtime errors retain chained tracebacks and inherited child logs. The exact cause of the original operator signal failure cannot be proven from supplied logs alone.

**WINDOWS FIX IMPLEMENTED + AUTOMATED REGRESSION PASS; REAL WINDOWS RETEST REQUIRED.** Linux orchestration/mocks and Windows-only tests do not constitute WINDOWS E2E PASS. Windows kernel/console tests are skipped here. No new visual browser validation is claimed. Prior automated tests had not detected the real Ctrl+C cleanup failure; earlier R3.1 evidence likewise records search focus loss, long-content viewport and Windows readiness/cleanup issues missed by automation.

Classification: **OPERATOR-FACING USABILITY / WINDOWS RUNTIME VALIDATION**. Keep separate from automated architecture validation, synthetic integration, historical 445 replay and real 1628 scale validation. Business logic, policies, Snapshot, Description Authorization, GEO and Release/Budibase are unchanged. Pipeline external/LLM calls, Budibase/DEV/PROD writes and real 1628 processing remain 0. R4 is not started.

Operator retest: run `py -3.11 .\scripts\start.py`, wait for READY, press Ctrl+C, wait for CLEANUP_TREE_STOPPED for both trees and CLEANUP_PORTS_FREE: 8000,5173, then immediately run the same command again. Required evidence: startup PASS, cleanup PASS, restart PASS. Keep the complete console log if any step fails. No ExecutionPolicy change or manual server startup is required.

Evidence: reports/r3_1_cleanup/ (before scripts, user reproduction JSON, automated logs, environment and invariants). Current test counts are in reports/R3_1_TEST_SUMMARY.json. Previous sections below are historical and do not override this current blocker.

# PRODUCTIZATION R3.1 — 2026-10-14

**PASS_WITH_BLOCKERS**. WINDOWS FIX IMPLEMENTED + AUTOMATED REGRESSION PASS; REAL WINDOWS RETEST REQUIRED. Browser viewport/zoom/console evidence pending. R3 remains PASS.


## PRODUCTIZATION R3.1 — 2026-10-14

OPERATOR-FACING USABILITY / WINDOWS RUNTIME VALIDATION. Status PASS_WITH_BLOCKERS: Windows fixes implemented, automated regression PASS; REAL WINDOWS RETEST REQUIRED. Actual user evidence: PowerShell, Python3.11.9, Node22.22.3; manual backend/frontend/UI PASS but launcher READINESS_TIMEOUT, temporary orphan 5173, missing Node traceback, search focus loss, long content overflow. Prior automated tests did not detect search focus loss, viewport overflow, or Windows readiness/cleanup. New tests: 500 pytest + 11 subtests; 1 Windows kernel test skipped; frontend31/build PASS; Linux real lifecycle PASS. Prescale PASS and historical0/445 unchanged. All v6 sources/policies/contracts byte-identical to R3. Real browser/zoom/console validation pending; no security workaround. Real source/LLM calls and Budibase/DEV/PROD writes0; real1628 processing0. R3 remains PASS. R3.1 is distinct from architecture/synthetic/historical/real-scale validation. See reports/PRODUCTIZATION_R3_1_REPORT_RU.md and reports/R3_1_OPERATOR_QA.md.

R4 / real1628 NOT STARTED.


## 2026-10-21 — WINDOWS LIVE VALIDATION HOTFIX02

PASS_PENDING_WINDOWS_HOTFIX02_REVALIDATION. User real Windows reproduction: UTF-8 artifact read as cp1251 at Snapshot after RFSD succeeded. Explicit text encodings audited across v6/src and scripts; native synthetic flow including candidate/cache retry validated with forced cp1251. CLI handoff now waits and propagates child exit code; no suppressed traceback. Real Windows exit-code root cause not asserted without local retest. Full evidence and minimal code-only update: reports/WINDOWS_LIVE_HOTFIX02_REPORT_RU.md and docs/WINDOWS_HOTFIX02_REVALIDATION_RU.md. Policies/semantics and packaged runtime preserved. Provider calls, publication writes, real 445/1628 = 0. No R4. Automated Linux simulations are distinct from REAL WINDOWS OPERATOR VALIDATION.


## 2026-10-21 — HOTFIX03 safe Yandex auth diagnostics

HOTFIX02 real Windows intended defects confirmed PASS by user: verify, exit 0/1, RFSD, UTF-8, native one-company E2E, Dadata cache requested0/cached1, QG failures [], candidate/projection. Remaining Yandex AUTH_FAILED is independent. HOTFIX03 exposes exact HTTP 401/403 and closed-vocabulary error class without raw response or credentials. Status PASS_PENDING_WINDOWS_HOTFIX03_REVALIDATION; credential/access problem NOT CLAIMED FIXED. No live provider calls by implementation assistant; no DEV/PROD/Budibase writes or real 445/1628 processing. See reports/WINDOWS_LIVE_HOTFIX03_REPORT_RU.md.
