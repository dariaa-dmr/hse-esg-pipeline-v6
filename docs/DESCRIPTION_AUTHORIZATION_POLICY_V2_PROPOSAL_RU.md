# DESCRIPTION_AUTHORIZATION_POLICY_V2 — proposal

**Статус: PROPOSED / NOT APPROVED / NOT IMPLEMENTED.** Дата: 10 октября 2026 года.

Документ подготовлен по текущему сохранённому cohort из 445 Company Snapshot V2. Код, upstream policies, Snapshot, исходные данные, Release, Budibase и PROD/DEV не изменены. Вызовов LLM и внешних источников не было. Утверждение этого документа — отдельный шаг; до него V2 не применяется.

## 1. Результат

**Потенциально получают хотя бы один authorized fact: 0 из 445 компаний (0%).**

Это результат применения предлагаемых условий к фактически имеющимся Snapshot, а не прогноз после будущего обогащения. Существующая V1 также даёт 0/445. Ни ослабление статусов, ни использование входных названий, URL или RFSD вместо VERIFIED facts не предлагаются.

Главное различие V2: явная проверка capability для конкретного типа evidence, семантики и GEO-роли; раздельная фиксация статуса значения, пригодности, выбора и authorization; формализованные варианты provenance и несколько одновременных причин отказа. Расширение числа разрешённых источников не входит в proposal.

## 2. Зафиксированный вход и метод проверки

Проверен актуальный архив `Description_Authorization_Policy_v1(1).zip`, версия 0, Library ID `libfile_053255b2a5d8819192b7318eccc3ba0f`.

| Объект | Идентификатор / SHA256 |
|---|---|
| Архив | `dab15b347ac5c21b7c2af0065c2382144a706333562600c29d476719a2845d9e` |
| Snapshot artifact | `ART_f469af7479eb40c3a7af93d91fc7d912` |
| `validation/immutable_inputs/v2_snapshot.jsonl` | `25839f9357ed6a3fd78ee5b5da45fdf42c6591a42a752a6bc0d1a330758e9cbe` |
| Snapshot contract | `COMPANY_SNAPSHOT_CANDIDATE_V2` |
| Evidence policy artifact | `ART_3dcdb52cf1e546ee96ff2e4e447a87f4` |
| `policy_policy_snapshot.json` | `08d87ec07d0816254703dfa24924277cd29d7e765bc06022fd0abdc36526a6c8` |
| `policy_input_bundle.json` | `8a8b7a560c4e9bedaa4e76bdefc48c37c6775747310351b0c389fac7cc2c239c` |

Прочитаны все 445 строк, а не выборка. 445 уникальных company_candidate_id и 445 уникальных snapshot_row_id. Проверены hashes строк и воспроизводимость существующего V1 builder по сохранённым policy inputs. Все файлы распакованного исходного пакета сверены с архивом после read-only проверки.

Правила capabilities проверены по `v6/src/esg_pipeline/evidence_policy.py`, `company_resolution.py`, `description_authorization.py`, `description_builder.py`, `description_generator.py`, `description_stage.py` и `v6/policies/geo_source_registry_v1.json`, `geo_source_registry_v2.json`. Здесь «текущие Snapshot» означает именно указанный pinned artifact; состояние внешней БД не запрашивалось.

## 3. Общая граница authorization

Предлагаемый порядок: Snapshot integrity → company/fact binding → exact evidence capability → required upstream status → existing selection/permission → provenance completeness → description authorization → canonical input → Yandex → validator → unpublished artifact.

Каждый факт допускается отдельно. Identity REVIEW запрещает использовать имя; она не является разрешением подменять identity и не вводит новый глобальный запрет для независимо разрешённого факта другой категории. Каждый такой факт всё равно должен иметь явную связь с тем же company_candidate_id.

Обязательный DENY при SOURCE_REPORTED, REVIEW, UNKNOWN, CONFLICT, REJECTED, DEFERRED на релевантной цепочке выбранного факта; также UNRESOLVED, INVALID, OUT_OF_SCOPE, QUARANTINED, непризнанный статус или отсутствие необходимого решения. Альтернативное отклонённое observation не должно само по себе запрещать другой, явно выбранный VERIFIED canonical fact. Отсутствующее значение не заменяется estimate/inference.

