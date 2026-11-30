# SecretVault (English edition)

The cumulative R6 `hse_v6_secrets` implementation was restored without changing its original implementation bytes. The encrypted file lives at `runtime/secrets_vault.enc`. The master key is provided through `HSE_ESG_SECRETS_MASTER_KEY` or a concealed interactive prompt.

Crypto contract: Fernet, PBKDF2-HMAC-SHA256, random salt and 600,000 iterations. Logical keys are `dadata.api_key`, `dadata.secret`, `yandexgpt.api_key` and `yandexgpt.folder_id`. The local ciphertext file is not a plain-text credentials export.

Initialize and check credentials using commands in [LIVE_PROVIDERS_SETUP.md](LIVE_PROVIDERS_SETUP.md). Values are not passed as command-line arguments and are not displayed in the UI/status output. The wrapper requires a hidden-input TTY and suppresses raw provider exceptions from logs. A Yandex model URI in artifacts uses `<vault-folder>`; the real folder ID appears only on the provider wire request. Provider output echoing a credential is rejected before persistence.

Keep encrypted-vault backup separate from its master key. If the master key is lost, restore both components or initialize a new vault with valid credentials. A wrong master yields `SECRET_VAULT_DECRYPT_FAILED` and does not overwrite the current vault. Never distribute vault/master/cache files with a repository package. Cumulative source packages exclude the vault and `.env`.

Windows HOTFIX01 disabled console echo using Windows console APIs and restores console mode in `finally`, without plaintext fallback. For exact historical replacement instructions consult the original checkpoint's `WINDOWS_HOTFIX01_REVALIDATION_RU.md` rather than guessing a patch procedure.
