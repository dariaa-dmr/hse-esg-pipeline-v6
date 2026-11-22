# Полный cohort — будущий операторский запуск

В этой задаче real 1628/445 не запускать. Сначала real-key one-company и pilot5 на Windows по LIVE_PROVIDERS_SETUP_RU.md. После подтверждения оператором используйте приведённую там full-cohort команду с собственным CSV; SPARK optional/repeated. Stable RFSD включается автоматически, без повторного download/refresh.

Перед запуском проверьте preflight и request budget. Estimate — верхняя граница до cache/authorization, не точный счёт провайдера. Не запускайте несколько operators: runtime/operator.lock блокирует конкуренцию. Source calls не означают разрешение publication. После Run проверяйте per-source statuses, QG, Review Queue и candidate hashes. Ни одна команда этого потока не пишет DEV/PROD/Budibase.
