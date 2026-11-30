# Historical 445-company cohort — operator runbook (English edition)

**Not executed under the source checkpoint by design.** A separate historical authorization replay produced `0 authorized / 445 blocked`; this is **not** a fresh 445-company operator enrichment run.

The prepared file `data/incoming/cohort_445_identity_only.csv` contains 445 INN rows and preferred names from the historical immutable Snapshot, preserving any leading zeroes. Provenance and SHA are recorded in `reports/operator/COHORT_445_INPUT_PREPARATION.json`. Historical geography, taxonomy and finance were **not** copied as verified inputs. The CSV supports identity-only shadow processing, not a promise of complete enrichment.

Inspect `reports/NEW_COHORT_OPERATOR_READINESS_MATRIX.csv`. A fully enriched workflow requires qualifying taxonomy/URL source rows, a DaData response bundle, SPARK GEO or qualifying raw GEO evidence, the local RFSD catalog/partitions, and native employee observations. There is no general raw employee importer; live description generation is disabled in this checkpoint. Missing information remains `UNKNOWN` or `REVIEW`.

Preflight:

```powershell
py -3.11 .\scripts\control.py cohort-shadow --input ".\data\incoming\cohort_445_identity_only.csv" --expected-count 445 --target PROD --target-year 2025 --shadow --preflight-only
```

Future shadow command **not executed by the original operator task**:

```powershell
py -3.11 .\scripts\control.py cohort-shadow --input ".\data\incoming\cohort_445_identity_only.csv" --expected-count 445 --target PROD --target-year 2025 --shadow
```

With more complete evidence, pass matching `--dadata-bundle`, `--spark-geo`, `--rfsd-catalog` and `--employees-policy` arguments to both preflight and run, following current contracts. Taxonomy may contain several source rows for an INN; expected-count refers to **unique INNs**. Never replace real source rows with synthetic fixtures.

Save the resulting Run ID and review its Companies/Review scope, provenance, QG and candidate manifest. QG REVIEW is not publication approval. Projection inspection remains **read-only**. DEV/PROD mapping and writes require a separate explicitly authorized task. Stop before any write.