`PASS` taxonomy, `VERIFIED_DADATA_INN` identity и `APPROVED_SHADOW` GEO — разные native contracts. Их нельзя механически переименовывать в один VERIFIED. Quality READY, successful_read и FOUND сами по себе не дают authorization. Snapshot version, upstream policy version и description policy version остаются разными полями.

## 4. Матрица fact → capability → status → authorization → usage → provenance

Названия capability для identity/taxonomy ниже обозначают существующую семантику проверок, а не новый зарегистрированный provider/evidence type. Новые capabilities в upstream registry этим proposal не создаются.

| Fact | Evidence capability | Required status и условия | Authorization V2 | Description usage | Provenance |
|---|---|---|---|---|---|
| Company name | Native Dadata identity/name resolution; точное соответствие подтверждённому юрлицу | `resolution_outcome_shadow=PASS`, `verification_status=VERIFIED_DADATA_INN`, `preferred_name_verified=1`; source DADATA, response ID; preferred name совпадает с CompanyName_dadata | ALLOW при всех условиях; иначе DENY | Только подтверждённое имя. Без вывода из длины ИНН, URL или похожего названия | Snapshot `/identity`; response ID; pointers на CompanyName_dadata, verification/outcome, preferred-name decision; P1 |
| Sector | Canonical taxonomy assignment, выбранный действующим taxonomy resolution | Assignment PASS; непустой canonical_sector_shadow; согласованный linked source_record с PASS и тем же company | ALLOW; отсутствующий/невыбранный/конфликтующий — DENY | «Компания относится к сектору …»; без оценки масштаба | Assignment pointer + source_record_id + linked source record + assessment/decision pointers; P2 |
| Industry | Та же capability для уровня industry; согласованная hierarchy | PASS и выбранный canonical_industry_shadow; те же linkage checks | ALLOW | Только сфера деятельности; не «ведущий производитель» | P2 с точным industry field |
| Subindustry | Та же capability для уровня subindustry | PASS и выбранный canonical_subindustry_shadow; те же linkage checks | ALLOW | Только выбранная подотрасль | P2 с точным subindustry field |
| Registration region | Активная role capability `DADATA_LEGAL_ADDRESS → REGISTRATION` или `SPARK_LEGAL_ADDRESS → REGISTRATION` в applicable pinned GEO registry | Component/fact APPROVED_SHADOW, candidate VERIFIED; exact REGISTRATION; действующее approval/temporal decision; разрешённая precision | ALLOW при сохранённой GEO approval; не пересчитывать её | Только регион регистрации; не HQ и не операции | Approved GEO fact ID → evidence/candidate refs → approval decision → GEO policy/registry version; P3 |
| Headquarters | Активная evidence-type capability именно HEADQUARTERS | Те же approved/verified checks; exact HEADQUARTERS; explicit role evidence; разрешённая precision | Условный ALLOW. В текущих V1/V2 registries активной HQ capability нет: автоматически не разрешать, не активировать provider | Явно HQ: регион либо адрес в пределах precision | P3; legal address не заменяет HQ evidence |
| Operation region | `SPARK_STRUCTURAL_OPERATION_LOCATION → OPERATION` при применимом GEO_SOURCE_REGISTRY_V2; никакого переноса V2 capability на V1 fact | APPROVED_SHADOW + VERIFIED; exact OPERATION; native approval; подтверждённый регион | ALLOW при применимости V2 capability и всех gates | Только подтверждённый регион деятельности | P3, role OPERATION; region pointer |
| Operation location | Та же typed OPERATION capability | APPROVED_SHADOW + VERIFIED; location-level approval/precision, непустое разрешённое местоположение; REGION-only недостаточно | ALLOW всех разрешённых locations | Все площадки в стабильном порядке; LLM не выбирает случайную и не расширяет географию | P3 отдельно для каждой площадки; все support refs сохраняются |
| Revenue | `SPARK_VERIFIED_REVENUE_SNAPSHOT`; ANNUAL_REVENUE / LEGAL_ENTITY_UNCONSOLIDATED / RUB | Observation VERIFIED, READY, SOURCE origin, admissible_for_canonical_use; выбранный canonical latest_verified; VERIFIED или VERIFIED_SOURCE_PREFERRED view; existing description.authorized=true | ALLOW независимо от Employees; RFSD не разрешается | Значение RUB, собственный reference_period, точная семантика; без округления, роста и масштаба | P4: observation → assessment → selected decision → upstream policy → canonical fact |
| Employees | `SPARK_EMPLOYEE_OBSERVATION`; AVERAGE_HEADCOUNT либо HEADCOUNT_AT_DATE / LEGAL_ENTITY / PERSONS | VERIFIED + READY + canonical suitability и selected decision; existing description.authorized=true | ALLOW независимо от Revenue | Сохранить отдельный период и вид численности. Для HEADCOUNT_AT_DATE нельзя выдумать точную дату или среднегодовое значение, если их нет | P4 отдельно от Revenue; unit, semantics, period |
| Founding year | Нет отдельной принятой capability/policy в рассматриваемом contract | Никакой статус другой категории не заменяет founding evidence | PENDING, не включать | Не упоминать год основания и возраст компании | Pointer на кандидат, если он есть; PENDING_POLICY; не создавать утверждение |
| Market leader / largest / major supplier / large company / national supplier / major employer / rapidly growing и аналоги | Отдельная capability для каждого такого claim не утверждена | Наличие отрасли, Revenue, Employees, нескольких площадок не является evidence такого claim | PENDING/DENY; inference всегда DENY | Не генерировать ни прямо, ни синонимами | Если кандидат есть — отказ с pointer и отсутствующей capability; никаких derived facts |
| ИНН, URL, source display name, legacy description, legacy financial projection, прочие attributes | Routing/metadata либо исходные claims; нет отдельного разрешения на description usage | Даже наличие поля или технический processing PASS не подтверждает claim | NOT_AUTHORIZED; новые дополнительные claims — PENDING | Не передавать как trusted description facts; не использовать для enrichment/fallback | Сохранять metadata вне LLM input, с источником/указателем; не выдавать за evidence |

