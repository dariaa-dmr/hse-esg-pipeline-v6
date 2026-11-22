# HOTFIX02 — минимальное обновление существующей Windows установки

Статус до пользовательского retest: PASS_PENDING_WINDOWS_HOTFIX02_REVALIDATION.
Windows PowerShell, Python 3.11. Не менять ExecutionPolicy. Не удалять и не пересоздавать runtime, registry, cache, vault или .venv. HSE_ESG_SECRETS_MASTER_KEY и credentials остаются прежними. Повторный secrets init не нужен.

## 1. Замена только кода

Остановите текущий launcher через Ctrl+C и дождитесь завершения текущего cohort-run. Распакуйте новый ZIP в ОТДЕЛЬНУЮ папку. В PowerShell перейдите в СУЩЕСТВУЮЩИЙ workspace HOTFIX01 (там находятся scripts, v6, runtime, .venv).

Следующий блок спросит только путь к новому распакованному workspace, не секрет. Сначала проверит все SHA, затем сохранит backup только кода и скопирует строго перечисленные 20 файлов. При неизвестных локальных изменениях остановится. Повтор после частичного копирования допустим: after SHA также принимается. Политики/runtime/data/app/.venv не копируются.

```powershell
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path (Read-Host 'Полный путь к workspace из распакованного HOTFIX02')).Path
$target = (Get-Location).Path
if ($source -eq $target) { throw 'Нужны две разные папки' }
if (!(Test-Path '.\runtime') -or !(Test-Path '.\.venv\Scripts\python.exe')) { throw 'Перейдите в существующий workspace HOTFIX01' }
$manifest = Get-Content -LiteralPath (Join-Path $source 'reports\win_hotfix02\CODE_UPDATE_MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.source_sha256 -ne '983d903a209995689d11ad31e80a0ea1a71d6676fbe0e793f4d7954a945f6383') { throw 'Неверный base checkpoint' }
foreach ($item in $manifest.files) {
    if ($item.path -notmatch '^(scripts/[A-Za-z0-9_]+\.py|v6/src/esg_pipeline/[A-Za-z0-9_]+\.py|v6/WIN_HOTFIX02_ENCODING_DELTA\.json)$') { throw ('Недопустимый update path: ' + $item.path) }
    $src = Join-Path $source $item.path
    $dst = Join-Path $target $item.path
    if ((Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash -ne $item.after_sha256) { throw ('Source hash mismatch: ' + $item.path) }
    if (Test-Path -LiteralPath $dst) {
        $actual = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash
        if (($actual -ne $item.before_sha256) -and ($actual -ne $item.after_sha256)) { throw ('Local file differs from HOTFIX01: ' + $item.path) }
    } elseif ($null -ne $item.before_sha256) { throw ('Missing current file: ' + $item.path) }
}
$backup = Join-Path $target ('hotfix02_code_backup_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
foreach ($item in $manifest.files) {
    $src = Join-Path $source $item.path
    $dst = Join-Path $target $item.path
    if (Test-Path -LiteralPath $dst) {
        $saved = Join-Path $backup $item.path
        New-Item -ItemType Directory -Path (Split-Path $saved) -Force | Out-Null
        Copy-Item -LiteralPath $dst -Destination $saved
    }
    Copy-Item -LiteralPath $src -Destination $dst -Force
    if ((Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash -ne $item.after_sha256) { throw ('Post-copy hash mismatch: ' + $item.path) }
}
& .\.venv\Scripts\python.exe .\scripts\control.py verify
$verifyExit = $LASTEXITCODE
if ($verifyExit -ne 0) { throw "verify failed: $verifyExit" }
```

## 2. Exit-code retest без провайдеров

Ниже проверяются оба пути: обычный py с .venv handoff и прямой interpreter. Missing input должен дать traceback и ненулевой код, без acquisition. Ничего не удаляется. `$LASTEXITCODE` записывается СРАЗУ после Python, до любых других native commands. Отсутствие перенаправления исключает смешивание stderr с PowerShell ErrorRecords.

```powershell
py -3.11 .\scripts\control.py verify
$successExit = $LASTEXITCODE
if ($successExit -ne 0) { throw "Unexpected success exit: $successExit" }
if (Test-Path '.\__HOTFIX02_MISSING_INPUT__.csv') { throw 'Выберите отсутствующий путь для negative test' }
py -3.11 .\scripts\control.py cohort-run --input .\__HOTFIX02_MISSING_INPUT__.csv --shadow --offline
$fatalExit = $LASTEXITCODE
if ($fatalExit -eq 0) { throw 'FAIL: fatal command returned zero' }
Write-Host "Success exit=$successExit; fatal exit=$fatalExit"
& .\.venv\Scripts\python.exe .\scripts\control.py provider-status
$statusExit = $LASTEXITCODE
Write-Host "Provider status exit=$statusExit"
```

Expected failure выше — тест диагностики, не новый pipeline defect. provider-status не делает live provider request.

## 3. Тот же one-company cohort, прежний cache

Команда ниже использует прежний путь из HOTFIX01 инструкции: `.\data\incoming\one_company.csv`, год 2025, revision default. Если в вашей исходной команде были другие путь, год, `--spark` или `--request-revision`, повторите ИМЕННО те же аргументы. Не создавайте новый revision и не меняйте credentials. Успешный ответ Dadata должен быть reused независимо от нового run_id. Вариант ниже использует прямой .venv interpreter, без дополнительного handoff.

```powershell
& .\.venv\Scripts\python.exe .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow --preflight-only
$preflightExit = $LASTEXITCODE
if ($preflightExit -ne 0) { throw "Preflight failed: $preflightExit" }
& .\.venv\Scripts\python.exe .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow
$cohortExit = $LASTEXITCODE
Write-Host "COHORT_EXIT_CODE=$cohortExit"
```

Для раздельных файлов stdout/stderr вместо последней команды можно использовать:

```powershell
$process = Start-Process -FilePath (Resolve-Path '.\.venv\Scripts\python.exe').Path -ArgumentList @('.\scripts\control.py','cohort-run','--input','.\data\incoming\one_company.csv','--target-year','2025','--shadow') -NoNewWindow -Wait -PassThru -RedirectStandardOutput '.\runtime\hotfix02_stdout.txt' -RedirectStandardError '.\runtime\hotfix02_stderr.txt'
$cohortExit = $process.ExitCode
Write-Host "COHORT_EXIT_CODE=$cohortExit"
```

Запускайте только ОДИН из двух вариантов cohort-run. Здесь вывод Start-Process проверяется через .ExitCode, не через LASTEXITCODE самого cmdlet.

Проверить: нет UnicodeDecodeError; native Snapshot → authorization → description → QG → candidate завершены; Dadata requested=0/cached=1 для ранее успешного того же request; Yandex requested=0 при пустой Authorization. Если Authorization разрешает facts и Yandex cache отсутствует, первый разрешённый платный Yandex request возможен — он выполняется только вашим локальным retest. При отсутствии successful Dadata cache обычный live contract также может запросить API; cache не удалять. Publication NOT_AUTHORIZED, DEV/PROD/Budibase writes отсутствуют.

При отправке результата не прикладывайте vault, master key, .env, credentials. Достаточны exit code, stage/result status и обезличенные counters. Здесь реальная Windows проверка не выполнялась; R4/445/1628 не запускались.
