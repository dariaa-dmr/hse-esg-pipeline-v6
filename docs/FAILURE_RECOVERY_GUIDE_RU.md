# Recovery

Missing credentials: secrets set; wrong master: восстановить правильный master, не удалять encrypted vault. Auth failure не retry автоматически; проверить provider access/account. Dadata timeout/429/5xx: максимум 3 attempts; failure остаётся typed. Local raw/artifact hash mismatch: остановить затронутый путь, восстановить immutable файл из надёжной копии; не редактировать registry вручную.

Повтор native stages: `py -3.11 .\scripts\control.py retry --run-id RUN_FROM_RESULT --shadow`. Pinned cohort/SPARK/RFSD сохраняют входы даже после удаления original incoming files. Cache successful response проверяет hashes и request binding. Incomplete run сначала инспектировать и использовать существующий reconcile с причиной после остановки всех operators.

Yandex TIMEOUT/TRANSPORT_ERROR либо оборванный inflight: UNKNOWN_PREVIOUS_REQUEST_OUTCOME предотвращает автоматическое повторное списание. Проверьте usage/logs в provider account и исход исходного запроса. Только после решения оператора можно явно выполнить cohort-run с новым `--request-revision recovery-YYYYMMDD-1`; это новый contract/cache namespace, он МОЖЕТ вызвать платные requests повторно (включая Dadata). Не удаляйте inflight/cache вслепую. Exactly-once на удалённом API не обещается.

Counters: requested=HTTP attempts; cached=logical reuse; succeeded=new successful responses; failed=failed logical acquisitions; retried=additional attempts; skipped_by_authorization=companies без разрешённых facts. Повтор description-test имеет отдельный summary scope, старый summary сохраняется как предыдущий attempt.

Missing artifact/corrupt infrastructure — явный блок/ошибка с сохранённым traceback native stage; это не отрицательное бизнес-evidence. Missing employee source → SOURCE_NOT_AVAILABLE. Existing invalid SPARK ZIP блокируется отдельно; отсутствующий путь — ошибка пользовательского входа.


## WINDOWS LIVE VALIDATION HOTFIX01

Windows HOTFIX01: do not delete an orphan immutable artifact. register_import adopts an identical regular file at its exact SHA-address and rejects mismatches. Registered path lookup handles slash/backslash portability. Preserve existing runtime/provider_cache and credentials during replacement; rerun the same high-level cohort-run without changing --request-revision. See WINDOWS_HOTFIX01_REVALIDATION_RU.md.
