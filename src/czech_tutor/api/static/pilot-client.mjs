export class PilotError extends Error {
  constructor(code) { super(code); this.name = 'PilotError'; this.code = code; }
}

export async function pilotRequest(path, initData, {
  method = 'GET', body, fetchImpl = globalThis.fetch, timeout = path === '/finish' ? 30000 : 12000,
} = {}) {
  if (!initData) throw new PilotError('unauthorized');
  if (!/^\/(activity|goal|reminders(?:\/snooze)?|summary|finish|rating|resume)$/.test(path)
    && !/^\/api\/replies\/[1-9]\d*\/report$/.test(path)
    && !/^\/summary\?session_id=[1-9]\d*$/.test(path) && !['/api/events', '/api/feedback'].includes(path)) {
    throw new PilotError('invalid-request');
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetchImpl(path.startsWith('/api/') ? path : `/api/practice${path}`, {
      method, headers: { 'X-Telegram-Init-Data': initData, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}), signal: controller.signal,
      cache: 'no-store', credentials: 'omit', redirect: 'error',
    });
    if (!response.ok) {
      let code;
      try { code = (await response.json())?.detail?.code; } catch { /* Status remains usable. */ }
      if (response.status === 429 && code === 'trial_limit') throw new PilotError('trial_limit');
      throw new PilotError({ 401: 'unauthorized', 403: 'unauthorized', 404: 'not-found', 409: 'conflict', 422: 'invalid-request', 429: 'limit' }[response.status] || 'unavailable');
    }
    try { return await response.json(); }
    catch { throw new PilotError('invalid-response'); }
  } catch (error) {
    if (error instanceof PilotError) throw error;
    throw new PilotError(controller.signal.aborted ? 'timeout' : 'network');
  } finally { clearTimeout(timer); }
}

// Never forward a caller's entire object, URL or Telegram profile as event data.
function visibleEvent(name, context) {
  const summary = name === 'summary_opened' || name === 'summary_details_opened';
  const id = summary ? context?.session_id : context?.reply_id;
  if (!Number.isSafeInteger(id) || id <= 0) return null;
  if (summary) return { name, session_id: id };
  if (name === 'answer_tab_opened' || name === 'feedback_tab_opened') return { name, reply_id: id };
  if (name === 'hint_opened' && typeof context.source === 'string'
      && /^(note|correction\.\d+\.explanation)$/.test(context.source)) {
    return { name, reply_id: id, source: context.source };
  }
  return null;
}

// A successful download is not an opening. Call only after visible render/disclosure.
export function createVisibleEventTracker({ initData, demo = false,
  isVisible = () => !globalThis.document?.hidden
    && !Object.hasOwn(globalThis.document?.documentElement?.dataset || {}, 'uiPending'),
  day = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Prague',
    year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date()), request = pilotRequest,
} = {}) {
  const recorded = new Set();
  return async (name, context) => {
    if (demo || !initData || !isVisible()) return false;
    const body = visibleEvent(name, context);
    if (!body) return false;
    const key = JSON.stringify([day(), body]);
    if (recorded.has(key)) return false;
    recorded.add(key);
    try {
      await request('/api/events', initData, { method: 'POST', body });
      return true;
    } catch {
      recorded.delete(key);
      return false;
    }
  };
}

export function bindExplicitDisclosure(details, onOpen) {
  let requested = false;
  details.querySelector('summary').addEventListener('click', () => {
    requested = !details.open;
  });
  details.addEventListener('toggle', () => {
    if (details.open && requested) onOpen();
    requested = false;
  });
}
