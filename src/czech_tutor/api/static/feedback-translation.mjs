import { getLanguage, t } from './localization.mjs';

const demoPhrases = [
  ['Jablečný koláč zní skvěle!', 'Яблочный пирог звучит отлично!', 'Яблучний пиріг звучить чудово!'],
  ['Pečeš často, nebo to bude tvůj první pokus?', 'Ты часто печёшь или это будет твоя первая попытка?', 'Ти часто печеш чи це буде твоя перша спроба?'],
];
const firstLength = [...demoPhrases[0][0]].length;
const demoReply = demoPhrases.map(row => row[0]).join(' ');
export const demoTranslation = {
  reply: demoReply,
  sentences: [{ start: 0, end: firstLength }, { start: firstLength + 1, end: [...demoReply].length }],
};

function translateDemo(source) {
  const language = getLanguage();
  const index = language === 'uk' ? 2 : 1;
  const samples = [...demoPhrases, ['Jablečný koláč', 'Яблочный пирог', 'Яблучний пиріг'], ['koláč', 'пирог', 'пиріг']];
  const translation = source === demoReply ? demoPhrases.map(row => row[index]).join(' ')
    : samples.find(row => row[0] === source)?.[index];
  if (!translation) throw new Error('demo-fragment');
  return { translation, language };
}

// DOM offsets count UTF-16 code units. The API indexes Unicode code points in the saved text.
export function selectedRange(text, start16, end16, sentences) {
  const selection = text.slice(start16, end16);
  if (!selection.trim()) return null;
  const leading = selection.length - selection.trimStart().length;
  const start = [...text.slice(0, start16 + leading)].length;
  const end = start + [...selection.trim()].length;
  return sentences.some(sentence => start >= sentence.start && end <= sentence.end)
    ? { start, end } : { invalid: true };
}

export async function requestTranslation(replyId, initData, range, fetchImpl = fetch) {
  if (!initData || !Number.isSafeInteger(replyId) || replyId < 1) throw new Error('401');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 25000);
  try {
    const response = await fetchImpl(`/api/feedback/${replyId}/translation`, {
      method: 'POST',
      headers: { 'X-Telegram-Init-Data': initData, 'Content-Type': 'application/json' },
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: controller.signal,
      body: JSON.stringify(range ? { start: range.start, end: range.end } : {}),
    });
    if (!response.ok) throw new Error(String(response.status));
    const data = await response.json();
    if (!['ru', 'uk'].includes(data?.language) || typeof data.translation !== 'string' || !data.translation.trim()) {
      throw new Error('invalid-response');
    }
    return data;
  } finally { clearTimeout(timer); }
}

