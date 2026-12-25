import { loadDashboard, loadParticipant, loadReportContext, saveNote, saveReport, changeAccess, STAT_LABELS } from './admin-client.mjs';
import { ACCESS_LABELS, REVIEW_LABELS, escapeHTML as esc, createDraft, filterParticipants, createDiagnostic, choiceMarkup, mountChoice, reportKindLabel, reportOriginLabel, incidentCategoryLabel, incidentPresentation, participantName, createBetaSummary } from './admin-controls.mjs';
const rangeOptions=[{value:'1',label:'Сегодня'},{value:'7',label:'7 дней'},{value:'30',label:'30 дней'}];
const filterOptions=[{value:'all',label:'Все участники'},{value:'admin',label:'Администраторы'},{value:'approved',label:'Допущенные'},{value:'idle',label:'Без практики 3 дня'},{value:'revoked',label:'Доступ отозван'},{value:'trusted',label:'Доверенный доступ'}];
const reviewOptions=Object.entries(REVIEW_LABELS).map(([value,label])=>({value,label}));
const icon = name => `<svg aria-hidden="true"><use href="./assets/icons.svg#${name}"/></svg>`;
const button=(text,attrs='',kind='')=>`<button type="button" class="br-button ${kind}" ${attrs}>${esc(text)}</button>`;
const pill=(text,kind='')=>`<span class="br-pill ${kind}">${esc(text)}</span>`;
const empty=text=>`<div class="br-empty">${esc(text)}</div>`;
const date=value=>value?new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Prague',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(value)):'—';
const money=value=>Number.isSafeInteger(value)?`$${(value/1000000).toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:6})}`:'Неизвестно';
const name=participantName;
const person=(s,id)=>s.data?.participants.find(row=>row.id===id)||{id};
const heading=(title,subtitle,action='')=>`<div class="br-heading"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div>${action}</div>`;
const task=(title,detail,attrs,action='Посмотреть',attention=false)=>`<article class="br-task ${attention?'attention':''}"><div class="br-task-icon">${icon(attention?'info':'message-circle')}</div><div><strong>${esc(title)}</strong><p>${esc(detail)}</p></div>${button(action,attrs)}</article>`;
const fact=(label,value)=>`<div class="br-fact"><span>${esc(label)}</span><b>${esc(value)}</b></div>`;
const stat=(label,value,description)=>`<div class="br-stat"><span>${esc(label)}</span><strong>${value}</strong><p>${esc(description)}</p></div>`;
const eventLabels={...STAT_LABELS,feedback_opened:'Открыта страница ответа или разбора (прежний учёт)',text_received:'Получено текстовое сообщение',voice_received:'Получено голосовое сообщение',reply_delivered:'Доставлен ответ',practice_started:'Начата практика',quota_reached:'Достигнута квота',report_submitted:'Отправлено обращение',reminder_sent:'Отправлено напоминание'};
const activity=user=>user.last_activity_at?date(user.last_activity_at):'Нет практики в сохранённой истории';
const disabled=s=>s.writing||s.refreshing||s.stale||!s.data||Boolean(s.fatal)||Boolean(s.user&&(s.detailLoading||s.detailError));
const accessKind=status=>status==='pending'?'warn':status==='revoked'?'red':'';
const bounded=(data,key)=>data?.[`${key}_truncated`]?`<p class="br-warning">Показаны только последние 100 записей. Это не полная история.</p>`:'';
function reportDraft(s,row) {
  if(!s.reportDrafts.has(row.id)) s.reportDrafts.set(row.id,createDraft({text:JSON.stringify({status:row.status,note:row.review_note}),version:row.version}));
  return s.reportDrafts.get(row.id);
}
function noteDraft(s,row) {
  if(!s.noteDrafts.has(row.id)) s.noteDrafts.set(row.id,createDraft(row.note));
  return s.noteDrafts.get(row.id);
}
export function createAdminState(query='') {
  const params=new URLSearchParams(query);
  const user=params.get('participant'); const validUser=/^[1-9]\d{0,15}$/.test(user||'')&&Number.isSafeInteger(Number(user));
  const users=params.get('view')==='participants';
  return {reportContext:null,contextLoading:false,contextError:null,page:users?'users':'overview',user:users&&validUser?Number(user):null,issue:null,event:null,sub:'reports',filter:users&&params.get('filter')==='pending'?'pending':'all',search:'',issueFilter:'all',incidentFilter:'all',days:7,data:null,detail:null,detailError:null,detailLoading:false,error:null,fatal:null,refreshing:false,stale:false,loadedAt:0,writing:false,confirm:null,accessPending:null,noteDrafts:new Map(),reportDrafts:new Map(),uncertainNotes:new Set(),uncertainReports:new Set(),diagnosticComment:false,summaryComments:false};
}
function overview(s) {
  const d=s.data,o=d.overview;
  const notStarted=d.participants.filter(p=>!p.is_admin&&['approved','trusted'].includes(p.access_status)&&!p.trial_started_at);
  const idle=filterParticipants(d.participants,'idle','',d.generated_at).filter(p=>p.trial_started_at);
  const reports=d.reports.filter(row=>row.status!=='done');
  const queue=(o.pending?task(`${o.pending} заявок на доступ`,'Новые участники ждут решения.','data-do="pending"','Открыть заявки',true):'')+
    notStarted.slice(0,3).map(p=>task(`${name(p)} пока не начал`,'Доступ есть, первая подтверждённая практика ещё не состоялась.',`data-user="${p.id}"`,'Карточка',true)).join('')+
    idle.slice(0,3).map(p=>task(`${name(p)}: перерыв от 3 дней`,'Последняя практика: '+activity(p)+'. Это не доказанная причина ухода.',`data-user="${p.id}"`,'Карточка')).join('')+
    reports.slice(0,4).map(row=>task(`Обращение №${row.id}: ${reportKindLabel(row.kind)}`,`${name(person(s,row.user_id))} · ${REVIEW_LABELS[row.status]}`,`data-issue="${row.id}"`,'Разобрать')).join('');
  return heading('Бета под контролем','Кому помочь и что проверить сегодня',choiceMarkup('br-range','Период практики',rangeOptions,s.days,s.writing||s.refreshing))+
    `<div class="br-stats">${stat('Места',`${o.occupied} <small>/ ${o.capacity}</small>`,`${o.approved} допущено по заявкам · без админов`)}${stat('Практиковались',String(o.active_users),`${s.days===1?'Сегодня':`За ${s.days} дней`} · кроме вас`)}${stat('Учтено сегодня',money(d.costs.daily.known_actual_micro),`${money(d.costs.daily.reserved_micro)} в резерве`)}</div>`+
    `<section><div class="br-section-head"><h2>Требует внимания</h2>${pill('Рабочая очередь','neutral')}</div>${queue||empty('Сейчас очередь пуста. Новые заявки и обращения появятся здесь.')}${o.open_reports>reports.length?`<p class="br-note br-gap">Незакрытых обращений всего: ${o.open_reports}. В загруженном списке: ${reports.length}.</p>`:''}</section>`+
    `<section class="br-section"><div class="br-section-head"><h2>Последние отзывы</h2>${button('Все отзывы','data-do="feedback"','flat')}</div>${feedbackRows(s,d.feedback.slice(0,2))}</section>`+
    `<details class="br-disclosure br-box" id="br-analysis-summary"><summary>Сводка для анализа</summary><p class="br-note">Показатели практики и расходов, статусы участников, отзывы, обращения и технические события из текущего снимка. Списки ограничены: до 200 участников и по 100 последних отзывов, обращений и событий. Признаки неполноты и дата снимка сохранятся в файле.</p><label class="br-check"><input type="checkbox" id="br-summary-comments" ${s.summaryComments?'checked':''}><span>Включить комментарии отзывов и обращений, чтобы разобрать отмеченные участниками плюсы и проблемы</span></label><p class="br-note">Файл сохраняется только на ваше устройство. Имена, заметки владельца, диалоги и аудио не включаются. Для передачи на анализ отправьте его вручную.</p><div class="br-gap">${button('Скачать сводку JSON','data-export-summary="true"')}</div></details>`;
}
function userRows(s) {
  const rows=filterParticipants(s.data.participants,s.filter,s.search,s.data.generated_at);
  if(!rows.length) return empty(s.filter==='pending'?'Новых заявок в загруженном списке нет.':'По этим условиям участники не найдены.');
  return `<table class="br-table"><thead><tr><th>Участник</th><th>Доступ</th><th>Входящие</th><th>Ответы</th><th></th></tr></thead><tbody>${rows.map(p=>`<tr><td><div class="br-person"><span class="br-avatar" aria-hidden="true">${esc(String(p.id).slice(-2))}</span><div><b>${esc(name(p))}</b><span class="br-muted">ID ${p.id} · ${esc(p.language_level||'Уровень не выбран')} · ${({ru:'Русский',uk:'Украинский',en:'Английский'}[p.interface_language])}</span><span class="br-muted">${esc(activity(p))}</span></div></div></td><td data-label="Доступ">${pill(p.is_admin?'Админ':ACCESS_LABELS[p.access_status],accessKind(p.access_status))}</td><td data-label="Входящие" class="br-num">${p.stats.incoming_text} текст / ${p.stats.incoming_voice} голос</td><td data-label="Доставлено ответов" class="br-num">${p.stats.assistant_replies}</td><td>${button('Карточка',`data-user="${p.id}"`)}</td></tr>`).join('')}</tbody></table>`;
}
function users(s) {
  return heading('Участники',`${s.data.overview.occupied} из ${s.data.overview.capacity} мест занято за всё время`)+
    `<div class="br-tabs" role="group" aria-label="Раздел участников"><button type="button" data-users-segment="pending" aria-pressed="${s.filter==='pending'}">Заявки <span class="br-count">${s.data.overview.pending}</span></button><button type="button" data-users-segment="all" aria-pressed="${s.filter!=='pending'}">Участники</button></div>`+
    (s.filter==='pending'?`<p class="br-note">Проверьте заявку в карточке и подтвердите допуск. Уведомление о допуске может быть отправлено ботом.</p>`:'')+
    `<div class="br-toolbar"><label>Найти участника<input class="br-input" id="br-search" type="search" placeholder="Telegram или ID" value="${esc(s.search)}" autocomplete="off"></label>${s.filter==='pending'?'':choiceMarkup('br-user-filter','Показать',filterOptions,s.filter)}</div><p class="br-note">Статистика за ${s.days} дн. без вашего аккаунта. У администраторов также учтены сохранённые сообщения без события приёма.</p>${s.data.participants_truncated?'<p class="br-warning">Поиск и фильтры действуют на этой странице.</p>':''}${s.data.participants_truncated?`<div class="br-inline br-gap">${s.data.participants_offset?button('Назад','data-do="prev-users"'):''}<span>Страница ${1+(s.data.participants_offset||0)/200}</span>${s.data.participants_more?button('Далее','data-do="next-users"'):''}</div>`:''}<div id="br-user-rows">${userRows(s)}</div>`;
}
function draftConflict(draft,kind) {
  if(!draft.conflict) return '';
  return `<div class="br-conflict" role="alert"><p>Запись изменена в другой вкладке. Ваш черновик сохранён. Проверьте текущий текст перед повторным сохранением.</p><pre>${esc(draft.serverText)}</pre>${button('Сохранить мой вариант поверх текущего',`data-do="rebase-${kind}"`)}</div>`;
}
function metricGrid(stats) { return `<div class="br-metrics">${Object.entries(STAT_LABELS).filter(([key])=>!['feedback_tab_opened','hint_opened'].includes(key)).map(([key,label])=>`<div class="br-metric"><span>${esc(label)}</span><b>${Number.isSafeInteger(stats[key])?stats[key]:'—'}</b></div>`).join('')}</div>`; }
function usageValue(usage,key) { const remaining=usage[`${key}_remaining`],limit=usage[`${key}_limit`];return remaining===null||limit===null?'Без личного лимита':`${remaining} из ${limit}`; }
function userDetail(s) {
  const back=`<div class="br-back">${button('К участникам','data-do="back-users"','flat')}</div>`;
  if(!s.detail||s.detail.id!==s.user) return back+heading(`Участник ${s.user}`,'Карточка загружается отдельно от общего списка')+(s.detailError?empty('Карточку не удалось загрузить. Нажмите «Обновить».'):empty('Загружаем карточку…'));
  const p=s.detail,draft=noteDraft(s,p); const busy=disabled(s); const action=s.accessPending?.userId===p.id?s.accessPending:null;
  const controls=p.is_admin?'<p class="br-note br-admin">Администратор · не занимает место в бете. В счётчики входят и сохранённые сообщения, для которых в истории нет события приёма.</p>':p.access_status==='trusted'?'<p class="br-note">Доверенный доступ управляется настройками сервера.</p>':p.access_status==='approved'?button('Отозвать доступ',`data-do="revoke" ${busy||s.accessPending?'disabled':''}`,'danger'):button(p.access_status==='revoked'?'Вернуть доступ':'Допустить',`data-do="admit" ${busy||s.accessPending?'disabled':''}`,'primary');
  const confirm=s.confirm?.userId===p.id?`<section class="br-confirm" role="alertdialog" aria-labelledby="br-confirm-title" aria-describedby="br-confirm-description" tabindex="-1"><h3 id="br-confirm-title">${s.confirm.action==='admit'?'Допустить участника?':'Отозвать доступ?'}</h3><p id="br-confirm-description">${esc(name(p))} · ID ${p.id}. ${s.confirm.action==='admit'?'Сервер проверит свободные места и триалы. Бот может отправить приветствие.':'Участник сохранит занятое место в лимите за всё время. Это не сброс истории или расходов.'}</p><div class="br-inline">${button('Подтвердить',`data-do="confirm-access" ${busy?'disabled':''}`,'primary')}${button('Отмена',`data-do="cancel-access" ${s.writing?'disabled':''}`)}</div></section>`:'';
  const unresolved=action?`<section class="br-confirm" role="status"><p>${s.writing?'Сохраняем решение…':'Результат действия пока не подтверждён. Повтор проверит ту же операцию; новое приветствие повторно не отправляется.'}</p>${button('Проверить результат той же операции',`data-do="retry-access" ${busy?'disabled':''}`)}</section>`:'';
  return back+heading(name(p),`ID ${p.id} · ${({ru:'Русский',uk:'Украинский',en:'Английский'}[p.interface_language])} · ${p.response_mode==='voice'?'Голосовые ответы':'Текстовые ответы'}`,pill(p.is_admin?'Админ':ACCESS_LABELS[p.access_status],accessKind(p.access_status)))+controls+confirm+unresolved+
    `<div class="br-detail-grid"><section class="br-box"><h3>Практика и доступ</h3><div class="br-facts">${fact('Уровень',p.language_level||'Не выбран')}${fact('Заявка',date(p.requested_at))}${fact('Допуск',date(p.admitted_at))}${fact('Начало триала',p.is_admin?'Без триала':p.trial_started_at?date(p.trial_started_at):'Первая доставка ещё не состоялась')}${fact('Последняя подтверждённая практика',activity(p))}</div><p class="br-note br-gap">Практика — вход участника и связанный ответ, принятый Telegram API. Это не время последнего открытия бота.</p></section><section class="br-box"><h3>Осталось в текущем периоде</h3><div class="br-facts">${fact('Ответы',usageValue(p.usage,'llm'))}${fact('Озвучки',usageValue(p.usage,'tts'))}${fact('Распознавание голоса',usageValue(p.usage,'asr'))}${fact('Секунд голоса',usageValue(p.usage,'asr_seconds'))}${fact('Обновление периода',date(p.usage.reset_at))}</div><p class="br-note br-gap">Период: ${esc(({trial:'Триал',daily:'День',admin:'Администратор'})[p.usage.period]||p.usage.period)}. Остатки рассчитаны сервером.</p></section></div>`+
    `<section class="br-box"><h3>Активность ${s.days===1?'сегодня':`за ${s.days} дней`}</h3><p class="br-note">После начала отслеживания ${esc(date(s.data.tracking_since))} учитываются открытия вкладок. Ответы, озвучки и прежние события — по сохранённой истории выбранного периода. Открытия учитываются один раз для ответа / итога / источника в день, а не при каждом нажатии. Они не подтверждают чтение, прослушивание или усвоение. Разбор считается при открытии вкладки с ошибками. Текст ответа, советы без ошибок и пустой разбор не увеличивают этот счётчик.</p>${metricGrid(p.stats)}<details class="br-disclosure"><summary>Сохранённые показатели за всё время</summary><p class="br-note">Исторические входящие — из сохранённых сообщений и голосовых заданий. История могла быть удалена. Новые типы открытий до начала отслеживания неизвестны; прежние сохранённые события могут быть старше этой даты.</p>${metricGrid(p.lifetime_stats)}</details><p class="br-note br-gap">Доставлено = принятие Telegram API. Распознанное голосовое не считается вторым текстовым входом.</p></section>`+
    `<section class="br-box"><h3>Заметка владельца</h3><label>Видна только вам<textarea id="br-user-note" maxlength="2000" ${s.writing?'disabled':''}>${esc(draft.text)}</textarea></label>${draftConflict(draft,'note')}${s.uncertainNotes.has(p.id)?'<p class="br-warning">Ответ о сохранении не получен. Нажмите «Обновить», чтобы сверить версию. Черновик сохранён в этой вкладке.</p>':''}<div class="br-inline br-gap">${button(s.writing?'Сохраняем…':'Сохранить заметку',`data-do="save-note" ${busy||draft.conflict||s.uncertainNotes.has(p.id)?'disabled':''}`,'primary')}${button('Удалить заметку',`data-do="clear-note" ${busy||draft.conflict||s.uncertainNotes.has(p.id)?'disabled':''}`)}</div><p class="br-note br-gap">Удаление очищает только заметку после сохранения. Несохранённые черновики остаются в этой вкладке до закрытия страницы.</p></section>`+
    `<section class="br-section"><h2>Обращения участника</h2>${bounded(p,'reports')}${reportRows(s,p.reports)}</section><section class="br-section"><h2>Отзывы участника</h2>${bounded(p,'feedback')}${feedbackRows(s,p.feedback)}</section><section class="br-section"><h2>История событий</h2>${p.timeline_truncated?'<p class="br-warning">История событий ограничена последними записями.</p>':''}${p.timeline.length?`<ul class="br-timeline">${p.timeline.map(row=>`<li><time>${esc(date(row.created_at))}</time>${esc(eventLabels[row.name]||row.name)}${row.reply_id?` · ответ ${esc(row.reply_id)}`:''}${row.job_id?` · задание ${esc(row.job_id)}`:''}</li>`).join('')}</ul>`:empty('Событий за выбранный период нет.')}<p class="br-note">Новые типы событий доступны с начала отслеживания, прежние могут быть старше. Полные диалоги и аудио не загружаются.</p></section>`;
}
function reportRows(s,rows) {
  return rows.length?rows.map(row=>`<article class="br-review"><div class="br-section-head"><div class="br-inline">${pill(REVIEW_LABELS[row.status],row.status==='new'?'warn':row.status==='done'?'neutral':'')}<span class="br-muted">№${row.id} · ${esc(reportKindLabel(row.kind))}</span></div><span class="br-muted">${esc(date(row.created_at))}</span></div><h3>${esc(name(person(s,row.user_id)))}</h3><p>${esc(row.comment||'Без комментария')}</p><p class="br-note">Ответ №${esc(row.reply_id??'не указан')} · Вкладка: ${esc(reportOriginLabel(row.origin_view))}</p>${button('Разобрать обращение',`data-issue="${row.id}"`,'flat')}</article>`).join(''):empty('Обращений в этом списке нет.');
}
function feedbackRows(s,rows) {
  return rows.length?rows.map(row=>`<article class="br-review"><div class="br-inline">${pill(/^[1-5]$/.test(row.value)?`${row.value} из 5`:`Оценка ответа: ${row.value}`,'neutral')}<b>${esc(name(person(s,row.user_id)))}</b><span class="br-muted">${esc(date(row.created_at))}</span></div><p>${esc(row.comment||'Без комментария')}</p>${button('Карточка участника',`data-user="${row.user_id}"`,'flat')}</article>`).join(''):empty('Отзывов пока нет.');
}
function issues(s) {
  return heading('Обращения и отзывы','Последние обращения за всё время. Период практики эту очередь не скрывает.')+
    `<div class="br-tabs" role="group" aria-label="Тип обратной связи"><button type="button" data-sub="reports" aria-pressed="${s.sub==='reports'}">Обращения <span class="br-count">${s.data.overview.open_reports}</span></button><button type="button" data-sub="feedback" aria-pressed="${s.sub==='feedback'}">Отзывы о боте</button></div>`+
    (s.sub==='feedback'?`<p class="br-note">Оценки 1–5 и прежние оценки yes / partly / no показаны отдельно по типу.</p>${bounded(s.data,'feedback')}${feedbackRows(s,s.data.feedback)}`:choiceMarkup('br-report-filter','Статус',[{value:'all',label:'Все обращения'},...reviewOptions],s.issueFilter)+bounded(s.data,'reports')+reportRows(s,s.data.reports.filter(row=>s.issueFilter==='all'||row.status===s.issueFilter)));
}
function reportById(s,id) { return s.data?.reports.find(row=>row.id===id)||s.detail?.reports.find(row=>row.id===id); }
function diagnosticSection(s,kind,id) {
  return `<section class="br-diagnostic"><h3>Диагностика этого случая</h3><p class="br-note br-gap">Файл JSON сохранится только на ваше устройство: категория, идентификаторы и состояние. Его можно передать для расследования вручную. Диалоги, аудио и данные авторизации не включаются.</p><label class="br-check"><input type="checkbox" id="br-include-comment" ${s.diagnosticComment?'checked':''}><span>Включить явный комментарий из связанного обращения для расследования</span></label>${button('Скачать JSON этого случая',`data-export="${kind}" data-id="${id}"`)}</section>`;
}
function linkedReportContext(s,row) {
  const context=s.reportContext?.report_id===row.id && s.reportContext.user_id===row.user_id && s.reportContext.reply_id===row.reply_id?s.reportContext:null;
  const title='<h3>Связанный ответ и разбор</h3>';
  if(s.contextLoading)return `<section class="br-box">${title}<p class="br-note br-gap" role="status">Загружаем этот случай…</p></section>`;
  const error=s.contextError?`<p class="br-warning">${s.contextError==='not-found'?'Связанный ответ больше недоступен. История могла быть удалена.':'Не удалось загрузить связанный ответ. Попробуйте ещё раз.'}</p>`:'';
  if(!context)return `<section class="br-box">${title}<p class="br-note br-gap">По запросу покажем реплику участника, ответ бота и сохранённый разбор только этого обращения. Эти тексты не входят в JSON-выгрузки.</p>${error}<div class="br-gap">${button('Показать связанный ответ и разбор','data-do="load-report-context"')}</div></section>`;
  const textBlock=(label,value)=>value?`<div class="br-gap"><strong>${esc(label)}</strong><p class="br-feedback-comment">${esc(value)}</p></div>`:'';
  const status=({evaluated:'Оценён',not_evaluated:'Без оценки',clarification:'Уточнение',superseded:'Оценка отозвана'})[context.feedback_status];
  return `<section class="br-box">${title}<p class="br-note br-gap">Ответ №${context.reply_id} · ${esc(status)}. Только этот случай; тексты не включаются в экспорт.</p>${context.truncated?'<p class="br-warning">Длинные фрагменты сокращены. Показан не весь текст.</p>':''}${textBlock('Реплика участника',context.source_text)}${textBlock('Ответ бота',context.reply_cs)}${textBlock('Общее пояснение',context.note_ru)}${context.corrections.map(item=>`<div class="br-review"><strong>${item.kind==='advice'?'Совет':'Исправление'}</strong>${textBlock('Было',item.original)}${textBlock('Стало',item.corrected)}${textBlock('Почему',item.explanation_ru)}</div>`).join('')}<div class="br-gap">${button('Скрыть тексты этого случая','data-do="hide-report-context"','flat')}</div></section>`;
}
function issueDetail(s) {
  const row=reportById(s,s.issue);
  if(!row) return heading('Обращение недоступно','Оно могло не войти в последние 100 записей. Откройте карточку участника.')+button('К обращениям','data-do="back-issues"');
  const draft=reportDraft(s,row),value=JSON.parse(draft.text),busy=disabled(s);
  const incidents=[...s.data.incidents,...(s.detail?.incidents||[])].filter(item=>item.user_id===row.user_id&&row.reply_id!==null&&item.reply_id===row.reply_id);
  return `<div class="br-back">${button('К обращениям','data-do="back-issues"','flat')}</div>`+heading(`Обращение №${row.id}`,`${reportKindLabel(row.kind)} · ${date(row.created_at)}`,pill(REVIEW_LABELS[row.status],row.status==='new'?'warn':''))+
    `<section class="br-box"><div class="br-section-head"><h3>Комментарий участника</h3>${button(name(person(s,row.user_id)),`data-user="${row.user_id}"`,'flat')}</div><p class="br-feedback-comment">${esc(row.comment||'Без комментария')}</p><p class="br-note br-gap">Связанный ответ: ${row.reply_id??'не указан'}. Вкладка: ${esc(reportOriginLabel(row.origin_view))}. Исходный комментарий остаётся неизменным.</p></section>`+
    linkedReportContext(s,row)+
    `<section class="br-box"><h3>Разбор владельца</h3>${choiceMarkup('br-review-status','Статус',reviewOptions,value.status,s.writing)}<label class="br-gap">Внутренняя заметка<textarea id="br-issue-note" maxlength="2000" ${s.writing?'disabled':''}>${esc(value.note)}</textarea></label>${draftConflict(draft,'report')}${s.uncertainReports.has(row.id)?'<p class="br-warning">Сохранение не подтверждено. Нажмите «Обновить», чтобы сверить версию. Ваш черновик сохранён.</p>':''}<div class="br-inline br-gap">${button('Сохранить изменения',`data-do="save-report" ${busy||draft.conflict||s.uncertainReports.has(row.id)?'disabled':''}`,'primary')}${button('Удалить внутреннюю заметку',`data-do="clear-report-note" ${busy?'disabled':''}`)}</div><p class="br-note br-gap">Статус «Закрыто» отмечает решение владельца; он не доказывает исправление автоматически.</p></section>`+
    `<section class="br-box"><h3>Связанные технические события</h3>${incidents.length?incidents.map(item=>task(incidentPresentation(item).title,incidentPresentation(item).category,`data-event="${item.id}"`,'Подробности')).join(''):empty('В загруженной ленте связанных событий нет. Отсутствие ошибки не доказывает правильное произношение.')}${diagnosticSection(s,'report',row.id)}</section>`;
}
function costs(s) {
  const d=s.data.costs;
  return heading('Расходы','Учтённая стоимость отдельно от в резерве')+`<div class="br-stats">${stat('Учтено сегодня',money(d.daily.known_actual_micro),'По сохранённому учёту приложения')}${stat('Резервы сегодня',money(d.daily.reserved_micro),'Стоимость ещё не уточнена')}${stat('Доступно сегодня',money(d.daily.remaining_micro),`Из ${money(d.daily.limit_micro)} · рассчитано сервером`)}</div><section><h2>По ресурсам за текущий месяц</h2>${d.by_resource.length?`<table class="br-table"><thead><tr><th>Ресурс</th><th>Учтено</th><th>Резерв</th></tr></thead><tbody>${d.by_resource.map(row=>`<tr><td><b>${esc(row.resource)}</b></td><td data-label="Учтено">${money(row.known_actual_micro)}</td><td data-label="Резерв">${money(row.reserved_micro)}</td></tr>`).join('')}</tbody></table>`:empty('Записей расходов за текущий месяц нет.')}</section><section class="br-box"><h3>Бюджет месяца</h3><div class="br-facts">${fact('Учтено',money(d.monthly.known_actual_micro))}${fact('Неразрешённые резервы',money(d.monthly.reserved_micro))}${fact('Доступно',money(d.monthly.remaining_micro))}${fact('Общий лимит',money(d.monthly.limit_micro))}</div></section><p class="br-note br-gap">Это учёт приложения, не счёт провайдера. Неизвестная стоимость не становится нулём. Хостинг, база данных и другие независимые расходы сюда автоматически не входят.</p>`;
}
function system(s) {
  const events=s.data.incidents,selected=events.find(row=>row.id===s.event)||s.detail?.incidents.find(row=>row.id===s.event);
  const categories=[...new Set(events.map(row=>row.category))];
  const filtered=events.filter(row=>s.incidentFilter==='all'||row.category===s.incidentFilter);
  const presentation=selected?incidentPresentation(selected):null;
  return heading('Система','Что помешало принять сообщение, подготовить или доставить ответ. Здесь нет истории диалогов.')+choiceMarkup('br-incident-filter','Этап',[{value:'all',label:'Все этапы'},...categories.map(value=>({value,label:incidentCategoryLabel(value)}))],s.incidentFilter)+bounded(s.data,'incidents')+
    (selected?`<section class="br-box" id="br-selected-incident"><div class="br-section-head"><h3>${esc(presentation.title)}</h3>${pill(presentation.outcome,selected.outcome==='failed'?'red':'neutral')}</div><p class="br-note">Этап: ${esc(presentation.category)}. ${esc(presentation.severity)}.</p><div class="br-technical br-gap">${esc(date(selected.created_at))}\nТехнический код: ${esc(presentation.technicalCode)}\nУчастник: ${esc(selected.user_id??'не указан')}\nОтвет: ${esc(selected.reply_id??'не указан')}\nЗадание: ${esc(selected.job_id??'не указано')}\nСообщение Telegram: ${esc(selected.telegram_message_id??'не указано')}\nСостояние: ${esc(presentation.outcome)}</div>${selected.user_id?button('Карточка участника',`data-user="${selected.user_id}"`,'flat'):''}${diagnosticSection(s,'incident',selected.id)}</section>`:'')+
    `<section class="br-section"><h2>Последние события</h2>${filtered.length?filtered.map(row=>task(incidentPresentation(row).title,`${date(row.created_at)} · ${incidentPresentation(row).category} · ${row.user_id?`Участник ${row.user_id}`:'Без участника'} · ${incidentPresentation(row).outcome}`,`data-event="${row.id}"`,'Подробности',true)).join(''):empty('В этом периоде технических событий не зафиксировано.')}<p class="br-note br-gap">Журнал может быть неполным: часть событий могла не сохраниться. Проблема произношения может не сопровождаться техническим сбоем. Доставка API не доказывает прослушивание.</p></section>`;
}
export function renderAdminView(s) {
  if(s.fatal==='forbidden') return `<section class="br-state"><h1>Панель доступна только владельцу</h1><p>Этот Telegram-аккаунт не имеет доступа к данным закрытой беты.</p></section>`;
  if(s.fatal==='unauthorized') return `<section class="br-state"><h1>Откройте панель через Telegram</h1><p>Вернитесь в личный чат с ботом и откройте «Бета-панель» заново. Сессия могла истечь.</p></section>`;
  if(!s.data) return s.error?`<section class="br-state"><h1>Панель временно недоступна</h1><p>${s.error==='invalid-response'?'Получен неполный ответ. Данные не показаны.':'Не удалось получить данные. Попробуйте обновить панель.'}</p>${button('Попробовать ещё раз','data-do="retry"','primary')}</section>`:`<section class="br-state" role="status"><div class="br-loader" aria-hidden="true"></div><h1>Загружаем бета-панель</h1><p>Проверяем доступ и получаем текущее состояние.</p></section>`;
  if(s.page==='users') return s.user?userDetail(s):users(s);
  if(s.page==='issues') return s.issue?issueDetail(s):issues(s);
  if(s.page==='costs') return costs(s);
  if(s.page==='system') return system(s);
  return overview(s);
}

