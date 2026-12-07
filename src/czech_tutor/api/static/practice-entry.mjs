// URL fields select an action or a saved recap; identity always comes from initData.
export function practiceEntry(search) {
  const params = new URLSearchParams(search);
  const one = key => params.getAll(key).length === 1 ? params.get(key) : null;
  const positiveId = value => /^[1-9]\d{0,18}$/.test(value || '') && BigInt(value) <= 9223372036854775807n;
  const entry = { summaryPath: '/summary', finishBody: null };
  if (one('view') !== 'practice') return entry;
  const sessionId = one('session_id');
  if (positiveId(sessionId)) return { ...entry, summaryPath: `/summary?session_id=${sessionId}` };
  if (params.has('session_id')) return entry;
  const replyId = one('finish_reply_id');
  const requestId = one('finish_request_id');
  if (positiveId(replyId) && Number.isSafeInteger(Number(replyId))
    && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(requestId || '')) {
    entry.finishBody = { request_id: requestId, offer_reply_id: Number(replyId) };
  }
  return entry;
}