Для REGISTRATION в GEO_SOURCE_REGISTRY_V1 используется native mapping provider DADATA/SPARK + evidence_type LEGAL_ADDRESS; typed имена DADATA_LEGAL_ADDRESS/SPARK_LEGAL_ADDRESS в таблице относятся к V2. Проверяется именно applicable версия, без переименования исходного evidence.

`OFFICIAL_WEBSITE_EXPLICIT_ROLE_ADDRESS` и `EGRUL_EXPLICIT_HQ` присутствуют в GEO_SOURCE_REGISTRY_V2, но их providers `active=false`. V2 description policy не вправе сделать их активными. Наличие поддерживаемого типа в файле registry не равно действующей capability. Для любых будущих расширений нужен отдельный upstream approval, вне этой задачи.

## 5. Provenance contract proposal

Общая цепочка: registered Snapshot ID/SHA256 + contract version + row ID → fact pointer/ID → observation ref → assessment ref → decision ref → upstream policy/registry → description authorization ID + policy version/digest → input bundle ID/digest → model URI/config/revision if available + prompt version/digest → generated artifact ID/digest + validation.

- **P1 — identity:** реальные Dadata response ID и Snapshot pointers на native resolution. Отдельные исторические assessment/decision IDs и upstream identity-policy version не встроены. Не выдумывать их; `provenance_mode=SNAPSHOT_EMBEDDED_RESOLUTION`, отсутствующие IDs/version явно null, limitations сохранены.
- **P2 — taxonomy:** реальный source_record_id и pointers на linked source, canonical assignment, outcome. Аналогично нет отдельных native assessment/decision IDs/version. `provenance_mode=SNAPSHOT_EMBEDDED_TAXONOMY`, явные limitations.
- **P3 — GEO:** real geo_approved_fact_id, geo_approval_decision_id, policy_id, source_registry_version, support_evidence_ids, candidate/source refs где доступны. Использовать applicable pinned registry; если evidence type/role applicability нельзя доказать из имеющегося provenance без fetching/enrichment — DENY с CAPABILITY_UNRESOLVED. Не приписывать факт более новой registry version.
- **P4 — finance/workforce:** существующие observation_ids, assessment_ids, decision_id, policy_version/snapshot_digest; совпадение выбранных IDs, значения, периода, dimension и company. Реальные ссылки не заменяются description-local UUID.