export function startAdmin({documentImpl=document,windowImpl=window,api={loadDashboard,loadParticipant,loadReportContext,saveNote,saveReport,changeAccess}}={}) {
  const root=documentImpl.querySelector('#beta-room'); if(!root) return;
  const view=root.querySelector('#br-view'),sync=root.querySelector('#br-sync'),notice=root.querySelector('#br-notice'),refresh=root.querySelector('#br-refresh');
  const telegram=windowImpl.Telegram?.WebApp;
  const auth=typeof telegram?.initData==='string'?telegram.initData:'';
  const s=createAdminState(windowImpl.location.search);
  let choices=[],detailEpoch=0,refreshEpoch=0,contextEpoch=0;
  try { telegram?.ready?.(); telegram?.expand?.(); } catch { /* Optional host integration. */ }
  function tell(message,error=false) {notice.textContent=message;notice.hidden=!message;notice.dataset.error=String(error);}
  function fatal(error) {
    if(!['unauthorized','forbidden'].includes(error?.code)) return false;
    resetContext();s.fatal=error.code;s.data=null;s.detail=null;s.confirm=null;s.accessPending=null;s.noteDrafts.clear();s.reportDrafts.clear();s.uncertainNotes.clear();s.uncertainReports.clear();detailEpoch++;refreshEpoch++;tell('');return true;
  }
  function render(focus=false) {
    const active=documentImpl.activeElement;const activeId=view.contains(active)?active?.id:null;
    const selection=activeId&&typeof active.selectionStart==='number'?[active.selectionStart,active.selectionEnd]:null;
    choices.forEach(choice=>choice.destroy());choices=[];
    view.innerHTML=renderAdminView(s);
    if(s.accessPending&&s.user!==s.accessPending.userId&&!s.fatal){view.insertAdjacentHTML('afterbegin',`<div class="br-warning">Операция доступа участника ${s.accessPending.userId} ещё не подтверждена. ${button('Проверить операцию',`data-user="${s.accessPending.userId}"`)}</div>`);}
    view.setAttribute('aria-busy',String(s.refreshing||s.detailLoading));
    for(const nav of root.querySelectorAll('[data-page]')) {if(nav.dataset.page===s.page) nav.setAttribute('aria-current','page');else nav.removeAttribute('aria-current');}
    root.querySelector('#br-pending-count').textContent=s.data?String(s.data.overview.pending):'—';
    root.querySelector('#br-report-count').textContent=s.data?String(s.data.overview.open_reports):'—';
    refresh.disabled=s.refreshing||s.writing||Boolean(s.fatal)||!auth;
    refresh.textContent=s.refreshing?'Обновляем…':'Обновить';
    sync.dataset.stale=String(s.stale);
    sync.textContent=s.fatal?'Данные закрыты':s.refreshing?'Обновляем данные…':!s.data?'Ожидаем данные':s.stale?'Показан предыдущий снимок. Обновите данные перед изменениями.':`Обновлено ${date(s.data.generated_at)} · время Праги · практика: ${s.days===1?'сегодня':`${s.days} дней`}`;
    const mount=(id,options,value,callback)=>{const node=view.querySelector(`#${id}`);if(node)choices.push(mountChoice(node,options,value,callback));};
    mount('br-range',rangeOptions,s.days,value=>{s.days=Number(value);s.stale=true;s.detail=null;refreshData();});
    mount('br-user-filter',filterOptions,s.filter,value=>{s.filter=value;render();view.querySelector('#br-user-filter [data-choice-trigger]')?.focus();});
    mount('br-report-filter',[{value:'all',label:'Все обращения'},...reviewOptions],s.issueFilter,value=>{s.issueFilter=value;render();view.querySelector('#br-report-filter [data-choice-trigger]')?.focus();});
    mount('br-incident-filter',[{value:'all',label:'Все этапы'},...new Set(s.data?.incidents.map(row=>row.category)||[])].map(value=>typeof value==='object'?value:{value,label:incidentCategoryLabel(value)}),s.incidentFilter,value=>{s.incidentFilter=value;render();view.querySelector('#br-incident-filter [data-choice-trigger]')?.focus();});
    const report=s.issue?reportById(s,s.issue):null;
    if(report)mount('br-review-status',reviewOptions,JSON.parse(reportDraft(s,report).text).status,value=>{const draft=reportDraft(s,report);draft.edit(JSON.stringify({...JSON.parse(draft.text),status:value}));});
    if(focus) view.focus({preventScroll:true});
    else if(activeId) {const replacement=documentImpl.getElementById(activeId);replacement?.focus({preventScroll:true});if(selection&&replacement?.setSelectionRange)replacement.setSelectionRange(...selection);}
  }
  function resetContext() {
    contextEpoch++;s.reportContext=null;s.contextLoading=false;s.contextError=null;
  }
  async function getReportContext() {
    const row=reportById(s,s.issue);if(!row||s.fatal||s.contextLoading)return;
    const epoch=++contextEpoch;s.contextLoading=true;s.contextError=null;render();
    try {
      const result=await api.loadReportContext(row.id,auth);
      if(epoch!==contextEpoch||s.fatal||s.issue!==row.id)return;
      if(result.user_id!==row.user_id||result.reply_id!==row.reply_id){s.contextError='invalid-response';return;}
      s.reportContext=result;
    } catch(error) {if(!fatal(error)&&epoch===contextEpoch)s.contextError=error.code||'unavailable';}
    finally {if(epoch===contextEpoch)s.contextLoading=false;render();}
  }
  function observe() {
    for(const p of s.data?.participants||[])s.noteDrafts.get(p.id)?.observe(p.note);
    for(const row of s.data?.reports||[])s.reportDrafts.get(row.id)?.observe({text:JSON.stringify({status:row.status,note:row.review_note}),version:row.version});
  }
  async function getDetail() {
    const user=s.user;if(!user||s.fatal||!s.data)return;
    const epoch=++detailEpoch;s.detailLoading=true;s.detailError=null;render();
    try {const result=await api.loadParticipant(user,s.days,auth);if(epoch!==detailEpoch||s.user!==user||s.fatal)return;s.detail=result;s.noteDrafts.get(user)?.observe(result.note);s.uncertainNotes.delete(user);for(const row of result.reports)s.reportDrafts.get(row.id)?.observe({text:JSON.stringify({status:row.status,note:row.review_note}),version:row.version});}
    catch(error) {if(!fatal(error)&&epoch===detailEpoch)s.detailError=error.code||'unavailable';}
    finally {if(epoch===detailEpoch)s.detailLoading=false;render();}
  }
  async function refreshData(offset=s.data?.participants_offset||0) {
    if(s.refreshing||s.writing||s.fatal)return;
    if(!auth){fatal({code:'unauthorized'});render();return;}
    resetContext();const epoch=++refreshEpoch;s.refreshing=true;s.error=null;render();
    try {const result=await api.loadDashboard(s.days,auth,{offset});if(epoch!==refreshEpoch||s.fatal)return;s.data=result;s.loadedAt=Date.now();s.stale=false;observe();for(const row of result.reports)s.uncertainReports.delete(row.id);}
    catch(error) {if(!fatal(error)&&epoch===refreshEpoch){s.error=error.code||'unavailable';s.stale=Boolean(s.data);tell('Не удалось обновить данные. Сохранён предыдущий снимок.',true);}}
    finally {if(epoch===refreshEpoch)s.refreshing=false;render();}
    if(s.user&&!s.fatal)await getDetail();
    else if(s.issue&&!s.fatal){
      const row=reportById(s,s.issue);
      if(row&&!s.data.reports.some(item=>item.id===row.id)){
        const selectedIssue=s.issue;
        try{const detail=await api.loadParticipant(row.user_id,s.days,auth);if(s.issue===selectedIssue&&!s.fatal){s.detail=detail;for(const report of detail.reports){s.reportDrafts.get(report.id)?.observe({text:JSON.stringify({status:report.status,note:report.review_note}),version:report.version});s.uncertainReports.delete(report.id);}render();}}
        catch(error){if(!fatal(error))tell('Не удалось сверить выбранное обращение. Черновик сохранён.',true);render();}
      }
    }
  }
  function navigate(page,{user=null,issue=null,event=null}={}) {
    resetContext();detailEpoch++;s.detailLoading=false;s.page=page;s.user=user;s.issue=issue;s.event=event;s.confirm=null;s.diagnosticComment=false;tell('');render(true);
    if(user)getDetail();
  }
  async function performAccess() {
    if(disabled(s)||!s.accessPending)return;
    const pending=s.accessPending;s.writing=true;render();
    try {
      const result=await api.changeAccess(pending.userId,pending.action,pending.requestId,auth);
      if(s.fatal)return;
      if(result.status==='pending'){tell('Операция ещё обрабатывается. Проверьте ту же операцию позже.',true);}
      else {s.accessPending=null;s.confirm=null;
        const labels={approved:'Доступ одобрен.',already_approved:'Доступ уже был одобрен.',revoked:'Доступ отозван. Место остаётся занятым.',trusted:'Действует доверенный доступ сервера.',not_found:'Участник не найден.',user_capacity:'Свободных мест нет.',trial_capacity:'Достигнут лимит триалов.'};
        tell(`${labels[result.status]} ${result.notification==='unknown'?'Результат отправки приветствия неизвестен. Автоматического повтора нет.':result.notification==='sent'?'Приветствие принято Telegram API.':'Новое уведомление не отправлялось.'}`,['not_found','user_capacity','trial_capacity'].includes(result.status));
      }
    } catch(error) {if(!fatal(error)) {if(!error.ambiguous&&error.code!=='conflict')s.accessPending=null;tell(error.code==='conflict'?'Конфликт операции. Обновите данные; результат не подтверждён.':'Не удалось подтвердить результат. Повторите проверку той же операции.',true);}}
    finally {s.writing=false;render();}
    if(!s.fatal&&!s.accessPending)await refreshData();
  }
  async function persistNote() {
    const user=s.user,p=s.detail;if(disabled(s)||!p||p.id!==user)return;
    const draft=noteDraft(s,p);if(draft.conflict||s.uncertainNotes.has(user))return;
    s.writing=true;render();
    try {const result=await api.saveNote(user,draft.text,draft.version,auth);if(s.fatal)return;draft.accept(result);p.note=result;const row=s.data.participants.find(row=>row.id===user);if(row)row.note=result;tell('Заметка сохранена.');}
    catch(error) {if(!fatal(error)){if(error.ambiguous)s.uncertainNotes.add(user);tell(error.code==='conflict'?'Запись изменена в другой вкладке. Обновите данные для сравнения; черновик сохранён.':'Сохранение не подтверждено. Черновик сохранён в этой вкладке.',true);if(error.code==='conflict')s.uncertainNotes.add(user);}}
    finally {s.writing=false;render();}
  }
  async function persistReport() {
    const row=reportById(s,s.issue);if(disabled(s)||!row)return;
    const draft=reportDraft(s,row);if(draft.conflict||s.uncertainReports.has(row.id))return;
    const value=JSON.parse(draft.text);let saved=false;s.writing=true;render();
    try {const result=await api.saveReport(row.id,value.status,value.note,draft.version,auth);if(s.fatal)return;draft.accept({text:JSON.stringify({status:result.status,note:result.review_note}),version:result.version});Object.assign(row,result);const other=s.detail?.reports.find(item=>item.id===row.id);if(other)Object.assign(other,result);tell('Статус и заметка сохранены.');saved=true;}
    catch(error) {if(!fatal(error)){if(error.ambiguous||error.code==='conflict')s.uncertainReports.add(row.id);tell(error.code==='conflict'?'Обращение изменено в другой вкладке. Обновите данные и сравните версии; черновик сохранён.':'Сохранение не подтверждено. Черновик сохранён в этой вкладке.',true);}}
    finally {s.writing=false;render();}
    if(saved&&!s.fatal)await refreshData();
  }
  function downloadJSON(data,filename) {
    const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});
    const url=windowImpl.URL.createObjectURL(blob),link=documentImpl.createElement('a');link.href=url;link.download=filename;link.hidden=true;documentImpl.body.append(link);link.click();link.remove();windowImpl.setTimeout(()=>windowImpl.URL.revokeObjectURL(url),1000);
  }
  function exportSummary() {
    if(!s.data||s.fatal)return;
    downloadJSON(createBetaSummary(s.data,s.summaryComments),'beta-summary.json');
    tell('Сводка сохранена на устройство. Ничего не отправлялось.');
  }
  function exportCase(kind,id) {
    if(!s.data||s.fatal)return;
    // Deduplicate selected detail rows without widening the export scope.
    const merge=key=>[...new Map([...s.data[key],...(s.detail?.[key]||[])].map(row=>[row.id,row])).values()];
    const data=createDiagnostic(kind,id,{reports:merge('reports'),incidents:merge('incidents')},s.diagnosticComment);
    downloadJSON(data,`beta-${kind}-${id}.json`);tell('Диагностика сохранена на устройство. Ничего не отправлялось.');
  }
  view.addEventListener('input',event=>{
    const target=event.target;
    if(target.id==='br-search'){s.search=target.value;view.querySelector('#br-user-rows').innerHTML=userRows(s);}
    if(target.id==='br-user-note'&&s.detail)noteDraft(s,s.detail).edit(target.value);
    if(target.id==='br-issue-note'){const row=reportById(s,s.issue);if(row){const draft=reportDraft(s,row);draft.edit(JSON.stringify({...JSON.parse(draft.text),note:target.value}));}}
  });
  view.addEventListener('change',event=>{if(event.target.id==='br-include-comment')s.diagnosticComment=event.target.checked;if(event.target.id==='br-summary-comments')s.summaryComments=event.target.checked;});
  root.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!event.defaultPrevented&&s.confirm) {
      event.preventDefault();
      view.querySelector('[data-do="cancel-access"]')?.click();
    }
  });
  root.addEventListener('click',event=>{
    const b=event.target.closest('button');if(!b||!root.contains(b)||b.disabled)return;
    if(b.id==='br-refresh'){refreshData();return;}
    if(b.dataset.page){navigate(b.dataset.page);return;}
    if(b.dataset.user){navigate('users',{user:Number(b.dataset.user)});return;}
    if(b.dataset.issue){navigate('issues',{issue:Number(b.dataset.issue)});return;}
    if(b.dataset.event){navigate('system',{event:Number(b.dataset.event)});view.querySelector('#br-selected-incident')?.scrollIntoView({block:'start'});return;}
    if(b.dataset.sub){resetContext();s.sub=b.dataset.sub;s.issue=null;render();view.querySelector(`[data-sub="${s.sub}"]`)?.focus();return;}
    if(b.dataset.usersSegment){s.filter=b.dataset.usersSegment;render();view.querySelector(`[data-users-segment="${s.filter}"]`)?.focus();return;}
    if(b.dataset.exportSummary){exportSummary();return;}
    if(b.dataset.export){exportCase(b.dataset.export,Number(b.dataset.id));return;}
    const action=b.dataset.do;
    if(['admit','revoke','confirm-access','retry-access','save-note','save-report'].includes(action)&&s.data&&Date.now()-s.loadedAt>60000){s.stale=true;render();tell('Снимок устарел. Обновите данные перед сохранением.',true);return;}
    if(action==='next-users'||action==='prev-users'){
      const offset=(s.data?.participants_offset||0)+(action==='next-users'?200:-200);
      if(offset>=0)refreshData(offset);
      return;
    }
    if(action==='load-report-context')getReportContext();
    if(action==='hide-report-context'){resetContext();render();}
    if(action==='retry')refreshData();
    if(action==='pending'){s.filter='pending';navigate('users');}
    if(action==='feedback'){s.sub='feedback';navigate('issues');}
    if(action==='back-users')navigate('users');
    if(action==='back-issues')navigate('issues');
    if(['admit','revoke'].includes(action)&&!disabled(s)&&!s.accessPending){s.confirm={userId:s.user,action};render();view.querySelector('.br-confirm')?.focus();}
    if(action==='cancel-access'){s.confirm=null;render();view.querySelector('[data-do="admit"],[data-do="revoke"]')?.focus();}
    if(action==='confirm-access'&&s.confirm&&!disabled(s)){
      if(!windowImpl.crypto?.randomUUID){tell('Не удалось создать безопасный номер операции. Откройте панель заново.',true);return;}
      s.accessPending={...s.confirm,requestId:windowImpl.crypto.randomUUID()};s.confirm=null;performAccess();
    }
    if(action==='retry-access')performAccess();
    if(action==='save-note')persistNote();
    if(action==='save-report')persistReport();
    if(action==='clear-note'&&s.detail){noteDraft(s,s.detail).edit('');render();view.querySelector('#br-user-note')?.focus();tell('Заметка очищена в черновике. Нажмите «Сохранить заметку».');}
    if(action==='clear-report-note'){const row=reportById(s,s.issue);if(row){const draft=reportDraft(s,row);draft.edit(JSON.stringify({...JSON.parse(draft.text),note:''}));render();view.querySelector('#br-issue-note')?.focus();tell('Внутренняя заметка очищена в черновике. Сохраните изменения.');}}
    if(action==='rebase-note'&&s.detail){noteDraft(s,s.detail).rebase();render();tell('Текущая версия принята как основа. Проверьте черновик и нажмите «Сохранить заметку».');}
    if(action==='rebase-report'){const row=reportById(s,s.issue);if(row){reportDraft(s,row).rebase();render();tell('Текущая версия принята как основа. Проверьте черновик и сохраните изменения.');}}
  });
  // Refresh only after a visible return to an old snapshot, never by polling.
  documentImpl.addEventListener('visibilitychange',()=>{if(documentImpl.visibilityState==='visible'&&s.data&&Date.now()-s.loadedAt>60000&&!s.writing){s.stale=true;refreshData();}});
  windowImpl.addEventListener('pageshow',event=>{if(event.persisted&&s.data&&!s.writing){s.stale=true;refreshData();}});
  render();refreshData();
  return {state:s,refresh:refreshData};
}
if(typeof document!=='undefined'){
  import('./theme.mjs').then(({readTheme})=>{
    const theme=readTheme();
    if(theme)document.documentElement.dataset.theme=theme;
  }).catch(()=>{});
  startAdmin();
}
