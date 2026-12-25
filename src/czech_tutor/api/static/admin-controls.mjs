import { initializeChoice } from './custom-choice.mjs';
export const ACCESS_LABELS = Object.freeze({pending:'Заявка',approved:'Допущен',revoked:'Доступ отозван',trusted:'Доверенный доступ'});
export const REVIEW_LABELS = Object.freeze({new:'Новое',work:'В работе',check:'На проверке',done:'Закрыто'});
export function escapeHTML(value) { return String(value ?? '').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char])); }
export function createDraft(snapshot) {
  let server = {...snapshot}; let base = {...snapshot}; let value = snapshot.text;
  return {
    get text() { return value; }, get version() { return base.version; }, get dirty() { return value !== base.text; },
    get conflict() { return server.version !== base.version && value !== server.text; }, get serverText() { return server.text; },
    edit(text) { value=text; },
    observe(next) { const clean = value === base.text || value === next.text; server={...next}; if(clean) { base={...next};value=next.text; } },
    rebase() { base={...server}; },
    accept(next) { server={...next};base={...next};value=next.text; },
  };
}
export function filterParticipants(rows, filter, search, generatedAt) {
  const needle=search.trim().toLocaleLowerCase(); const now=Date.parse(generatedAt);
  return rows.filter(row => (filter==='all'||(filter==='admin'&&row.is_admin)||(!row.is_admin&&(row.access_status===filter||(filter==='idle'&&['approved','trusted'].includes(row.access_status)&&(!row.last_activity_at||now-Date.parse(row.last_activity_at)>=3*86400000))))) && `${row.id} ${row.username||''} ${row.language_level||''}`.toLocaleLowerCase().includes(needle));
}
const pick = (source, fields) => Object.fromEntries(fields.filter(key=>Object.hasOwn(source,key)).map(key=>[key,source[key]]));
const incidentFields=['id','user_id','category','code','severity','outcome','reply_id','job_id','telegram_message_id','created_at'];
const reportFields=['id','user_id','reply_id','kind','origin_view','created_at','status'];
export function createDiagnostic(kind, selectedId, data, includeComment=false) {
  if(!['incident','report'].includes(kind)) throw new Error('Invalid diagnostic selection');
  const selected=(kind==='incident'?data.incidents:data.reports).find(row=>row.id===selectedId);
  if(!selected) throw new Error('Missing diagnostic case');
  const related = row => row.user_id===selected.user_id && selected.reply_id!==null && row.reply_id===selected.reply_id;
  const reports=(kind==='report'?[selected]:data.reports.filter(related)).map(row=>pick(row,includeComment?[...reportFields,'comment']:reportFields));
  const incidents=(kind==='incident'?[selected]:data.incidents.filter(related)).map(row=>pick(row,incidentFields));
  return {format:'czech-tutor-beta-case-v1',exported_at:new Date().toISOString(),purpose:'Локальный файл для расследования выбранного технического случая владельцем',selection:{kind,id:selectedId},...(kind==='incident'?{incident:incidents[0]}:{}),reports,incidents,comment_included:includeComment,notice:'Доставлено означает принятие Telegram API. Диалоги, аудио и данные авторизации не включены.'};
}
export function choiceMarkup(id,label,options,value,disabled=false) {
  const selected=options.find(option=>option.value===String(value));
  return `<div class="br-choice custom-choice" id="${escapeHTML(id)}"><span id="${escapeHTML(id)}-label" class="br-field-label">${escapeHTML(label)}</span><button type="button" class="br-choice-trigger" id="${escapeHTML(id)}-trigger" data-choice-trigger role="combobox" aria-labelledby="${escapeHTML(id)}-label" aria-controls="${escapeHTML(id)}-list" aria-expanded="false" aria-haspopup="listbox" ${disabled?'disabled':''}><span id="${escapeHTML(id)}-value" data-choice-value>${escapeHTML(selected?.label||'Выберите')}</span><span class="choice-chevron" aria-hidden="true"></span></button><div class="br-choice-list choice-options" role="listbox" id="${escapeHTML(id)}-list" aria-labelledby="${escapeHTML(id)}-label" hidden></div></div>`;
}
export function mountChoice(root, options, value, onChange) { return initializeChoice(root,{options,value:String(value),onChange}); }

