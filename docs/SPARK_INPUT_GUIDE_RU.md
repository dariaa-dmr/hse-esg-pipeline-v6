# SPARK user-supplied evidence

SPARK не live API. Повторяемый --spark принимает ZIP с CompanyStructure/ExtendedReport XML. Каждая поставка регистрируется целиком, immutable SHA256, raw artifact ID. Inventory/XML audit выполняется отдельно для delivery, затем exact normalized-INN matching к cohort. Отсутствие конкретной компании — отсутствие evidence, а не потеря других источников. Некорректная существующая ZIP блокирует эту delivery, не Dadata/RFSD.

Каждая версия сохраняет original XML bytes, dates и lineage; filename один и тот же при разных hashes не перезаписывает предыдущую. Идентичный SHA не удваивает семантические observations. Native normalizers и completion policy обрабатывают совместный набор typed observations. Конфликты не скрываются latest-wins эвристикой.

LegalAddress → REGISTRATION only; qualifying branch/separate subdivision → OPERATION. Subsidiary/coowner не parent OPERATION. HQ без explicit qualifying capability остаётся UNKNOWN. UNKNOWN ≠ FALSE. Native evidence types сохранены для разрешения provenance pointers.
