# Операторский поток

Нормальный вход: CSV UTF-8 с INN TEXT (10/12 цифр), optional company name/website. Совпадающие дубликаты сворачиваются, противоречащие identity-строки блокируются. Автодополнения ИНН нет.

`cohort-run --input PATH --target-year 2025 --shadow` выполняет preflight, Dadata acquisition, native V6 phases, independent SPARK GEO, stable RFSD lookup, native evidence policy/Snapshot, Description Authorization V2, eligible Yandex, deterministic validator, derived companion, QG, Candidate и projection inspection. Candidate не approved. Shadow обязателен. `--offline` отключает сетевые provider calls.

Preflight показывает строки/дубликаты, hashes/detected SPARK methods/matched INNs, provider configuration, RFSD revision/hash, target year, upper bound requests. Он не проверяет ключи live-вызовом. Missing employees/source не стирает другие факты. Отсутствующий provider отражён typed status, не fabricated evidence.

`retry --run-id RUN --shadow` использует immutable pinned входы. Вспомогательные acquisition/native stages и parent run сохраняют lineage. Успешный provider cache исключает повторный запрос при неизменном контракте. Список команд Windows — LIVE_PROVIDERS_SETUP_RU.md.
