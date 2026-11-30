# V6 operator workflow (English edition)

Input: UTF-8 CSV with a text-formatted `INN` of 10 or 12 digits; company name and website are optional. Exact duplicate identity records may be collapsed; contradictory identities are blocked. The system never pads an incomplete INN.

`cohort-run --input PATH --target-year 2025 --shadow` performs preflight, DaData acquisition, native V6 phases, independent SPARK GEO handling, stable RFSD lookup, native evidence policy/Snapshot, Description Authorization V2, eligible Yandex requests, deterministic text validation, derived companion output, quality gates, candidate output and projection inspection. A candidate is not an approval. `--shadow` is required. `--offline` prevents network provider calls.

Preflight reports row and duplicate counts, source hashes and detected SPARK methods, matched INNs, provider configuration, RFSD revision/hash, target year and upper request bounds. **It does not verify credentials by calling the live provider.** Missing employee/source data must not erase unrelated facts. A missing provider is assigned a typed status; no substitute evidence is fabricated.

`retry --run-id RUN --shadow` reuses immutable pinned inputs. Acquisition/native stages and the parent run retain lineage. A successful provider response may be reused from cache only when its contract and immutable hashes still match.

For Windows commands and credentials setup, see [LIVE_PROVIDERS_SETUP.md](LIVE_PROVIDERS_SETUP.md). Publication and database writes are not authorized by these operations.
