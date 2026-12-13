const purposes = ['text_practice', 'voice_processing'];

export function permissionCommand(state, purpose, action) {
  if (!purposes.includes(purpose) || !['grant', 'withdraw', 'refuse'].includes(action)) {
    throw new Error('invalid-request');
  }
  return { purpose, action, version: state.version, revision: state[purpose].revision,
    language: state.language };
}

export function practiceCommand(state, allowVoice) {
  if (typeof allowVoice !== 'boolean') throw new Error('invalid-request');
  return {purpose:'practice', action:'grant', version:state.version,
    revision:state.text_practice.revision, voice_revision:state.voice_processing.revision,
    allow_voice:allowVoice, language:state.language};
}

export async function requestPermissions(initData, {
  command, language, fetchImpl = globalThis.fetch, timeout = 12000,
} = {}) {
  if (!initData) throw new Error('unauthorized');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const locale = ['ru', 'uk', 'en'].includes(language) ? `?language=${language}` : '';
    const response = await fetchImpl('/api/privacy/permissions' + (command ? '' : locale), {
      method: command ? 'POST' : 'GET', cache: 'no-store', credentials: 'omit', redirect: 'error',
      headers: { 'X-Telegram-Init-Data': initData, ...(command ? { 'Content-Type': 'application/json' } : {}) },
      ...(command ? { body: JSON.stringify(command) } : {}), signal: controller.signal,
    });
    if (!response.ok) throw new Error(({401:'unauthorized',403:'unauthorized',409:'conflict'})[response.status] || 'unavailable');
    let data;
    try { data = await response.json(); } catch { throw new Error('invalid-response'); }
    const notice = data?.mini_app_notice ?? data?.notice;
    if (typeof data?.enforced !== 'boolean'
      || (data.enforced && (typeof notice !== 'string' || !notice.trim())) || typeof data?.version !== 'string'
      || typeof data?.notice_hash !== 'string' || typeof data?.notice !== 'string'
      || !['ru', 'uk', 'en'].includes(data?.language)
      || purposes.some(p => typeof data[p]?.granted !== 'boolean'
        || !Number.isSafeInteger(data[p]?.revision) || data[p].revision < 0)) {
      throw new Error('invalid-response');
    }
    return data;
  } finally { clearTimeout(timer); }
}
