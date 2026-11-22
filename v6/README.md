# HSE ESG Pipeline v6 — implemented through Phase11

Current chain:

```text
00_intake
01_parsing
02_structural_validation_shadow
03_taxonomy_validation_shadow
04_dadata_evidence_shadow
05_company_resolution_shadow
06_geo_evidence_shadow
07_geo_location_normalization_shadow
08_geo_semantic_resolution_shadow
09_geo_candidate_gate_adjudication_shadow
10_verified_geo_evidence_completion_shadow
11_geo_approval_shadow
```

Run the complete offline/shadow chain without a SPARK bundle:

```bash
esg-v6 --runtime ./runtime --ddl ./database/registry.sql \
  phase10-run --input ../examples/user_sample_3.csv
```

Run with an offline SPARK legal-address bundle:

```bash
esg-v6 --runtime ./runtime --ddl ./database/registry.sql \
  phase10-run \
  --input ../examples/phase10_verified_geo_cases.csv \
  --response-bundle ../examples/phase10_verified_geo_cases_dadata_bundle.jsonl \
  --spark-geo-bundle ../examples/phase10_verified_geo_cases_spark_bundle.csv
```

Phase10 requires exact INN matching and treats SPARK `LegalAddresses/Address` as verified REGISTRATION evidence only. It cannot create HQ or OPERATION roles. Dadata-vs-SPARK region disagreement stays manual. Same-region address disagreement reduces verification precision to REGION and preserves address-level review.

All Phase10 outputs remain candidate/shadow-only. Approved GEO, description consumption, network calls, routing changes, final GEO writes and Budibase writes are disabled.


## Phase11

Phase11 adds GEO approval policy + approved-facts shadow. It remains offline, non-routing and non-destructive. Multiple OPERATION locations are supported; REGISTRATION and HEADQUARTERS remain singular current facts.
