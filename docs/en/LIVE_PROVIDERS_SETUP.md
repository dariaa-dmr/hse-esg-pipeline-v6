# Live providers — Windows operator setup (English edition; checkpoint guide)

**Checkpoint warning:** Implementation was restored, but the operator must separately verify real credentials. Linux mock tests are **not** Windows live-provider PASS. Work from extracted `workspace` in Windows PowerShell with Python 3.11 and Node 22 LTS (`npm.cmd` is selected by the launcher). Do not change global `ExecutionPolicy`.

## Setup and hidden credentials

```powershell
py -3.11 .\scripts\start.py --setup
```

Inspect the UI, then stop the launcher with Ctrl+C. Configure credentials through concealed interactive prompts; do **not** put values into command arguments:

```powershell
py -3.11 .\scripts\control.py secrets init
py -3.11 .\scripts\control.py secrets set dadata.api_key
py -3.11 .\scripts\control.py secrets set dadata.secret
py -3.11 .\scripts\control.py secrets set yandexgpt.api_key
py -3.11 .\scripts\control.py secrets set yandexgpt.folder_id
py -3.11 .\scripts\control.py secrets status
py -3.11 .\scripts\control.py provider-status
py -3.11 .\scripts\control.py live-training --shadow
```

The master key is hidden; an existing `HSE_ESG_SECRETS_MASTER_KEY` is also supported. `CONFIGURED` proves only that nonempty values can be decrypted, not that a live provider accepted them.

## One-company flow

Create `data/incoming/one_company.csv` as UTF-8, headed `INN`, with one real INN **stored as text**. Avoid Excel number/scientific-notation conversion. Do not add leading zeroes, and do not put credentials in the CSV. Optional columns include `company name`/`CompanyName` and `website`/`URL`.

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow --preflight-only
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow
```

The first command never calls providers. The second **may incur live DaData/Yandex API charges** if such providers are configured and enabled. Record the run ID, request counters, per-source statuses, raw artifact hashes, Snapshot and Description Authorization.

A separate historic Yandex check needs a run with nonempty authorized facts:

```powershell
py -3.11 .\scripts\control.py description-test --run-id RUN_FROM_RESULT --shadow
```

A matching successful response should use cache. `BLOCKED_BY_AUTHORIZATION` with zero requests is correct, **but does not validate live credentials**. Never weaken policy to force provider traffic.

## Five-company pilot and future full cohort

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\pilot5.csv --spark .\data\incoming\spark_delivery.zip --target-year 2025 --shadow
py -3.11 .\scripts\start.py
```

SPARK inputs are optional; repeat `--spark` for multiple deliveries. Inspect Runs, Companies (with exact Run scope), source/provenance, derived descriptions, Review Queue, QG, Candidate and read-only projection inspection. `UNKNOWN`, `REVIEW` and `SOURCE_REPORTED` are not equivalent to `VERIFIED`. Even valid generated text remains `NEEDS_REVIEW`, `approved=false`, `UNPUBLISHED`.

**Future example only; do not infer it was run:**

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\companies.csv --spark .\data\incoming\spark_delivery_1.zip --spark .\data\incoming\spark_delivery_2.zip --target-year 2025 --shadow
```

Preflight with `--preflight-only` first. The historical checkpoint did not process real 1,628 or 445 cohorts through this guide. Publication approval and DEV/PROD/Budibase writes remain disabled.