Предлагается **явно разрешить P1/P2 pointer-based provenance**, когда native authorization выполнена; это не полная внешняя историческая evidence chain. Если для утверждения policy требуется исключительно отдельный historical ID на каждом шаге, P1/P2 должны остаться DENY до отдельного upstream изменения. На текущем cohort оба варианта дают 0/445, так как identity REVIEW и taxonomy FAIL/пустая независимо от provenance mode.

Description authorization и input — новые логические записи существующего pipeline, не новые upstream facts. В LLM уходят только разрешённые значения и нужная для формулировки семантика; ledger отклонений, сырой source-record текст и legacy descriptions в prompt не передаются.

## 6. Реальное содержимое 445 Snapshot

Единица подсчёта в таблице — компании; по Revenue дополнительно указаны observation counts. Наличие объекта dimensions или записи observation не означает наличие непустого факта.

| Поле / представление | Фактически присутствует | Текущее состояние | Потенциально ALLOW V2 |
|---|---:|---|---:|
| Source/display company name | 445 | SOURCE_DISPLAY; preferred_name_verified=0 у 445 | 0 |
| Verified company name / Dadata identity | 0 | REVIEW + UNVERIFIED_NOT_CHECKED + provider NOT_CHECKED у 445 | 0 |
| Sector | 0 непустых canonical и 0 source values | 445 taxonomy assignments FAIL | 0 |
| Industry | 0 непустых canonical и 0 source values | То же | 0 |
| Subindustry | 0 непустых canonical и 0 source values | То же | 0 |
| Registration region | 0 approved facts; 0 source values | UNKNOWN у 445 | 0 |
| Headquarters | 0 approved facts; 0 source values | UNKNOWN у 445; нет active HQ capability | 0 |
| Operation region | 0 approved facts; 0 source values | UNKNOWN у 445 | 0 |
| Operation location | 0 approved facts | UNKNOWN у 445 | 0 |
| Revenue observation records | 380 компаний / 380 observations | Все trust SOURCE_REPORTED; 374 quality REVIEW, 6 READY | 0 |
| Revenue непустое observation value | 289 | 283 REVIEW + 6 READY; все SOURCE_REPORTED | 0 |
| Revenue observation с отсутствующим value | 91 | SOURCE_REPORTED + REVIEW | 0 |
| Revenue latest_source_reported view с value | 6 | SOURCE_REPORTED | 0 |
| Revenue VERIFIED canonical | 0 | canonical_fact=null у 445; latest_verified NO_USABLE_VALUE у 445 | 0 |
| Employees observation / value / canonical | 0 / 0 / 0 | Нет policy dimensions; observations пусты; native latest_* NOT_FOUND_IN_SUPPLIED_OBSERVATIONS у 445 | 0 |
| Founding year как отдельный авторизуемый fact | 0 | Capability/policy отсутствует | 0 |
| ИНН / identifier_value | 445 | Входной identifier; identity не подтверждена | 0 |
| Source URL | 322 | Входной URL; не evidence о содержимом сайта или identity | 0 |
| Source Description / generated description | 0 / 0 | NOT_GENERATED у 445 | 0 |

Revenue outcome partition: **374 REVIEW + 65 UNKNOWN_WITHIN_DECLARED_SCOPE + 6 FOUND = 445**. FOUND у 6 означает наличие source-reported view, не VERIFIED. Все 380 RFSD observations имеют reference_year=2025; наличие года также не разрешает метрику.

У 65 компаний revenue observations отсутствуют. У 91 observation запись существует, но value отсутствует. Эти состояния нельзя объединять в одно missing. Source-records всего 445, taxonomy assignments всего 445. Для Employees сохраняется native отсутствие evidence, а не выдуманный VERIFIED/UNKNOWN decision.

## 7. Coverage calculation и reason codes

Для каждой компании рассчитывается множество фактов, одновременно удовлетворяющих всем условиям матрицы. Компания учитывается в покрытии один раз, если множество непустое. Значения из разных полей не суммируются как число компаний.

