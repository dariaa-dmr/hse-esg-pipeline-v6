# Full-cohort operator run — future workflow (English edition)

The source checkpoint explicitly **did not run** the real 1,628- or 445-company cohorts under this operator exercise. First complete a real-key one-company test and a five-company pilot on Windows following [LIVE_PROVIDERS_SETUP.md](LIVE_PROVIDERS_SETUP.md). Only after operator confirmation should a full run be attempted using the approved cohort CSV. Multiple SPARK ZIP inputs are optional.

The stable RFSD catalog is accessed without repeating a download or refresh. Check preflight and the maximum request budget before proceeding. The estimate is an upper bound **before** cache and authorization decisions, not an exact provider invoice.

Run one operator at a time: `runtime/operator.lock` prevents concurrent operators. Provider source calls never imply publication approval. After a run, inspect per-source statuses, QG, review queue and candidate hashes. None of the documented commands writes DEV/PROD/Budibase.
