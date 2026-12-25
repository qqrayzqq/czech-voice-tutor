// The server is the sole authority for identity, counters, budgets and writes.
export class AdminError extends Error {
  constructor(code, ambiguous = false) { super(`Admin request: ${code}`); this.name = 'AdminError'; this.code = code; this.ambiguous = ambiguous; }
}
export const STAT_LABELS = Object.freeze({ incoming_text:'Входящие текстовые', incoming_voice:'Входящие голосовые', incoming_messages:'Всего входящих', assistant_replies:'Доставлено ответов', speech_generated:'Озвучек создано', speech_delivered:'Озвучек доставлено', feedback_opened:'Открыт разбор с ошибками', answer_tab_opened:'Открыта вкладка ответа', feedback_tab_opened:'Открыта вкладка разбора', hint_opened:'Прежние раскрытия пояснений', practice_finished:'Завершено практик', summary_opened:'Открыты итоги', summary_details_opened:'Открыты подробности итогов', translation_requested:'Запрошено переводов', reminder_opened:'Открыто напоминаний' });
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const count = value => Number.isSafeInteger(value) && value >= 0;
const id = value => Number.isSafeInteger(value) && value > 0;
const text = value => typeof value === 'string';
const date = value => text(value) && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
const nullableDate = value => value === null || date(value);
const stats = value => object(value) && Object.keys(STAT_LABELS).every(key => count(value[key]));
const note = value => object(value) && text(value.text) && value.text.length <= 2000 && count(value.version) && nullableDate(value.updated_at);
const participant = value => object(value) && id(value.id) && (value.is_admin===undefined||typeof value.is_admin==='boolean') && (!value.is_admin||value.access_status==='trusted') && (value.username === null || text(value.username)) && (value.language_level === null || text(value.language_level)) && ['ru','uk','en'].includes(value.interface_language) && text(value.response_mode) && ['pending','approved','revoked','trusted'].includes(value.access_status) && ['requested_at','admitted_at','trial_started_at','last_activity_at'].every(key => nullableDate(value[key])) && stats(value.stats) && note(value.note);
const report = value => object(value) && id(value.id) && id(value.user_id) && (value.reply_id === null || id(value.reply_id)) && (value.origin_view == null || ['corrections','reply'].includes(value.origin_view)) && text(value.kind) && text(value.comment) && date(value.created_at) && ['new','work','check','done'].includes(value.status) && text(value.review_note) && count(value.version) && nullableDate(value.updated_at);
const feedback = value => object(value) && id(value.id) && id(value.user_id) && text(value.value) && text(value.comment) && date(value.created_at);
const incident = value => object(value) && id(value.id) && (value.user_id === null || id(value.user_id)) && ['category','code','severity','outcome'].every(key => text(value[key])) && ['reply_id','job_id','telegram_message_id'].every(key => value[key] === null || id(value[key])) && date(value.created_at);
const budget = value => object(value) && ['limit_micro','remaining_micro','known_actual_micro','reserved_micro'].every(key => count(value[key]));
const rows = (value, check) => Array.isArray(value) && value.every(check);
const usage = value => object(value) && text(value.period) && nullableDate(value.reset_at) && ['asr','asr_seconds','llm','tts'].every(key => (value[`${key}_remaining`] === null || count(value[`${key}_remaining`])) && (value[`${key}_limit`] === null || count(value[`${key}_limit`])));
export function isDashboard(value) {
  return object(value) && value.owner_id === 685080601 && date(value.generated_at) && value.timezone === 'Europe/Prague' && [1,7,30].includes(value.days) && date(value.tracking_since) && object(value.overview) && ['capacity','occupied','approved','pending','active_users','open_reports'].every(key => count(value.overview[key])) && rows(value.participants,participant) && typeof value.participants_truncated === 'boolean' && rows(value.reports,report) && rows(value.feedback,feedback) && rows(value.incidents,incident) && object(value.costs) && budget(value.costs.daily) && budget(value.costs.monthly) && rows(value.costs.by_resource,row => object(row) && text(row.resource) && count(row.known_actual_micro) && count(row.reserved_micro)) && object(value.definitions) && ['incoming','opens','delivery','history'].every(key => text(value.definitions[key]));
}
const detail = value => participant(value) && stats(value.lifetime_stats) && usage(value.usage) && rows(value.timeline,row => object(row) && text(row.name) && date(row.created_at)) && rows(value.reports,report) && rows(value.feedback,feedback) && rows(value.incidents,incident);
const actionResult = value => object(value) && ['approved','already_approved','revoked','trusted','not_found','user_capacity','trial_capacity','pending'].includes(value.status) && ['sent','not_attempted','unknown'].includes(value.notification) && typeof value.replayed === 'boolean';
const validate = condition => { if (!condition) throw new AdminError('invalid-value'); };
async function request(path, auth, { method = 'GET', body, check, fetchImpl = globalThis.fetch, timeoutMs = 15000 } = {}) {
  if (!text(auth) || !auth.trim()) throw new AdminError('unauthorized');
  const write = method !== 'GET';
  const controller = new AbortController();
  let timer;
  const timeout = new Promise((_resolve,reject) => { timer = setTimeout(() => { controller.abort(); reject(new AdminError('timeout',write)); },timeoutMs); });
  try {
    const operation = async () => {
      let response;
      try { response = await fetchImpl(`/api/admin/beta/${path}`, { method, headers:{'X-Telegram-Init-Data':auth,...(write?{'Content-Type':'application/json'}:{})}, ...(write?{body:JSON.stringify(body)}:{}), cache:'no-store', credentials:'omit', redirect:'error', signal:controller.signal }); }
      catch { throw new AdminError(controller.signal.aborted?'timeout':'network',write); }
      if (!response.ok) {
        const code = ({401:'unauthorized',403:'forbidden',404:'not-found',409:'conflict',422:'invalid-value',429:'unavailable',503:'unavailable'})[response.status] || 'unavailable';
        throw new AdminError(code,write && response.status >= 500);
      }
      let data;
      try { data = await response.json(); } catch { throw new AdminError('invalid-response',write); }
      if (!check(data)) throw new AdminError('invalid-response',write);
      return data;
    };
    return await Promise.race([operation(),timeout]);
  } finally { clearTimeout(timer); }
}
export async function loadDashboard(days, auth, options = {}) {
  const {offset=0,...rest}=options;
  validate([1,7,30].includes(days)&&count(offset)&&offset%200===0);
  return request(`dashboard?days=${days}`+(offset?'&offset='+offset:''),auth,{...rest,check:value=>isDashboard(value)&&value.days===days&&(value.participants_offset??0)===offset});
}
export async function loadParticipant(userId, days, auth, options = {}) {
  validate(id(userId)&&[1,7,30].includes(days)); return request(`participants/${userId}?days=${days}`,auth,{...options,check:value=>detail(value)&&value.id===userId});
}
export async function saveNote(userId, value, version, auth, options = {}) {
  validate(id(userId)&&text(value)&&value.length<=2000&&count(version));
  return request(`participants/${userId}/note`,auth,{...options,method:'PATCH',body:{text:value,version},check:result=>note(result)&&result.text===value&&result.version>version});
}
export async function saveReport(reportId, status, value, version, auth, options = {}) {
  validate(id(reportId)&&['new','work','check','done'].includes(status)&&text(value)&&value.length<=2000&&count(version));
  return request(`reports/${reportId}`,auth,{...options,method:'PATCH',body:{status,note:value,version},check:result=>report(result)&&result.id===reportId&&result.status===status&&result.review_note===value&&result.version>version});
}
export async function changeAccess(userId, action, requestId, auth, options = {}) {
  validate(id(userId)&&['admit','revoke'].includes(action)&&/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(requestId));
  return request(`participants/${userId}/access`,auth,{...options,method:'POST',body:{action,request_id:requestId},check:actionResult});
}

const boundedText = (value, limit) => text(value) && Array.from(value).length <= limit;
const reportContext = value => object(value) && id(value.report_id) && id(value.user_id) && id(value.reply_id)
  && value.available === true && (value.origin_view == null || ['corrections','reply'].includes(value.origin_view))
  && text(value.kind) && ['evaluated','not_evaluated','clarification','superseded'].includes(value.feedback_status)
  && (value.source_type === null || ['text','voice'].includes(value.source_type)) && ['ru','uk','en'].includes(value.feedback_language)
  && boundedText(value.source_text,4000) && boundedText(value.reply_cs,8000) && boundedText(value.note_ru,4000)
  && typeof value.truncated === 'boolean' && Array.isArray(value.corrections) && value.corrections.length <= 20
  && value.corrections.every(row => object(row) && ['error','advice'].includes(row.kind)
    && ['original','corrected','explanation_ru'].every(key => boundedText(row[key],2000)));
export async function loadReportContext(reportId, auth, options = {}) {
  validate(id(reportId));
  return request(`reports/${reportId}/context`,auth,{...options,check:value=>reportContext(value)&&value.report_id===reportId});
}