| Результат | Компаний |
|---|---:|
| ≥1 authorized fact по текущей V1 (read-only replay) | 0 |
| ≥1 потенциальный authorized fact по предлагаемой V2 | **0** |
| Ни одного разрешённого факта | **445** |
| Прирост покрытия V2 к V1 | **0** |

V2 не реализована: её покрытие — аналитическое применение матрицы, а не запуск нового engine. Нулевой результат непосредственно следует из отсутствия qualifying facts во всех разрешённых категориях; результат V1 использован как независимая сверка, а не доказательство эквивалентности реализаций.

Предлагаемый ledger: `disposition`, `primary_reason_code`, `reason_codes[]`, `observed_statuses`, `snapshot_pointer`, capability reference, upstream decision refs, policy version. Например, RFSD observation с REVIEW должно сохранять оба основания: SOURCE_REPORTED_NOT_AUTHORIZED и REVIEW. При null value дополнительно NOT_PRESENT с уточнением VALUE_ABSENT; при отсутствии observation — OBSERVATION_ABSENT. CONFLICT не сводится к missing и сохраняется вместе с native REVIEW, если это подтверждено существующим discrepancy/decision.

Обязательные коды: NOT_PRESENT, NOT_AUTHORIZED, REVIEW, UNKNOWN, SOURCE_REPORTED_NOT_AUTHORIZED, CONFLICT; дополнительные: CAPABILITY_NOT_REGISTERED, CAPABILITY_INACTIVE, CAPABILITY_UNRESOLVED, PROVENANCE_INCOMPLETE, UPSTREAM_POLICY_NOT_AUTHORIZED, PENDING_POLICY, UNRESOLVED, INVALID, OUT_OF_SCOPE, REJECTED, DEFERRED. Причины не должны содержать утверждений о новых фактах.

## 8. Canonical input, prompt и validation — требования к будущей реализации

Порядок: identity → sector → industry → subindustry → REGISTRATION → HEADQUARTERS → OPERATION regions/locations → Revenue → Employees. Внутри блока фиксированная сортировка по semantic key/value и stable fact reference. Все подтверждённые operation locations сохраняются. Если потребуется presentation limit, он утверждается отдельно и выполняется детерминированно до LLM с ledger исключений; сейчас limit не предлагается.

Snapshot + description policy version/digest + pinned applicable policy references должны давать byte-identical canonical input. Нет company_reference_year; каждый финансовый факт хранит собственные period, unit, semantics, scope, status, provenance. Отсутствие одной метрики не блокирует другую. При пустом authorization set LLM не вызывается.

Yandex остаётся единственным текущим generative backend. Никакого самостоятельного получения RFSD/SPARK/Dadata/web/legacy financial projection. Provider не выбирает evidence и не определяет доверие. Запрещены расширение claims, внешние знания, догадки, GEO-role transfer, повышение trust и пропуск произвольно выбранных площадок. Validator должен отклонять unsupported attributes, leadership/scale, founding year, выдуманные метрики/периоды/географию. Существующий строгий realization gate и NEEDS_REVIEW не ослабляются этим proposal.

Перед любой будущей реализацией нужны regression cases по active/inactive capability, pinned registry version, role mismatch, unresolved evidence type, pointer provenance, нескольким причинам DENY и покрытию cohort. Сейчас тесты не добавлялись и код не менялся; прежние 351 tests не запускались как новая проверка proposal. Выполнены только read-only integrity/count/replay проверки.

## 9. Решение, ожидающее утверждения

Предлагается утвердить V2 как **capability-specific, fail-closed description policy** с приведённой матрицей, сохранением upstream veto и явным P1/P2 pointer provenance. Это не разрешение включать SOURCE_REPORTED/REVIEW/UNKNOWN, менять upstream policies, активировать providers или пересобирать Snapshot.

Для повышения покрытия позже понадобятся новые допустимые evidence и новые утверждённые Snapshot; их получение — отдельная задача. Число компаний, которое они разблокируют, по текущим данным неизвестно. Не обещается, что одна проверка Dadata разблокирует все 445.

**Approval gate: дождаться отдельного утверждения policy пользователем. Implementation, migration, generation, release и любые изменения окружений не выполняются.**
