# Yandex-generated descriptions (English edition; historical native route)

The historical native route is **DescriptionInputBuilder → Authorization V2 → permitted facts and deterministic realization options → Yandex completion API → unchanged native validator**. Web search, tools and raw source dumps are prohibited in this route.

Recorded provider contract: `https://ai.api.cloud.yandex.net/foundationModels/v1/completion`; model URI `gpt://<folder>/yandexgpt/latest`; `stream=false`, `temperature=0`, `maxTokens=2000`. Official reference: https://yandex.cloud/en/docs/ai-studio/text-generation/api-ref/TextGeneration/completion . **This description documents the historical adapter, not a claim that Yandex is currently enabled.**

Cache identity uses stable wire fact IDs derived from permitted fact contents. Mapping back to native IDs is stored separately and restored before validation. Merely changing run IDs must not trigger a new billable request. Empty authorization → zero requests → `BLOCKED_BY_AUTHORIZATION`; never expand sources to force more coverage.

A valid response remains `NEEDS_REVIEW`, `approved=false`. Invalid output is `REJECTED` and omitted from derived companion output. API failure becomes `GENERATION_FAILED` with technical counters and events. The immutable Snapshot is not rewritten.

Stage `snapshot_derived_descriptions` links snapshot rows/artifacts with description artifacts. Candidate output includes these references; projection inspection contains `derived_descriptions`, `planned_writes=[]`. Descriptions are **derived output**, not evidence or a source of truth. No automatic approval exists.

`TIMEOUT` / `TRANSPORT_ERROR` leaves an inflight intent; the result of the previous billable request may be unknown and is not automatically repeated. See [FAILURE_RECOVERY_GUIDE.md](FAILURE_RECOVERY_GUIDE.md).