const REPORT_KIND_LABELS = Object.freeze({answer:'Ответ бота',correction:'Исправления',hint:'Подсказки',translation:'Перевод',voice:'Голос',interface:'Интерфейс'});
const INCIDENT_CATEGORY_LABELS = Object.freeze({request:'Обработка запроса',voice:'Входящие голосовые',text:'Текстовые сообщения',speech:'Озвучка ответа',delivery:'Доставка в Telegram',asr:'Распознавание голоса',tts:'Озвучка ответа',llm:'Подготовка ответа',storage:'Сохранение данных'});
const INCIDENT_CODE_LABELS = Object.freeze({
  'request.busy':'Предыдущий запрос ещё обрабатывается',
  'request.storage_failed':'Не удалось сохранить состояние запроса',
  'request.timed_out':'Время обработки запроса истекло',
  'voice.duration_limit':'Голосовое длиннее 90 секунд',
  'voice.voice_too_long':'Голосовое длиннее 90 секунд',
  'voice.size_limit':'Голосовое превышает допустимый размер',
  'voice.download_failed':'Не удалось загрузить голосовое',
  'voice.empty_audio':'В голосовом нет аудиоданных',
  'voice.no_speech':'В голосовом не удалось распознать речь',
  'voice.asr_rejected':'Сервис не принял запись на распознавание',
  'voice.context_limit':'История и голосовое не поместились в запрос',
  'voice.asr_failed':'Не удалось распознать голосовое',
  'voice.active_job':'Предыдущее голосовое ещё обрабатывается',
  'voice.processing_failed':'Не удалось завершить обработку голосового',
  'voice.input_limit':'Распознанный текст превышает допустимую длину',
  'voice.storage_failed':'Не удалось сохранить обработку голосового',
  'voice.llm_failed':'Не удалось подготовить ответ на голосовое',
  'voice.not_connected':'Обработка голосовых не подключена',
  'text.input_limit':'Текст превышает допустимую длину',
  'text.empty_input':'В сообщении нет текста для практики',
  'text.llm_failed':'Не удалось подготовить ответ на сообщение',
  'text.storage_failed':'Не удалось сохранить обработку сообщения',
  'speech.synthesis_failed':'Не удалось создать озвучку',
  'speech.tts_failed':'Не удалось создать озвучку',
  'tts.tts_failed':'Не удалось создать озвучку',
  'speech.quota_fallback':'Озвучка ограничена квотой',
  'speech.storage_failed':'Не удалось сохранить состояние озвучки',
  'delivery.send_unknown':'Отправка ответа не подтверждена',
  'delivery.receipt_unknown':'Не удалось сохранить подтверждение доставки ответа',
  'delivery.notice_unknown':'Отправка служебного уведомления не подтверждена',
  'delivery.speech_receipt_unknown':'Не удалось сохранить подтверждение доставки озвучки',
});
const INCIDENT_OUTCOME_LABELS=Object.freeze({rejected:'Сообщение отклонено',fallback_text:'Переход к тексту',failed:'Обработка не завершена',unknown:'Результат не подтверждён',accepted:'Принято API'});
export function reportOriginLabel(view) { return ({corrections:'Разбор',reply:'Текст ответа'})[view] || 'Не указана (старое обращение)'; }
export function reportKindLabel(kind) { return REPORT_KIND_LABELS[kind] || 'Другое обращение'; }
export function incidentCategoryLabel(category) { return INCIDENT_CATEGORY_LABELS[category] || 'Другой этап'; }
export function incidentPresentation(incident) {
  const technicalCode=`${incident.category}.${incident.code}`;
  return {category:incidentCategoryLabel(incident.category),title:INCIDENT_CODE_LABELS[technicalCode]||'Неуточнённая ошибка',technicalCode,outcome:INCIDENT_OUTCOME_LABELS[incident.outcome]||'Результат не подтверждён',severity:({warning:'Предупреждение',error:'Ошибка'})[incident.severity]||'Не указана'};
}

export function participantName(user) {
  const username=typeof user?.username==='string'?user.username:'';
  if(username) return /^[A-Za-z0-9_]+$/.test(username)?`@${username}`:username;
  return `Участник ${user?.id ?? '—'}`;
}

// A snapshot for owner-requested analysis, never an unrestricted data dump.
export function createBetaSummary(data, includeComments=false) {
  const comments=includeComments===true;
  const budgetFields=['limit_micro','remaining_micro','known_actual_micro','reserved_micro'];
  const statFields=['incoming_text','incoming_voice','incoming_messages','assistant_replies','speech_generated','speech_delivered','feedback_opened','answer_tab_opened','feedback_tab_opened','hint_opened','practice_finished','summary_opened','summary_details_opened','translation_requested','reminder_opened'];
  const participantFields=['id','access_status','language_level','requested_at','admitted_at','trial_started_at','last_activity_at'];
  const feedbackFields=['id','user_id','value','created_at'];
  return {
    format:'czech-tutor-beta-summary-v1',
    exported_at:new Date().toISOString(),
    purpose:'Локальная сводка для анализа проблем, обратной связи и использования закрытой беты владельцем',
    ...pick(data,['generated_at','timezone','days','tracking_since','participants_truncated','reports_truncated','feedback_truncated','incidents_truncated']),
    definitions:pick(data.definitions,['incoming','opens','delivery','history']),
    overview:pick(data.overview,['capacity','occupied','approved','pending','active_users','open_reports']),
    costs:{daily:pick(data.costs.daily,budgetFields),monthly:pick(data.costs.monthly,budgetFields),by_resource:data.costs.by_resource.map(row=>pick(row,['resource','known_actual_micro','reserved_micro']))},
    participants:data.participants.map(row=>({...pick(row,participantFields),stats:pick(row.stats,statFields)})),
    reports:data.reports.map(row=>pick(row,comments?[...reportFields,'comment']:reportFields)),
    feedback:data.feedback.map(row=>pick(row,comments?[...feedbackFields,'comment']:feedbackFields)),
    incidents:data.incidents.map(row=>pick(row,incidentFields)),
    comments_included:comments,
    notice:'Сводка ограничена текущим снимком панели и отмеченными пределами списков. События не доказывают прочтение, прослушивание или пользу обучения. Имена, заметки владельца, диалоги, аудио и данные авторизации не включены.',
  };
}
