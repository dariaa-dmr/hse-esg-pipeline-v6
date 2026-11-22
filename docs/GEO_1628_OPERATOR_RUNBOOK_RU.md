# Будущий операторский SPARK GEO run 1628

**NOT YET EXECUTED BY DESIGN.** Поставка зарегистрирована только как файл: `spark_daromiasnikova.zip`, 16 390 188 bytes, SHA256 `1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf`. Исходный attachment reference и artifact ID — `reports/operator/FUTURE_INPUTS.json`. В этой задаче содержимое реального ZIP не парсилось и raw audit 1628 не выполнялся.

Блокер: подготовьте независимый authoritative список 1628 INN в `data/incoming/cohort_1628.csv` (заголовок `inn` или `INN`, необязательный `name`/`CompanyName`). Не выводите expected cohort из того же SPARK ZIP: такая сверка не обнаружит отсутствующих компаний. Источник списка, дата, количество и SHA должны быть сохранены оператором. PROD не запрашивался и не изменялся. Совпадение с текущим PROD пока не установлено.

После учебной практики, из PowerShell в workspace:

```powershell
py -3.11 .\scripts\control.py geo-enrichment --input ".\runtime\artifacts\1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf\spark_daromiasnikova.zip" --cohort ".\data\incoming\cohort_1628.csv" --expected-count 1628 --target PROD --shadow --preflight-only
```

Проверьте Run → operator_preflight: число компаний, обе method coverage, complete pairs, missing/extra INN, duplicate files, identity mismatches, malformed/unexpected XML. Для продолжения все должны удовлетворять native audit PASS. XSD semantic validation не заявляется: текущий audit проверяет raw shape. Исправляйте поставку с подтверждением источника, не отключайте checks и не удаляйте mismatches ради PASS.

Затем отдельным явным действием оператора:

```powershell
py -3.11 .\scripts\control.py geo-enrichment --input ".\runtime\artifacts\1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf\spark_daromiasnikova.zip" --cohort ".\data\incoming\cohort_1628.csv" --expected-count 1628 --target PROD --shadow
```

`--target PROD --shadow` не пишет в PROD. Native Phase10 V2/Phase11 V2 сохраняют правила: LegalAddress → только REGISTRATION; eligible structural branch/subdivision → OPERATION candidate; subsidiary/coowner не становятся parent OPERATION; HQ только при explicit qualifying evidence, иначе UNKNOWN. UNKNOWN ≠ FALSE. Identity CSV адаптера не выдумывает taxonomy, URLs или географию.

Сохраните итоговый Run ID; Dashboard → Companies/Review этого Run; QG и candidate по QUICKSTART. При REVIEW изучайте причины и provenance, не публикуйте. При technical failure — FAILURE_RECOVERY_GUIDE_RU.md. Реальные timings, memory, coverage и quality 1628 будут измерены только вашим будущим запуском; текущая поставка этого не доказывает.
