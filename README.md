# HSE ESG CSV Pipeline V6 — Phase 11 / PRODUCTIZATION R2

Самостоятельный локальный Control Center: React + TypeScript → FastAPI read API → существующий V6 → SQLite и immutable artifacts. Runtime не требует ChatGPT/OpenAI. Статус R2: **PASS_WITH_BLOCKERS — browser visual QA заблокирована средой**.

Из распакованного `workspace`, Python 3.11+ и Node 20.19+:

```bash
python scripts/start.py --setup
```

Далее: `python scripts/start.py`. UI: http://127.0.0.1:5173 . Ctrl+C останавливает серверы. Повторный запуск сохраняет историю. Проверено на Linux/Python 3.12; Windows не проверена.

Разрешённое сквозное упражнение (в другом терминале):

```bash
.venv/bin/python scripts/control.py e2e
```

Оно создаёт явно synthetic V6 run до Snapshot/Authorization и отдельно повторяет pinned 445 corpus без генерации. Runs показывает историю и parent/retry связи. Company viewer принимает Run scope для synthetic snapshot. Пустой scope показывает исторический корпус.

Начните с `PROJECT_STATUS.md`, `docs/RUNBOOK.md` и `reports/PRODUCTIZATION_R2_REPORT_RU.md`. `CURRENT_BASELINE.json` сохранён без изменений. Один V6 core в `v6/`; historical ZIP не изменены. Новые операционные модули не заменяют business logic.

Real 1628 processing = NOT PERFORMED. R2 не включает live collection/generation, Release approval/publication, Budibase/DEV/PROD writes или production deployment. API имеет только read routes; локальные разрешённые действия — через CLI.

## R3 pre-scale

From this workspace: `.venv/bin/python scripts/control.py prescale`. Offline fixture checks plus append-only synthetic and historical runs; never real 1628 or generation. Outputs reports/R3_PRESCALE_READINESS.json and R3_PROVENANCE_AUDIT.json. Diagnostics shows category readiness and blocks stale code/registry reports. See reports/PRODUCTIZATION_R3_REPORT_RU.md for limits and the explicit implementation delta.
