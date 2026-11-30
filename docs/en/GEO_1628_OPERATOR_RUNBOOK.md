# SPARK GEO 1,628-company cohort — future operator runbook (English edition)

**Not executed under the source checkpoint by design.** The delivery `spark_daromiasnikova.zip` was registered only as a file: 16,390,188 bytes, SHA256 `1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf`. Historical attachment references are in `reports/operator/FUTURE_INPUTS.json`. The source checkpoint did **not** parse this real ZIP or perform an authoritative 1,628-company raw audit.

**Prerequisite:** independently obtain an authoritative list of 1,628 INNs as `data/incoming/cohort_1628.csv` with header `inn`/`INN` and optional name. Do **not** derive the expected cohort from the same SPARK ZIP; that would hide missing companies. Record cohort source, date, count and SHA. No PROD access or comparison was performed in this checkpoint.

After supervised training, run preflight from `workspace` in PowerShell:

```powershell
py -3.11 .\scripts\control.py geo-enrichment --input ".\runtime\artifacts\1827c7c46fb4e8adee4721c6b160c55e7e26e1cffb774cdcf93e9d83e748a9bf\spark_daromiasnikova.zip" --cohort ".\data\incoming\cohort_1628.csv" --expected-count 1628 --target PROD --shadow --preflight-only
```

Inspect `operator_preflight` for company count, method coverage, paired XML deliveries, missing/extra INNs, duplicates, identity mismatches and invalid/unexpected XML. All must pass the native audit before continuing. Full XSD semantic validation is **not** claimed; the audit inspects raw shape. Fix source deliveries rather than disabling checks or deleting disagreements.

A later explicit operator shadow run can use the same command **without** `--preflight-only`. `--target PROD --shadow` **does not write PROD**.

Native Phase10/Phase11 rules: `LegalAddress` can support `REGISTRATION` only; qualifying structural branch/subdivision can support `OPERATION` candidates; subsidiary/co-owner addresses are not automatically parent operations; `HEADQUARTERS` needs explicit qualifying evidence or remains `UNKNOWN`. `UNKNOWN` is not `FALSE`. Identity-only CSV never fabricates taxonomy, URLs or geographic facts.

Preserve Run ID and inspect Dashboard, Companies, Review Queue, provenance, QG and candidate artifacts. REVIEW needs investigation, not publication. Record real timing, memory, coverage and quality **only after** an actual operator run. For failures see [FAILURE_RECOVERY_GUIDE.md](FAILURE_RECOVERY_GUIDE.md).
