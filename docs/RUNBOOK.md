## Operator handoff — 2026-10-16

Текущий self-service вход: [QUICKSTART_RU.md](QUICKSTART_RU.md). Затем [OPERATOR_GUIDE_RU.md](OPERATOR_GUIDE_RU.md) и [FAILURE_RECOVERY_GUIDE_RU.md](FAILURE_RECOVERY_GUIDE_RU.md). Реальные 1628/445 намеренно не запускались; status PASS_WITH_OPERATOR_BLOCKERS отражён в reports/FINAL_SYSTEM_ACCEPTANCE_REPORT_RU.md. Более ранние разделы ниже сохраняют исторический контекст.

## 2026-10-14 — R3.1 Windows cleanup follow-up (current)

Status: **PASS_WITH_BLOCKERS**. User Windows PowerShell / Python 3.11.9 / Node v22.22.3 retest confirmed startup, readiness and UI PASS, but Ctrl+C left launcher-owned python.exe on 8000 and node.exe on 5173. Manually stopping those processes freed both ports immediately. BACKEND_EXITED: 4294967295 was expected child-death detection, NOT_A_DEFECT. Exact Windows build, browser and setup path were not supplied.

The launcher now retains a private Windows Job handle for each owned tree. A stdin START gate prevents descendants from spawning until handle-based assignment succeeds. Explicit Python/console handlers request shutdown, including clearing the inherited process-local Ctrl+C ignore flag. Cleanup runs in finally, requests CTRL_BREAK for the owned group, waits for all Job members, escalates through TerminateJobObject only if necessary, waits again and checks loopback listeners. It never kills by port/name or discovers unrelated PIDs. Kill-on-close remains a crash backstop. Runtime errors retain chained tracebacks and inherited child logs. The exact cause of the original operator signal failure cannot be proven from supplied logs alone.

**WINDOWS FIX IMPLEMENTED + AUTOMATED REGRESSION PASS; REAL WINDOWS RETEST REQUIRED.** Linux orchestration/mocks and Windows-only tests do not constitute WINDOWS E2E PASS. Windows kernel/console tests are skipped here. No new visual browser validation is claimed. Prior automated tests had not detected the real Ctrl+C cleanup failure; earlier R3.1 evidence likewise records search focus loss, long-content viewport and Windows readiness/cleanup issues missed by automation.

Classification: **OPERATOR-FACING USABILITY / WINDOWS RUNTIME VALIDATION**. Keep separate from automated architecture validation, synthetic integration, historical 445 replay and real 1628 scale validation. Business logic, policies, Snapshot, Description Authorization, GEO and Release/Budibase are unchanged. Pipeline external/LLM calls, Budibase/DEV/PROD writes and real 1628 processing remain 0. R4 is not started.

Operator retest: run `py -3.11 .\scripts\start.py`, wait for READY, press Ctrl+C, wait for CLEANUP_TREE_STOPPED for both trees and CLEANUP_PORTS_FREE: 8000,5173, then immediately run the same command again. Required evidence: startup PASS, cleanup PASS, restart PASS. Keep the complete console log if any step fails. No ExecutionPolicy change or manual server startup is required.

Evidence: reports/r3_1_cleanup/ (before scripts, user reproduction JSON, automated logs, environment and invariants). Current test counts are in reports/R3_1_TEST_SUMMARY.json. Previous sections below are historical and do not override this current blocker.

# V6 operator runbook — R3.1

## Install and start
Unpack to a writable local directory, keep the complete workspace. Python 3.11+ and Node 20.19+ must be installed. Tested Linux/Python 3.12. Windows fixes implemented with automated regression; real Windows retest required. Package-registry access is needed during setup; application operation is local.

```bash
python scripts/start.py --setup
```

This creates `.venv`, installs `requirements.lock.txt` (transitive exact versions), runs `npm ci` using `package-lock.json`, builds frontend, verifies baseline and initializes the existing registry. It never auto-replays or generates data. HTTP readiness checks cover backend, frontend and proxy. Readiness identifies the failing backend/frontend/proxy check; expected startup errors are readable without a raw traceback.

```bash
python scripts/start.py
```

UI http://127.0.0.1:5173 ; read API http://127.0.0.1:8000/docs . These addresses refer to the machine running the launcher. Do not expose them publicly. Ctrl+C (or SIGTERM on Linux) stops both process groups. Restart with the same command. A second launcher is rejected without stopping the first. Do not delete lock files: the operating system releases a crashed owner's lock.

## Local runs and inspection
Use `.venv/bin/python` on Linux; Windows equivalent `.venv\Scripts\python.exe` (unverified).

```bash
.venv/bin/python scripts/control.py verify
.venv/bin/python scripts/control.py diagnostics
.venv/bin/python scripts/control.py inspect
.venv/bin/python scripts/control.py e2e
.venv/bin/python scripts/control.py replay
.venv/bin/python scripts/control.py inspect --run-id RUN_ID
.venv/bin/python scripts/control.py replay --parent-run-id RUN_ID
```

`e2e` uses named synthetic inputs under validation/operational, existing V6 functions through Snapshot, a linked input-only authorization run, and separate 445 historical replay. It rejects network connections. No text generation. The returned IDs locate actual runs in Control Center. `csv-shadow --input validation/operational/synthetic_linked.csv` is available after exercise creates the fixture. Arbitrary paths and raw real bulk are not exposed by the R2 CLI. Existing bulk intake library/tests remain intact for a future separately authorized task.

