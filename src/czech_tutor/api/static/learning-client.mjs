export async function failureCode(response) {
  let code;
  try {
    code = (await response.json())?.detail?.code;
  } catch {
    /* Non-JSON error. */
  }
  if (response.status === 429 && ['translation_daily_limit', 'translation_budget', 'example_daily_limit', 'trial_limit'].includes(code)) return code;
  if (response.status === 403 && code === 'privacy_permission_required') return code;
  if (response.status === 503 && ['audio_unavailable', 'translation_unavailable', 'example_unavailable'].includes(code)) return code;
  if (response.status === 409 && ['duplicate_folder', 'audio_pending'].includes(code)) return code;
  if (response.status === 404 && code === 'no_cards') return code;
  return String(response.status);
}

// Retain a command id only while its outcome is ambiguous. Never store personal data on disk.
export function learningClient(initData, fetchImpl = globalThis.fetch) {
  const unknown = new Map();
  return async function request(path, body, method = body ? 'POST' : 'GET') {
    if (!initData) throw new Error('401');
    const key = JSON.stringify([method, path, body]);
    const headers = { 'X-Telegram-Init-Data': initData };
    const controller = new AbortController();
    const screenRead = method === 'GET' && ['state', 'catalog', 'dialogue'].includes(path);
    const timeout = ['pronunciation', 'examples', 'dialogue'].includes(path) ? 50000 : 20000;
    const timer = setTimeout(() => controller.abort(), screenRead ? 12000 : timeout);
    try {
      const options = {
        method,
        headers,
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        signal: controller.signal,
      };
      if (body) {
        headers['Content-Type'] = 'application/json';
        const id = unknown.get(key) || crypto.randomUUID();
        unknown.set(key, id);
        options.body = JSON.stringify({ ...body, request_id: id });
      }
      const response = await fetchImpl('/api/learning/' + path, options);
      if (!response.ok) {
        if (response.status < 500 || ['pronunciation', 'translate', 'examples', 'dialogue'].includes(path)) unknown.delete(key);
        throw new Error(await failureCode(response));
      }
      const result =
        path === 'audio' || path === 'pronunciation' ? await response.blob() : await response.json();
      unknown.delete(key);
      return result;
    } finally {
      clearTimeout(timer);
    }
  };
}
