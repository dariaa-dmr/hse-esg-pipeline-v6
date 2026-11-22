# SecretVault

Восстановлен исходный hse_v6_secrets из cumulative R6, без изменения его implementation bytes. Путь runtime/secrets_vault.enc, master key HSE_ESG_SECRETS_MASTER_KEY либо скрытый интерактивный prompt. Fernet + PBKDF2-HMAC-SHA256, случайная соль, 600000 iterations; файл содержит ciphertext. Logical keys: dadata.api_key, dadata.secret, yandexgpt.api_key, yandexgpt.folder_id.

Команды init/set/status приведены в LIVE_PROVIDERS_SETUP_RU.md. Значения не передаются command-line arguments, не показываются UI/status. Wrapper требует hidden TTY; raw provider exceptions не логируются. Yandex model URI в artifacts использует <vault-folder>; wire folder_id остаётся только в запросе. Ответ с echo любого credential блокируется до persistence.

Храните локальную резервную копию encrypted vault отдельно от cumulative ZIP и master key отдельно от неё. При потере master key расшифровка невозможна: восстановите обе части либо заново настройте новый vault с действующими provider credentials. При wrong master команда выдаёт SECRET_VAULT_DECRYPT_FAILED, существующий файл не перезаписывается. Не публикуйте vault/master/cache вместе с рабочими credentials. Cumulative package исключает vault и .env.


## WINDOWS LIVE VALIDATION HOTFIX01

Windows HOTFIX01: hidden input now uses direct Windows console APIs with echo disabled and mode restored in finally; no plaintext fallback. SecretVault format/master environment unchanged. For replacement/retest use WINDOWS_HOTFIX01_REVALIDATION_RU.md.