Runs: inspect statuses, stage attempt, input/output bindings, checks, error and linked retry runs. Companies/Review: optional Run scope; use authorization child run ID to see its pinned synthetic Snapshot and ledger. Empty scope uses the historical 445. Artifacts: inspect integrity status and producer/consumers. Diagnostics: baseline, paths, dependencies, incomplete runs, failed hashes and quality checks. Release/Budibase remain read-only and NOT_AUTHORIZED.

## FAILED, REVIEW and WAITING
FAILED is technical/gate failure: inspect stage error, QG and `runtime/runs/.../reports/failure.txt` when produced by the generic orchestrator. Fix input/config in a new input/version, then create a linked retry; never edit old outputs. REVIEW is policy information, not automatic technical failure. UNKNOWN is absence of sufficient evidence, not FALSE. WAITING_INPUT blocks dependent stages, recorded as SKIPPED with FAILED_OR_WAITING_DEPENDENCY; it is shown as a blocked dependency, not successful work. SOURCE_REPORTED is never VERIFIED. Authorization restrictions remain unchanged.

## Crash / stale-run recovery
1. Stop the active local CLI operator and any directly launched development stage. Inspect `control.py diagnostics` and `inspect --run-id RUN_ID`. RUNNING/PENDING means incomplete or active; age alone does not prove a crash.
2. The supported CLI takes an exclusive operator lock. It rejects reconciliation while another supported command is executing. There is no automatic partial-stage resume.
3. After verifying the owner is stopped:

```bash
.venv/bin/python scripts/control.py reconcile --run-id RUN_ID --reason "Process terminated; outputs inspected; no resume"
.venv/bin/python scripts/control.py replay --parent-run-id RUN_ID
```

Recovery atomically records the prior run/stage state and reason as a RUN quality check, then marks incomplete stages/run FAILED. Completed stages and all outputs remain unchanged. Retry is a new run with parent relation. Re-running reconciliation on a terminal run is rejected. Orphan partial files remain for diagnosis and are not reused. For synthetic CSV chain retry use `csv-shadow ... --parent-run-id RUN_ID`. A failed production cohort must not be substituted with historical replay.

## Diagnostics and artifact verification
Missing/corrupted artifact metadata remains inspectable; content download returns 503/409. Preserve damaged bytes, isolate the workspace, and restore an entire consistent backup or create a corrected new attempt. Never edit SHA256 in SQLite to hide corruption. Registry unavailable gives explicit 503; read-only permissions block launcher operational startup. Fix filesystem permissions only when you understand the cause. If ports 8000/5173 are occupied, stop the intended existing owner; do not kill unknown processes. `V6_WORKSPACE` must match the launcher root or be unset. Backend/frontend unexpected exit stops the sibling and preserves failure logs on the terminal.

## Backup
Stop launcher and all operator commands. Copy the whole workspace to a new dated directory (including runtime, data, CURRENT_BASELINE.json, validation, docs and reports). Keep SQLite together with any WAL/SHM files in this stopped-state copy. Recreate caches/dependencies using setup if omitted. Verify baseline and Diagnostics after restoring. Do not backup a live registry by copying only its main .sqlite file.

Never manually delete/edit: historical ZIP, CURRENT_BASELINE.json, immutable input, registered runtime artifacts, run/attempt folders, registry rows or hashes. `.venv`, node_modules and frontend dist can be rebuilt after shutdown; they are excluded from checkpoints.

## Reproduce checks
```bash
PYTHONPATH=v6/src:.:v6/tests .venv/bin/python -m pytest v6/tests tests -q
python scripts/check_operations.py --setup
cd app/frontend
npm test
npm run build
```
`check_operations.py` uses one process namespace for localhost checks, verifies competing startup rejection, stop/restart and unchanged logical registry. Browser QA must be performed separately in an allowed browser; see reports/R2_BROWSER_QA.md. No browser PASS is claimed in this checkpoint.

## R3.1 Windows operator flow

Use Windows PowerShell, Python3.11, Node22 LTS; npm.cmd is selected automatically. No global ExecutionPolicy changes. From the extracted `workspace` directory:

```powershell
py -3.11 .\scripts\start.py --setup
```

Setup builds the new UI and starts the servers. Stop with Ctrl+C. Repeat normal startup:

```powershell
py -3.11 .\scripts\start.py
```

Expected READY: http://127.0.0.1:5173. NODE_MISSING/NPM_MISSING: repair installation and reopen PowerShell. PORT_OCCUPIED: stop the known listener yourself; launcher never kills unrelated processes. *_EXITED identifies the server; *_CHECK_FAILED identifies backend/frontend/proxy readiness. Loopback health bypasses system proxies without changing global settings. On Windows a private Job supervisor owns launched descendants; failed readiness/Ctrl+C cleans owned trees. If WINDOWS_CHILD_SETUP_FAILED occurs, no child should be launched; save the diagnostic. Do not change execution policy or kill processes by name to work around it.

Real Windows retest required: normal launch, Ctrl+C, immediate repeat. Record OS/browser versions and setup path. Terms drawer stays on the current page. Search input remains editable during requests, with an explicit updating message. Nested data scroll inside expanded branches; tables scroll within cards. App has no nested URL routing: refresh returns Dashboard; Back/Forward are not application page navigation. Publication and Budibase remain read-only. See reports/R3_1_OPERATOR_QA.md for pending zoom and console checks.


### Windows HOTFIX02 (2026-10-21)

For an existing HOTFIX01 installation use docs/WINDOWS_HOTFIX02_REVALIDATION_RU.md: hash-checked code-only replacement, preserving runtime/cache/vault. Encoding audit and exit-code evidence: reports/win_hotfix02/. Real Windows revalidation remains pending.
