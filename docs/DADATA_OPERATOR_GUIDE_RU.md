# Dadata live acquisition

Fixed endpoint: https://suggestions.dadata.ru/suggestions/api/4_1/rs/findById/party . POST query=INN TEXT, branch_type=MAIN, count=1; Authorization Token. dadata.secret хранится как требуемый logical credential, этот метод Suggestions использует api_key в wire header, secret не передаётся.

Успешные raw response bytes записываются byte-for-byte, SHA256 и registered request/metadata связаны в registry. Native Phase04 получает внутренний bundle без ручной работы оператора. Ответ с чужим INN, неверной структурой либо >1 suggestion не считается evidence. Missing credentials/auth/timeout/429/provider errors имеют typed status. Ошибка одной компании не отменяет другие запросы или SPARK evidence.

Max 3 attempts для transient Dadata errors; backoff 1,2 секунды, concurrency 1. Timeout connect/read 10/60s; redirects запрещены. HTTP errors не превращаются в successful empty search. Успешный cache связан с endpoint/payload/account hash/revision и проверяет immutable hashes. Счётчики requested/cached/succeeded/failed/retried/skipped_by_authorization видны в Run.

Официальный контракт: https://dadata.ru/api/find-party/ . Реальный доступ ещё должен проверить пользователь на Windows.
