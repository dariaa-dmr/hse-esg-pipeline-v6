# WINDOWS LIVE VALIDATION HOTFIX 01 — 2026-10-21

Статус: PASS_PENDING_WINDOWS_HOTFIX_REVALIDATION. Автоматические Linux проверки Windows API seam не являются real Windows PASS.

## Обновление существующей установки без потери cache/vault

Остановите launcher через Ctrl+C. Распакуйте новый cumulative ZIP в ОТДЕЛЬНУЮ папку. Не распаковывайте его runtime поверх вашего рабочего runtime: там уже находятся ваш encrypted vault, успешный Dadata cache и registry. Для установленной версии f19ba087... достаточно заменить ровно три implementation-файла. В PowerShell, находясь в вашей существующей рабочей папке workspace:

```powershell
$hotfix = Read-Host 'Полный путь к workspace из распакованного HOTFIX01'
if (!(Test-Path "$hotfix\v6\src\esg_pipeline\windows_secret_input.py")) { throw 'Неверная папка HOTFIX01' }
$backup = Join-Path $PWD ('hotfix01_code_backup_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backup -ErrorAction Stop | Out-Null
Copy-Item .\v6\src\esg_pipeline\live_providers.py $backup -ErrorAction Stop
Copy-Item .\v6\src\esg_pipeline\productization.py $backup -ErrorAction Stop
Copy-Item "$hotfix\v6\src\esg_pipeline\live_providers.py" .\v6\src\esg_pipeline\live_providers.py -Force -ErrorAction Stop
Copy-Item "$hotfix\v6\src\esg_pipeline\productization.py" .\v6\src\esg_pipeline\productization.py -Force -ErrorAction Stop
Copy-Item "$hotfix\v6\src\esg_pipeline\windows_secret_input.py" .\v6\src\esg_pipeline\windows_secret_input.py -Force -ErrorAction Stop
```

Не копируйте `.venv`, `runtime`, `data/incoming` из нового ZIP поверх действующей установки. Не удаляйте orphan RFSD, registry, success.json или inflight.json. Ваш existing runtime сохраняет paid-response cache. Read-Host выше запрашивает только путь, НЕ секрет.

## Проверка защищённого ввода

В обычном интерактивном Windows PowerShell/Windows Terminal; без перенаправления ввода. Credentials не добавляются аргументами. Ввод не отображается, включая звёздочки; это ожидаемо. Enter подтверждает; Ctrl+C отменяет ввод. Можно вставить значение через стандартную вставку терминала. Console mode восстанавливается при выходе. Ошибка отсутствия console блокирует ввод, plaintext fallback отсутствует. Глобальный ExecutionPolicy не менять.

Для существующего vault НЕ вызывайте init повторно. Если проверяется отдельная новая установка без vault, сначала:

```powershell
py -3.11 .\scripts\control.py secrets init
```

В действующей установке при необходимости повторной проверки ввода введите ТЕ ЖЕ значения credentials, чтобы namespace cache не поменялся:

```powershell
py -3.11 .\scripts\control.py secrets set dadata.api_key
py -3.11 .\scripts\control.py secrets set dadata.secret
py -3.11 .\scripts\control.py secrets set yandexgpt.api_key
py -3.11 .\scripts\control.py secrets set yandexgpt.folder_id
py -3.11 .\scripts\control.py provider-status
```

Сохранены encrypted SecretVault и HSE_ESG_SECRETS_MASTER_KEY. Init/set/master prompts используют один Windows-safe input helper. Значения не проходят через subprocess, command-line arguments, stdout/stderr или plaintext temp files. Real vault не передавайте в чат и не добавляйте в checkpoint.

## Безопасный повтор того же one-company run

Используйте тот же existing runtime, неизменённый INN CSV, те же credentials, target-year и request-revision (по умолчанию default). Не передавайте новый --request-revision. При этих условиях successful Dadata response из предыдущего failed run должен быть cached, requested=0 для Dadata. Обновление кода не меняет request/cache contract.

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow --preflight-only
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow *> .\runtime\one_company_hotfix01.txt
$LASTEXITCODE
Get-Content .\runtime\one_company_hotfix01.txt -Raw
```

Это повтор high-level command, поскольку предыдущий сбой возник до создания полного native Run/request и `retry --run-id` может ещё не иметь необходимых pinned refs. Существующий успешный provider cache используется независимо от native run_id. При отсутствии successful cache автоматический платный запрос возможен по прежнему контракту; не удаляйте cache для troubleshooting.

Проверьте: RFSD registration без UNREGISTERED_PATH_EXISTS; dadata requested=0, cached=1; QG не FAIL. Yandex остаётся zero-call при пустой Authorization; непустая Authorization может впервые разрешить платный вызов Yandex при этом пользовательском retest. Нельзя требовать Yandex zero-call после разрешения как доказательство ошибки. Публикация остаётся NOT_AUTHORIZED, описание NEEDS_REVIEW/UNPUBLISHED либо блокируется/rejected native validator.

Финальная real Windows revalidation должна подтвердить readable prompts, hidden input/paste, безопасную отмену Ctrl+C, configured status, повтор one-company через RFSD и reuse Dadata cache. Не передавайте значения credentials. Real 1628/445 и DEV/PROD/Budibase writes не входят в этот hotfix.
