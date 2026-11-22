# Будущий operator workflow известного cohort 445

**NOT YET EXECUTED BY DESIGN.** Existing historical authorization replay отдельно проверяет 0 authorized / 445 blocked; он не является новым операторским enrichment run.

Подготовлен `data/incoming/cohort_445_identity_only.csv`: 445 строк INN и preferred name из исторического immutable Snapshot; leading zeros сохранены. Provenance и SHA — `reports/operator/COHORT_445_INPUT_PREPARATION.json`. Никакие historical geography/taxonomy/finance fields не перенесены как verified input. Этот CSV пригоден для identity-only shadow, но не обещает полноту enrichment.

Изучите `reports/NEW_COHORT_OPERATOR_READINESS_MATRIX.csv`. Для полного текущего supported workflow понадобятся квалифицированные source rows taxonomy/URLs, Dadata response bundle, SPARK GEO или raw GEO contour, local RFSD catalog/partitions, native employees observations. Нет общего raw employee importer; live description generation выключена. Отсутствующие данные остаются UNKNOWN/REVIEW.

Preflight:

```powershell
py -3.11 .\scripts\control.py cohort-shadow --input ".\data\incoming\cohort_445_identity_only.csv" --expected-count 445 --target PROD --target-year 2025 --shadow --preflight-only
```

Будущий операторский запуск (не выполнялся ассистентом):

```powershell
py -3.11 .\scripts\control.py cohort-shadow --input ".\data\incoming\cohort_445_identity_only.csv" --expected-count 445 --target PROD --target-year 2025 --shadow
```

Эта команда обработает только supplied identity-only evidence. Для обогащённого input укажите новый V6 CSV и дополнительные `--dadata-bundle`, `--spark-geo`, `--rfsd-catalog`, `--employees-policy`, одинаковые в preflight/run; форматы и ограничения — OPERATOR_GUIDE_RU.md. Taxonomy допускает несколько source rows на INN, expected-count считает unique INN. Не подставляйте synthetic fixtures в реальную поставку.

Далее сохраните Run ID, просмотрите Companies/Review в точном scope, provenance, QG, candidate manifest. Technical QG REVIEW не даёт publication approval. Projection inspection — только read-only пакет проверки. DEV/PROD mapping/verification/approval требуют отдельной задачи. Остановитесь до записи.
