# Operator training checklist (English edition)

Source fixtures: `validation/operator_training/cohort.csv`, `spark_training.zip` (four synthetic companies) and `SHA256SUMS.json`. These are **not real source data or LLM generation**. Automated tests do not replace the required Windows operator practice.

- [ ] Startup/readiness, UI `127.0.0.1:5173`, correct runtime.
- [ ] `control.py import --input .\validation\operator_training\spark_training.zip` registers opaque bytes.
- [ ] `control.py geo-enrichment --input .\validation\operator_training\spark_training.zip --cohort .\validation\operator_training\cohort.csv --expected-count 4 --shadow --preflight-only` is PASS.
- [ ] `py -3.11 .\scripts\control.py training --shadow` returns `SUCCEEDED_WITH_REVIEW` and the Run ID is retained.
- [ ] Dashboard / Companies for this Run shows four companies; the leading zero of INN `0123456789` survives.
- [ ] SIMPLE: REGISTRATION evidence; MULTI: two OPERATION facts; UNKNOWN: no legal evidence; REVIEW: ambiguous branch. HEADQUARTERS is UNKNOWN for all four, not guessed.
- [ ] Company details display Snapshot, provenance and Authorization; SOURCE_REPORTED is not VERIFIED.
- [ ] Review Queue retains reasons without automatic adjudication.
- [ ] Artifacts expose SHA and producer/consumer lineage; long branches expand and collapse.
- [ ] Terms (`?`) searches Shadow, Retry, QG and Release Candidate.
- [ ] Simulated error: `py -3.11 .\scripts\control.py training --shadow --simulate-failure` returns a failure and preserves full traceback.
- [ ] Inspect the failed Run via `py -3.11 .\scripts\control.py inspect` or Runs; retry with `py -3.11 .\scripts\control.py retry --run-id "RUN_..." --shadow`. Old FAILED run remains, parent lineage points to it.
- [ ] New Run quality gate is REVIEW without technical failures; candidate and projection inspection exist; Releases show candidate SHA.
- [ ] Budibase `planned_writes` remains empty; no publication authorization or write controls.
- [ ] Stop launcher with Ctrl+C; verify port cleanup and immediate restart.

Proceed to [GEO_1628_OPERATOR_RUNBOOK.md](GEO_1628_OPERATOR_RUNBOOK.md) only after training. Do not start a real cohort without independent INN list and source verification. This checklist itself does not attest a live Windows retest of the new CLI.
