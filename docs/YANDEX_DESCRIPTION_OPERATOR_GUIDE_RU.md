# Yandex descriptions

Только native DescriptionInputBuilder → Authorization V2 → разрешённые facts и deterministic realization options → Yandex completion API → неизменённый native validator. Запрет web search/tools/raw source dumps. Model gpt://<folder>/yandexgpt/latest, stream=false, temperature=0, maxTokens=2000. Fixed endpoint https://ai.api.cloud.yandex.net/foundationModels/v1/completion . Официальный контракт: https://yandex.cloud/en/docs/ai-studio/text-generation/api-ref/TextGeneration/completion .

Кэш использует стабильные wire fact IDs из содержания разрешённого факта; mapping к native IDs сохраняется отдельно и восстанавливается до native validation. Смена run IDs сама по себе не должна расходовать платный запрос. Пустой Authorization → API requests 0 → derived status BLOCKED_BY_AUTHORIZATION. Source data не расширяется для увеличения coverage.

Валидный ответ: NEEDS_REVIEW, approved=false. Невалидный: REJECTED; текст не выводится в derived companion. Ошибка API: GENERATION_FAILED с техническими counters/events. Immutable Snapshot не переписывается. Stage snapshot_derived_descriptions связывает snapshot artifact/row и description artifact; Candidate включает эти artifacts; projection inspection содержит derived_descriptions, planned_writes=[].

Это DERIVED OUTPUT, не fact/evidence/source of truth. Автоматического approval нет. TIMEOUT/TRANSPORT_ERROR Yandex оставляет inflight intent: исход неизвестен, автоматического повторного платного вызова нет. Recovery описан отдельно.
