# DaData live acquisition (English edition)

The fixed endpoint is `https://suggestions.dadata.ru/suggestions/api/4_1/rs/findById/party`. The request uses POST with the exact INN **as text**, `branch_type=MAIN` and `count=1`. The wire authorization header uses the API token. `dadata.secret` is a required logical credential in the local vault but is not sent by this Suggestions method.

Successful raw response bytes are registered **byte-for-byte**, with SHA256 and bound request metadata. Native Phase04 receives an internal bundle; manual operator editing is unnecessary. A response for another INN, an invalid structure or more than one suggestion is **not evidence**. Missing credentials, authentication failures, timeouts, HTTP 429 and provider errors receive typed statuses. One company's failure does not invalidate unrelated requests or SPARK evidence.

Transient DaData failures allow up to **three attempts**, with 1- and 2-second backoffs, concurrency 1, connect/read timeouts of 10/60 seconds and no redirects. HTTP failures are not silently converted into successful empty searches. The successful cache is bound to the endpoint, payload, account hash and revision, with immutable-hash checks.

Run counters include `requested`, `cached`, `succeeded`, `failed`, `retried` and `skipped_by_authorization`. Official provider reference: https://dadata.ru/api/find-party/. Live account access must be verified by the operator on Windows; a local mock PASS is not live validation.
