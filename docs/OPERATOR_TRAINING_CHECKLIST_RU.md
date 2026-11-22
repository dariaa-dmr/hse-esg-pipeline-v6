# Учебная практика перед реальными cohorts

Учебный набор: `validation/operator_training/cohort.csv` и `spark_training.zip`, 4 synthetic компании. Хеши — SHA256SUMS.json. Ни реальных источников, ни LLM. Выполните QUICKSTART и отмечайте результат сами — автоматические tests не заменяют эту Windows практику.

- [ ] Startup/readiness, UI `127.0.0.1:5173`, корректный runtime.
- [ ] `control.py import --input .\validation\operator_training\spark_training.zip` регистрирует opaque bytes.
- [ ] `control.py geo-enrichment --input .\validation\operator_training\spark_training.zip --cohort .\validation\operator_training\cohort.csv --expected-count 4 --shadow --preflight-only` — PASS.
- [ ] `py -3.11 .\scripts\control.py training --shadow` — SUCCEEDED_WITH_REVIEW, Run ID сохранён.
- [ ] Dashboard → Companies этого Run: 4 компании. Leading zero у 0123456789 сохранён.
- [ ] SIMPLE: REGISTRATION evidence; MULTI: 2 OPERATION facts; UNKNOWN: отсутствие legal evidence; REVIEW: неоднозначная branch. HQ UNKNOWN во всех 4, не guessed.
- [ ] В Company открыты Snapshot, provenance, Authorization. SOURCE_REPORTED не принят за VERIFIED.
- [ ] Review Queue показывает причины. Никакой автоматической adjudication.
- [ ] В Artifacts проверены SHA и producer/consumers, длинная branch листается и сворачивается.
- [ ] `? Terms` ищет Shadow / Retry / QG / Release Candidate.
- [ ] Учебный сбой: `py -3.11 .\scripts\control.py training --shadow --simulate-failure` возвращает ошибку. Это ожидаемо; полный traceback сохраняется.
- [ ] Найдите failed Run: `py -3.11 .\scripts\control.py inspect` или Runs. Выполните `py -3.11 .\scripts\control.py retry --run-id "RUN_..." --shadow`. Старый FAILED сохранён, parent указывает на него.
- [ ] QG нового Run — REVIEW без technical failures; candidate и projection inspection создаются по QUICKSTART. Candidate SHA виден в Releases.
- [ ] Budibase planned_writes пуст, публикация не разрешена, write controls отсутствуют.
- [ ] Ctrl+C launcher → CLEANUP_PORTS_FREE → immediate restart.

После этого перейдите к GEO_1628_OPERATOR_RUNBOOK_RU.md. До наличия независимого cohort и проверки источников реальный запуск не начинайте. Эта инструкция сама по себе не объявляет real Windows retest нового CLI выполненным.
