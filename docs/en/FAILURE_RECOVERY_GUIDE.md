# Failure and recovery (English edition)

**Credentials:** for missing credentials, use `secrets set`. For wrong master key, restore the right master without deleting the encrypted vault. An authentication failure is not auto-retried; check the provider account. DaData timeout / HTTP 429 / 5xx allows up to three attempts with typed failure statuses.

**Immutable artifacts:** if a raw/artifact SHA differs, stop the affected path and restore the immutable artifact from a reliable copy. Never edit the registry manually. Missing or corrupt infrastructure produces an explicit technical failure and native traceback; it is not negative business evidence.

**Native retry:**

```powershell
py -3.11 .\scripts\control.py retry --run-id RUN_FROM_RESULT --shadow
```

Pinned cohort/SPARK/RFSD input identities survive removal of original incoming files. Successful provider cache entries are verified against artifact SHA and bound request contracts. Inspect an incomplete run and use the existing reconciliation mechanism with a reason **after stopping all operators**.

**Yandex unknown outcome:** `TIMEOUT`, `TRANSPORT_ERROR` or interrupted inflight intent yields `UNKNOWN_PREVIOUS_REQUEST_OUTCOME`; **do not automatically reissue a paid request**. Check provider usage and logs. A new explicit `--request-revision recovery-YYYYMMDD-1` defines a new contract/cache namespace and **may trigger billable requests again**, including DaData. Never blindly delete cache/inflight state. Exactly-once execution across remote APIs is not guaranteed.

Counters: `requested` = HTTP attempts; `cached` = logical reuse; `succeeded` = new successful responses; `failed` = failed logical acquisitions; `retried` = additional attempts; `skipped_by_authorization` = companies with no eligible facts. Description test has a separate summary scope; previous attempt evidence is retained.

Missing employee source → `SOURCE_NOT_AVAILABLE`. Invalid existing SPARK ZIP blocks only that delivery; absent path is an operator input error.

**Windows HOTFIX01:** orphan immutable artifact files must not be deleted indiscriminately. `register_import` can adopt an identical regular file at its exact SHA path and rejects mismatch. Registered-path lookup supports slash/backslash portability. Preserve `runtime/provider_cache`, vault and credentials during controlled replacement; repeat the high-level run without changing `--request-revision` unless explicitly intended. Use the original checkpoint hotfix guide for exact patch steps.
