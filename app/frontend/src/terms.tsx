import React,{useEffect,useRef,useState} from 'react';
export const terms=[
{"term": "Shadow", "meaning": "Локальная обработка с сохранением кандидатов и evidence.", "purpose": "Проверять результаты до публикации.", "where": "CLI, Snapshot, Dashboard", "related": "Snapshot, Release Candidate", "confusion": "Запись в DEV или PROD."},{"term": "Fact", "meaning": "Утверждение с явным статусом и ссылками на evidence.", "purpose": "Отделять доказательства от решений policy.", "where": "Snapshot, Authorization", "related": "Evidence, Decision", "confusion": "Любое найденное значение; наличие значения не означает VERIFIED."},{"term": "Retry", "meaning": "Новый run с parent_run_id и неизменяемыми входами.", "purpose": "Повторить работу, сохраняя историю.", "where": "CLI retry, Runs", "related": "Parent run, Attempt", "confusion": "Перезапись failed run или автоматическое продолжение."},{"term": "Release Candidate", "meaning": "Неизменяемый локальный manifest входов и выходов выбранного run.", "purpose": "Проверить состав будущей поставки и SHA256.", "where": "Releases, CLI release-candidate", "related": "QG, Release, Projection", "confusion": "Одобрение или публикация; REVIEW не даёт разрешения."},
  {
    "term": "Run",
    "meaning": "Один зарегистрированный запуск pipeline.",
    "purpose": "Объединяет входы, stages, результаты и проверки.",
    "where": "Dashboard, Runs",
    "related": "Stage, Parent run",
    "confusion": "Компания или отдельная попытка stage."
  },
  {
    "term": "Parent run",
    "meaning": "Предыдущий запуск, с которым связан текущий.",
    "purpose": "Сохраняет историю повторного выполнения.",
    "where": "Run / parent, run detail",
    "related": "Run, Lineage",
    "confusion": "Перезапись старого запуска."
  },
  {
    "term": "Attempt",
    "meaning": "Номер попытки выполнения одного stage.",
    "purpose": "Позволяет отличать retry от первого выполнения.",
    "where": "Run detail",
    "related": "Stage, Run",
    "confusion": "Количество обработанных компаний."
  },
  {
    "term": "Stage",
    "meaning": "Отдельный шаг обработки внутри run.",
    "purpose": "Показывает, где появились результаты или ошибка.",
    "where": "Run detail, Current run",
    "related": "Attempt, Quality Gate / QG",
    "confusion": "Весь pipeline."
  },
  {
    "term": "Created",
    "meaning": "Время создания записи, как его вернул backend.",
    "purpose": "Помогает восстановить порядок событий.",
    "where": "Runs",
    "related": "Run, Status",
    "confusion": "Дата актуальности факта о компании; время не пересчитывается интерфейсом."
  },
  {
    "term": "Status",
    "meaning": "Состояние объекта в его собственном контексте.",
    "purpose": "Отличает успех выполнения от качества доказательств.",
    "where": "Все страницы",
    "related": "VERIFIED, FAILED, REVIEW",
    "confusion": "Одинаковый смысл у статуса run и статуса evidence."
  },
  {
    "term": "Company explorer",
    "meaning": "Просмотр того, что pipeline знает о компании.",
    "purpose": "Связывает значения с источниками и решениями.",
    "where": "Companies",
    "related": "Snapshot, Provenance",
    "confusion": "Форма редактирования компании."
  },
  {
    "term": "Review Queue",
    "meaning": "Список результатов, требующих внимания, и причин отказа authorization.",
    "purpose": "Даёт объяснение отсутствующих разрешённых фактов.",
    "where": "Review Queue",
    "related": "REVIEW, Authorization",
    "confusion": "Автоматическое разрешение или очередь публикации."
  },
  {
    "term": "Artifact",
    "meaning": "Файл входа или результата, зарегистрированный с ID и hash.",
    "purpose": "Позволяет проверить конкретные использованные bytes.",
    "where": "Artifacts, run detail",
    "related": "Immutable artifact, SHA256",
    "confusion": "Произвольный файл вне registry."
  },
  {
    "term": "Immutable artifact",
    "meaning": "Сохранённая неизменяемая версия artifact.",
    "purpose": "Защищает воспроизводимость результата.",
    "where": "Artifacts",
    "related": "Artifact, Baseline",
    "confusion": "Гарантия истинности содержимого или невозможность читать файл."
  },
  {
    "term": "Immutable artifact registry",
    "meaning": "Реестр неизменяемых входов и выходов, их hashes и связей.",
    "purpose": "Позволяет проверить происхождение и целостность.",
    "where": "Artifacts",
    "related": "Artifact, Lineage",
    "confusion": "Редактор данных или хранилище только последней версии."
  },
  {
    "term": "Provenance",
    "meaning": "Доказательная цепочка: откуда взялось значение и почему принято решение.",
    "purpose": "Позволяет проверить обоснование факта.",
    "where": "Company detail, Evidence inspector",
    "related": "Observation, Assessment, Decision",
    "confusion": "Один URL без связи с конкретным фактом."
  },
  {
    "term": "Lineage",
    "meaning": "Связи producer/consumer между запусками, stages и artifacts.",
    "purpose": "Позволяет проследить движение данных.",
    "where": "Artifacts, Runs",
    "related": "Provenance, Parent run",
    "confusion": "Подтверждение качества факта само по себе."
  },
  {
    "term": "Observation",
    "meaning": "Нормализованное наблюдение из источника.",
    "purpose": "Сохраняет отдельные значения до выбора canonical.",
    "where": "Financial details, provenance",
    "related": "Assessment, SOURCE_REPORTED",
    "confusion": "Уже выбранный verified факт."
  },
  {
    "term": "Assessment",
    "meaning": "Оценка наблюдения по действующей policy.",
    "purpose": "Проверяет допустимость, статус и измерительную семантику.",
    "where": "Financial details, provenance",
    "related": "Observation, Decision",
    "confusion": "Новый источник данных."
  },
  {
    "term": "Decision",
    "meaning": "Явное решение о выборе, разрешении или отказе.",
    "purpose": "Делает результат объяснимым и проверяемым.",
    "where": "Company detail, Review Queue",
    "related": "Assessment, Authorization",
    "confusion": "Скрытое редактирование первоисточника."
  },
  {
    "term": "Canonical",
    "meaning": "Представление, выбранное действующим механизмом из допустимых данных.",
    "purpose": "Даёт согласованный основной факт.",
    "where": "Snapshot, financial details",
    "related": "Decision, VERIFIED",
    "confusion": "Любое последнее значение или автоматическая истина."
  },
  {
    "term": "SOURCE_REPORTED",
    "meaning": "Значение сообщено источником, но не имеет статуса VERIFIED.",
    "purpose": "Сохраняет полезные данные без повышения уровня доверия.",
    "where": "Financial details, review",
    "related": "VERIFIED, Observation",
    "confusion": "Подтверждённый exact факт или разрешение для description."
  },
  {
    "term": "VERIFIED",
    "meaning": "Факт удовлетворяет условиям проверки своей категории.",
    "purpose": "Отделяет доказанные состояния от неподтверждённых.",
    "where": "Company detail, badges",
    "related": "Capability, Authorization",
    "confusion": "Универсальная гарантия всех полей компании или разрешение публикации."
  },
  {
    "term": "REVIEW",
    "meaning": "Результат требует проверки или не прошёл условия автоматического принятия.",
    "purpose": "Не позволяет скрыть неопределённость.",
    "where": "Review Queue, details",
    "related": "UNKNOWN, CONFLICT",
    "confusion": "VERIFIED или автоматически неверный факт."
  },
  {
    "term": "UNKNOWN",
    "meaning": "Достаточного знания о значении нет.",
    "purpose": "Сохраняет отсутствие знания явно.",
    "where": "Snapshot, GEO, review",
    "related": "REVIEW, SOURCE_REPORTED",
    "confusion": "FALSE, ноль или доказанное отсутствие деятельности."
  },
  {
    "term": "CONFLICT",
    "meaning": "Допустимые сведения расходятся.",
    "purpose": "Предотвращает незаметный выбор удобного значения.",
    "where": "Details, review",
    "related": "Decision, REVIEW",
    "confusion": "Обычное отсутствие данных."
  },
  {
    "term": "FAILED",
    "meaning": "Шаг или проверка завершились ошибкой.",
    "purpose": "Показывает необходимость диагностики и контролируемого retry.",
    "where": "Runs, Diagnostics",
    "related": "Attempt, BLOCKED",
    "confusion": "Отрицательный бизнес-факт о компании."
  },
  {
    "term": "BLOCKED",
    "meaning": "Дальнейшее действие запрещено или не выполнены его условия.",
    "purpose": "Сохраняет границы выполнения и authorization.",
    "where": "Diagnostics, review",
    "related": "Authorization, WAITING",
    "confusion": "Успешное выполнение."
  },
  {
    "term": "WAITING",
    "meaning": "Ожидается вход или выполнение предварительного условия.",
    "purpose": "Отличает ожидание от активной обработки.",
    "where": "Runs, Dashboard",
    "related": "BLOCKED, Status",
    "confusion": "Готовность или verified evidence."
  },
  {
    "term": "Snapshot",
    "meaning": "Версия собранного состояния компании с provenance.",
    "purpose": "Даёт downstream согласованный набор входов.",
    "where": "Company detail",
    "related": "Canonical, Artifact",
    "confusion": "Live-доступ к источнику или опубликованная запись."
  },
  {
    "term": "Quality Gate / QG",
    "meaning": "Явная проверка допустимости результата этапа.",
    "purpose": "Фиксирует PASS, REVIEW или FAIL с объяснением.",
    "where": "Dashboard, run detail, Diagnostics",
    "related": "Stage, Assessment",
    "confusion": "Общая экспертная оценка качества всей базы."
  },
  {
    "term": "Authorization",
    "meaning": "Решение policy о допустимости использования конкретного факта.",
    "purpose": "Не допускает неподтверждённые факты в description input.",
    "where": "Review Queue, Company detail",
    "related": "Capability, Decision",
    "confusion": "Авторизация пользователя или Release approval."
  },
  {
    "term": "Capability",
    "meaning": "Разрешённая комбинация provider, evidence type и роли/метрики.",
    "purpose": "Ограничивает область доказательной силы источника.",
    "where": "Details, authorization",
    "related": "Authorization, VERIFIED",
    "confusion": "Разрешение использовать источник для любых утверждений."
  },
  {
    "term": "Release",
    "meaning": "Контролируемый пакет, предназначенный для отдельного approval/publication процесса.",
    "purpose": "Отделяет подготовку данных от публикации.",
    "where": "Releases",
    "related": "Projection, Authorization",
    "confusion": "Run или разрешённая публикация; controls сейчас выключены."
  },
  {
    "term": "Projection",
    "meaning": "Представление данных для целевой системы.",
    "purpose": "Отделяет внутренние evidence от формата назначения.",
    "where": "Budibase",
    "related": "Release, Dry-run",
    "confusion": "Запись в PROD; текущая projection не построена."
  },
  {
    "term": "Dry-run",
    "meaning": "Проверка предполагаемого действия без применения его к целевой системе.",
    "purpose": "Позволяет изучить результат до отдельного разрешения.",
    "where": "Budibase",
    "related": "Projection, Release",
    "confusion": "Уже выполненная синхронизация; NOT YET BUILT означает, что dry-run ещё не создан."
  },
  {
    "term": "Baseline",
    "meaning": "Зафиксированная исходная версия для сравнения и integrity checks.",
    "purpose": "Сохраняет точку воспроизводимости.",
    "where": "Dashboard, Diagnostics",
    "related": "Immutable artifact, SHA256",
    "confusion": "Последние live данные или право изменять policy."
  },
  {
    "term": "Semantic digest",
    "meaning": "Hash определённой содержательной части результата.",
    "purpose": "Позволяет сравнить её между повторными прогонами.",
    "where": "Pre-Scale Readiness",
    "related": "SHA256, Snapshot",
    "confusion": "Hash всего ZIP: timestamps/run IDs могут не входить в semantic scope."
  },
  {
    "term": "SHA256",
    "meaning": "Контрольный hash точной последовательности bytes.",
    "purpose": "Выявляет изменение файла.",
    "where": "Artifacts, Baseline",
    "related": "Artifact, Semantic digest",
    "confusion": "Электронная подпись или доказательство достоверности содержимого."
  },
  {
    "term": "Run scope",
    "meaning": "Выбранный run для просмотра его результатов.",
    "purpose": "Отделяет конкретный запуск от исторического корпуса.",
    "where": "Companies, Review Queue",
    "related": "Run, Snapshot",
    "confusion": "Изменение данных: поле только выбирает read-only scope."
  }
];
export const orientation:Record<string,string>={Dashboard:'Общее состояние pipeline, проверки и границы разрешённых действий.',Runs:'Запуски pipeline: stages, retries, использованные входы и полученные выходы.',Companies:'Что pipeline знает о компании и на каких доказательствах основаны эти сведения.','Review Queue':'Причины отказов authorization и состояния, требующие внимания; решения здесь не изменяются.',Artifacts:'Неизменяемые входы и выходы: hashes, происхождение и связи между этапами.',Diagnostics:'Целостность runtime, незавершённые запуски и актуальность pre-scale проверок.',Releases:'Просмотр release-состояния; approval и publication недоступны.',Budibase:'Просмотр границы интеграции; запись и публикация не разрешены.'};
export function TermsHelp({initial,onClose}:{initial:string,onClose:()=>void}){
 const [query,setQuery]=useState(initial);const box=useRef<HTMLDivElement>(null);const search=useRef<HTMLInputElement>(null);
 useEffect(()=>{const previous=document.activeElement as HTMLElement;search.current?.focus();return()=>previous?.focus()},[]);
 function keys(e:React.KeyboardEvent){if(e.key==='Escape'){e.preventDefault();onClose()}if(e.key==='Tab'){const nodes=box.current?.querySelectorAll<HTMLElement>('button,input,a[href],[tabindex="0"]');if(!nodes?.length)return;const first=nodes[0],last=nodes[nodes.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}}}
 const found=terms.filter(t=>Object.values(t).join(' ').toLowerCase().includes(query.trim().toLowerCase()));
 return <div className="help-backdrop" onClick={e=>{if(e.target===e.currentTarget)onClose()}}><div ref={box} className="help-drawer" role="dialog" aria-modal="true" aria-labelledby="terms-title" onKeyDown={keys}><div className="help-head"><div className="panelhead"><h2 id="terms-title">Terms · Термины</h2><button onClick={onClose}>Закрыть справку ×</button></div><label htmlFor="term-search">Поиск термина или объяснения</label><input ref={search} id="term-search" value={query} onChange={e=>setQuery(e.target.value)}/><span className="muted">{found.length} терминов</span></div>{!found.length&&<p>Термины не найдены</p>}{found.map(t=><article key={t.term}><h3>{t.term}</h3><dl>{[['Что означает',t.meaning],['Зачем нужен',t.purpose],['Где встречается',t.where],['Связанные термины',t.related],['Не путать с',t.confusion]].map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl></article>)}</div></div>
}
