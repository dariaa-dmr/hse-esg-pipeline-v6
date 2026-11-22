# Windows HOTFIX03 — code-only upgrade и Yandex retest

Изменены только live_providers.py и live_workflow.py. Исправление даёт диагностику, не исправляет credentials/IAM/access. Endpoint/native Api-Key/modelUri/payload/retries/authorization остаются прежними.

1. Остановите активный launcher и cohort-run. Распакуйте HOTFIX03 отдельно. В PowerShell откройте СУЩЕСТВУЮЩИЙ workspace HOTFIX02. Не копируйте runtime из ZIP, не удаляйте provider_cache, не переинициализируйте vault, не меняйте master key или request revision. В новом ZIP runtime/provider_cache намеренно отсутствует.
2. Выполните блок ниже. Он спрашивает только путь к распакованному workspace, не credentials. Проверяет оба файла до записи; неизвестные локальные изменения блокируют обновление. Создаёт backup только кода, затем заменяет два файла.

```powershell
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path (Read-Host 'Полный путь к workspace из HOTFIX03')).Path
$target = (Get-Location).Path
if ($source -eq $target) { throw 'Нужны разные папки' }
if (!(Test-Path '.\.venv\Scripts\python.exe') -or !(Test-Path '.\runtime')) { throw 'Перейдите в существующий workspace HOTFIX02' }
$manifest = Get-Content -LiteralPath (Join-Path $source 'reports\win_hotfix03\CODE_UPDATE_MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$allowed = @('v6/src/esg_pipeline/live_providers.py','v6/src/esg_pipeline/live_workflow.py')
if ($manifest.base_sha256 -ne '1ba5f847dab15eb96ce6fce40c778f38486a1eca71730de85e3eb6082eaf19b9' -or $manifest.files.Count -ne 2) { throw 'Wrong base/manifest' }
foreach ($item in $manifest.files) {
    if ($item.path -notin $allowed) { throw 'Unexpected update path' }
    $src = Join-Path $source $item.path
    $dst = Join-Path $target $item.path
    if ((Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash -ne $item.after_sha256) { throw ('Source hash mismatch: '+$item.path) }
    $actual = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash
    if ($actual -ne $item.before_sha256 -and $actual -ne $item.after_sha256) { throw ('Current file mismatch: '+$item.path) }
}
$backup = Join-Path $target ('hotfix03_code_backup_'+(Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backup | Out-Null
foreach ($item in $manifest.files) {
    $dst = Join-Path $target $item.path
    Copy-Item -LiteralPath $dst -Destination (Join-Path $backup (Split-Path $dst -Leaf))
    Copy-Item -LiteralPath (Join-Path $source $item.path) -Destination $dst -Force
    if ((Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash -ne $item.after_sha256) { throw 'Post-copy hash mismatch' }
}
& .\.venv\Scripts\python.exe .\scripts\control.py verify
$verifyExit = $LASTEXITCODE
if ($verifyExit -ne 0) { throw "Verify exit=$verifyExit" }
```

## Один command для Yandex description retest

В том же workspace, с существующим vault/cache и завершённым ONE-COMPANY native run. Следующая строка спросит только run_id (скопируйте его из успешного native run/Control Center). Не используйте acquisition run_id и не вводите новый INN. Это existing description-test, не новый cohort-run; Dadata не вызывается. Нет изменения revision/cache policy.

```powershell
& .\.venv\Scripts\python.exe .\scripts\control.py description-test --run-id (Read-Host 'Run ID завершенного one-company native run') --shadow
```

В stdout JSON теперь есть provider_events. Ищите event:

```json
{"provider":"yandexgpt","status":"AUTH_FAILED","http_status":401}
```

либо http_status=403. По существующей форме events могут быть attempt/cache_key и финальное событие; это не два HTTP вызова. Counter requested показывает число вызовов. При распознанном structured code 16/7 или UNAUTHENTICATED/PERMISSION_DENIED появляется provider_error_class с одним из этих двух фиксированных значений. Отсутствие класса нормально; статус HTTP остаётся точным. Message/details/raw body/headers/folder_id не выводятся и не сохраняются.

401/403: requested=1, failed=1, retried=0, если Authorization разрешает и нет successful cache. При successful cache будет CACHED без live запроса; не удаляйте cache для принудительного теста. При отсутствии разрешения — zero-call. Timeout/ambiguous outcome по-прежнему fail-closed; intent не сбрасывать вручную. Реальный provider request этой командой выполняется только пользователем локально, если existing authorization/cache contract его допускает.

Description-test сохраняет прежнее поведение candidate/projection dry-run; публикация NOT_AUTHORIZED, DEV/PROD/Budibase writes=0. Успешный exit всего description-test не означает успешную аутентификацию Yandex: проверяйте providers и provider_events. При необходимости сразу после команды сохраните `$ret = $LASTEXITCODE`.

Передайте только обезличенный provider_events/counters. Vault/keys/folder_id/.env не отправляйте. Реальная credential/access проблема не считается решённой по результатам этого hotfix.
