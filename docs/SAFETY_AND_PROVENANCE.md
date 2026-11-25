# Safety, Evidence and Publication Boundaries

## Data quality

A candidate source record, a manually reviewed record, and an approved company fact are distinct objects. Preserve their source lineage and decision chain; do not fill missing information with unsupported guesses.

- **SOURCE_REPORTED:** a permitted source value within its declared interpretation and reference-year policy.
- **REVIEW:** a value or relationship requiring a human or policy decision before factual use.
- **UNKNOWN:** insufficient admissible evidence, not a numeric zero and not a failed network request by definition.
- **Conflict:** competing evidence remains visible and cannot be resolved by an arbitrary precedence rule outside the approved policy.

## GEO semantics

A legal/registration address does not by itself verify a headquarters or operating location. Coordinates alone are not proof of business role. Allow multiple operational sites where policy permits; do not silently collapse distinct records.

## Finance and staff

Do not equate a tax income field with accounting revenue. Preserve monetary units and reference years. The SPARK financial and staff semantics were under a guarded HOLD at the November 2026 checkpoint, including interpretation of zero staff values. No unverified value promotion is permitted.

## AI-generated descriptions

Generated company descriptions are reviewable artifacts, not primary evidence. Source URLs, company identity and model provenance are necessary for traceability. Publishing a narrative does not authorize promoting unresolved finance/staff or GEO claims.

## Repository security

Do not commit secrets, private input datasets, `.env` files, database contents, SPARK bundles, RFSD private exports, addresses of real private individuals, unredacted logs or production backup archives. A private GitHub repository is not a substitute for proper data minimization and access controls.

## Operational writes

Read-only planning, explicit approval, a bounded mutation set, before/after backups, durable journals and independent read-back are required for any high-impact database write. Local synthetic acceptance is not authorization for real DEV/PROD operations.
