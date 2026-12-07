export class PracticeError extends Error {
  constructor(code, retryAvailable = true) {
    super(code);
    this.code = code;
    this.retryAvailable = retryAvailable;
  }
}

export function practiceErrorMessage(error) {
  return {
    unauthorized: 'Открой профиль заново из чата с ботом.',
    busy: 'Бот ещё отвечает на предыдущий запрос. Дождись ответа и попробуй снова.',
    limit: 'Достигнут лимит практики. Подробности — в чате с ботом.',
    unavailable: 'Не удалось начать разговор. Проверь чат с ботом и попробуй позже.',
    stale: 'Практика изменилась. Открой её заново.',
    duplicate: 'Этот запрос уже принят, но доставка ответа не подтверждена. Проверь чат с ботом.',
  }[error?.code] || 'Проверь чат с ботом. Если ответа нет, попробуй ещё раз.';
}

export function newPracticeRequestId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export async function startPractice(topic, requestId, initData, {
  fetchImpl = globalThis.fetch, timeoutMs = 200000, sessionId = null,
} = {}) {
  if (!initData?.trim()) throw new PracticeError('unauthorized');
  if (!['intro', 'work', 'everyday', 'shopping', 'housing', 'health', 'transport', 'documents', 'post', 'daily', 'confidence', 'next_step'].includes(topic)) throw new PracticeError('invalid-topic');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl('/api/practice/start', {
      method: 'POST', headers: { 'X-Telegram-Init-Data': initData, 'Content-Type': 'application/json' },
      body: JSON.stringify({ topic, request_id: requestId, ...(sessionId !== null ? { session_id: sessionId } : {}) }),
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: controller.signal,
    });
    if (response.status === 401 || response.status === 403) throw new PracticeError('unauthorized');
    let data;
    try { data = await response.json(); } catch {
      throw new PracticeError(response.ok ? 'invalid-response' : 'unavailable');
    }
    if (controller.signal.aborted) throw new PracticeError('timeout');
    if (!response.ok) {
      const statuses = { busy: 409, duplicate: 409, limit: 429, unavailable: 503, stale: 409 };
      if (data?.ok === false && statuses[data.status] === response.status && typeof data.retry_available === 'boolean') {
        throw new PracticeError(data.status, data.retry_available);
      }
      if (response.status === 409) throw new PracticeError('stale', false);
      throw new PracticeError(response.status === 429 ? 'limit' : 'unavailable');
    }
    if (!data || data.ok !== true || !['started', 'already_started'].includes(data.status)
      || data.retry_available !== false || Object.keys(data).length !== 3) throw new PracticeError('invalid-response');
    return data;
  } catch (error) {
    if (error instanceof PracticeError) throw error;
    throw new PracticeError(controller.signal.aborted ? 'timeout' : 'network');
  } finally {
    clearTimeout(timeout);
  }
}