export function initializeReplyTranslation({ feedback, initData, demo, doc = document }) {
  const byId = id => doc.getElementById(id);
  const scope = byId('translation-scope');
  const input = byId('translation-sentence');
  const original = byId('reply-text');
  const button = byId('translate-reply');
  const result = byId('translation-result');
  const status = byId('translation-status');
  const text = feedback.reply_cs;
  const chars = [...text];
  const sentences = Array.isArray(feedback.translation_sentences) ? feedback.translation_sentences.filter(
    range => Number.isSafeInteger(range?.start) && Number.isSafeInteger(range.end)
      && range.start >= 0 && range.end > range.start && range.end <= chars.length,
  ) : [];
  const extract = range => chars.slice(range.start, range.end).join('');
  let target = null;
  let inputRange = null;
  let busy = false;
  let revision = 0;
  const cache = new Map();

  function option(value, label) {
    const item = doc.createElement('option');
    item.value = value;
    item.textContent = label;
    scope.append(item);
    return item;
  }
  option('whole', t('Весь ответ'));
  for (const [index, sentence] of sentences.entries()) {
    const item = option(String(index), extract(sentence));
    item.lang = 'cs';
  }
  const fragment = option('selection', '');
  fragment.hidden = true;
  scope.value = 'whole';

  function selectTarget(next) {
    revision++;
    target = next;
    result.hidden = true;
    result.textContent = '';
    status.textContent = next?.invalid ? t('Выдели фразу в пределах одного предложения.') : '';
    button.disabled = busy || Boolean(next?.invalid);
  }
  function selectFragment(next) {
    if (!next) return;
    if (scope.value === 'selection' && next.start === target?.start && next.end === target?.end && next.invalid === target?.invalid) return;
    fragment.hidden = false;
    fragment.textContent = next.invalid ? t('Выдели фразу в пределах одного предложения.') : extract(next);
    fragment.lang = next.invalid ? getLanguage() : 'cs';
    scope.value = 'selection';
    selectTarget(next);
  }
  scope.addEventListener('change', () => {
    if (scope.value === 'selection') return;
    fragment.hidden = true;
    const sentence = scope.value === 'whole' ? null : sentences[Number(scope.value)];
    byId('translation-excerpt').hidden = !sentence;
    input.value = sentence ? extract(sentence) : '';
    inputRange = sentence;
    selectTarget(sentence);
  });
  input.addEventListener('select', () => {
    // A textarea normalizes CRLF to LF; map its offsets back to the original text.
    if (!inputRange || input.selectionStart === input.selectionEnd) return;
    const source = extract(inputRange);
    const prefix = source.match(/\r\n|[\s\S]/g) || [];
    const start = prefix.slice(0, input.selectionStart).join('').length;
    const end = prefix.slice(0, input.selectionEnd).join('').length;
    const start16 = chars.slice(0, inputRange.start).join('').length;
    selectFragment(selectedRange(text, start16 + start, start16 + end, sentences));
  });
  doc.addEventListener('selectionchange', () => {
    if (doc.activeElement === input) return;
    const selection = doc.getSelection();
    if (!selection?.rangeCount || selection.isCollapsed) return;
    const range = selection.getRangeAt(0);
    const startsInside = original.contains(range.startContainer);
    const endsInside = original.contains(range.endContainer);
    if (!startsInside && !endsInside) return;
    if (!startsInside || !endsInside) {
      selectFragment({ invalid: true });
      return;
    }
    // The reply paragraph contains one literal text node. Element boundaries are legal selection edges.
    const offset = (node, index) => node === original ? (index ? text.length : 0) : index;
    const next = selectedRange(text, offset(range.startContainer, range.startOffset), offset(range.endContainer, range.endOffset), sentences);
    if (next) byId('translation-excerpt').hidden = true;
    selectFragment(next);
  });

  button.addEventListener('click', async () => {
    if (busy || target?.invalid) return;
    const generation = revision;
    const key = target ? `${target.start}:${target.end}` : 'whole';
    try {
      busy = true;
      button.disabled = true;
      status.textContent = t('Переводим…');
      result.hidden = true;
      let translated = cache.get(key);
      if (!translated) {
        translated = demo ? translateDemo(target ? extract(target) : text)
          : await requestTranslation(feedback.reply_id, initData, target);
        cache.set(key, translated);
      }
      if (revision !== generation) return;
      result.lang = translated.language;
      result.textContent = translated.translation;
      result.hidden = false;
      status.textContent = '';
    } catch (error) {
      if (revision !== generation) return;
      const reasons = {
        '401': 'Открой текст ответа заново из чата.',
        '404': 'Открой текст ответа заново из чата.',
        '422': 'Выдели фразу в пределах одного предложения.',
        '429': 'Лимит переводов исчерпан. Попробуй позже.',
        'demo-fragment': 'Этот фрагмент недоступен в демо. Выбери целое предложение.',
      };
      status.textContent = t(reasons[error.message] || 'Перевод пока недоступен. Попробуй позже.');
    } finally {
      busy = false;
      button.disabled = Boolean(target?.invalid);
    }
  });
  byId('reply-translation').hidden = false;
}
