export class PracticeError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

export function practiceTopicForGoal(goal) {
  const topics = { general: 'intro', work: 'work', daily: 'daily', health: 'health', confidence: 'confidence' };
  if (!Object.hasOwn(topics, goal)) throw new PracticeError('invalid-topic');
  return topics[goal];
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
  fetchImpl = globalThis.fetch, timeoutMs = 200000,
} = {}) {
  if (!initData?.trim()) throw new PracticeError('unauthorized');
  if (!['intro', 'work', 'everyday', 'daily', 'health', 'confidence', 'next_step'].includes(topic)) throw new PracticeError('invalid-topic');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl('/api/practice/start', {
      method: 'POST', headers: { 'X-Telegram-Init-Data': initData, 'Content-Type': 'application/json' },
      body: JSON.stringify({ topic, request_id: requestId }),
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: controller.signal,
    });
    if (!response.ok) throw new PracticeError(response.status === 401 ? 'unauthorized' : 'unavailable');
    let data;
    try { data = await response.json(); } catch { throw new PracticeError('invalid-response'); }
    if (controller.signal.aborted) throw new PracticeError('timeout');
    if (!data || data.ok !== true || Object.keys(data).length !== 1) throw new PracticeError('invalid-response');
    return data;
  } catch (error) {
    if (error instanceof PracticeError) throw error;
    throw new PracticeError(controller.signal.aborted ? 'timeout' : 'network');
  } finally {
    clearTimeout(timeout);
  }
}
