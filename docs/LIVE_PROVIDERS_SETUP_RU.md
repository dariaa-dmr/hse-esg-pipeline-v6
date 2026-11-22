# Live providers: локальная проверка Windows

Статус: реализация восстановлена; реальные credentials проверяет оператор. Linux mock tests не являются WINDOWS LIVE PASS.
Рабочая папка после распаковки — `workspace`. Windows PowerShell, Python 3.11, Node 22 LTS; launcher использует npm.cmd. ExecutionPolicy менять не нужно.

```powershell
py -3.11 .\scripts\start.py --setup
```
После установки и проверки UI остановите launcher через Ctrl+C. Настройте credentials скрытым интерактивным вводом (значения не вводятся аргументами команды):

```powershell
py -3.11 .\scripts\control.py secrets init
py -3.11 .\scripts\control.py secrets set dadata.api_key
py -3.11 .\scripts\control.py secrets set dadata.secret
py -3.11 .\scripts\control.py secrets set yandexgpt.api_key
py -3.11 .\scripts\control.py secrets set yandexgpt.folder_id
py -3.11 .\scripts\control.py secrets status
py -3.11 .\scripts\control.py provider-status
py -3.11 .\scripts\control.py live-training --shadow
```
Master key запрашивается скрыто; существующий `HSE_ESG_SECRETS_MASTER_KEY` также поддерживается. CONFIGURED означает наличие расшифрованных непустых значений, а не подтверждение доступа API.

Создайте `data/incoming/one_company.csv` в UTF-8 с заголовком `INN` и одной строкой с реальным ИНН, сохранённым как TEXT. Не используйте Excel numeric/exponent и не добавляйте нули. Optional столбцы: `company name`, `website` (также поддержаны CompanyName, URL). Не помещайте credentials в CSV.

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow --preflight-only
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\one_company.csv --target-year 2025 --shadow
```
Первый вызов не обращается к провайдерам. Второй может расходовать Dadata/Yandex API requests. Запишите run_id, provider counters и per-source status из результата. Проверьте raw artifacts/hash, Snapshot и Description Authorization в Control Center.

Для отдельной проверки Yandex нужен однокомпанейский Run с непустым набором разрешённых фактов. Подставьте его фактический run_id:

```powershell
py -3.11 .\scripts\control.py description-test --run-id RUN_FROM_RESULT --shadow
```
Если предыдущий cohort-run уже получил успешный ответ Yandex с тем же контрактом, повтор должен использовать cache. `BLOCKED_BY_AUTHORIZATION` и ноль запросов — корректный исход, но НЕ проверка credentials Yandex. Не ослабляйте policy для теста. При необходимости выберите компанию с фактически квалифицирующими источниками и повторите one-company flow.

После успешного one-company теста оператор может запустить собственный pilot5.csv:

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\pilot5.csv --spark .\data\incoming\spark_delivery.zip --target-year 2025 --shadow
py -3.11 .\scripts\start.py
```
SPARK optional; повторяйте --spark для нескольких deliveries. Проверьте Runs → counters/errors, Companies выбранного Run → source/provenance/derived description, Review Queue, QG, Candidate и projection inspection. Поля UNKNOWN/REVIEW/SOURCE_REPORTED не являются VERIFIED. Валидное описание всё равно NEEDS_REVIEW, approved=false, UNPUBLISHED.

Будущая команда полного собственного cohort (в этой задаче НЕ запускалась):

```powershell
py -3.11 .\scripts\control.py cohort-run --input .\data\incoming\companies.csv --spark .\data\incoming\spark_delivery_1.zip --spark .\data\incoming\spark_delivery_2.zip --target-year 2025 --shadow
```
Перед полным запуском выполните эту же команду с --preflight-only. Real 1628 и 445 здесь не обрабатывались. Publication approval, DEV/PROD/Budibase writes отсутствуют.
