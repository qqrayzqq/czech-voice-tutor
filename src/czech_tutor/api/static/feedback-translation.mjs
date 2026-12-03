import { getLanguage, t } from './localization.mjs';
import { bindTranslationSelection } from './translation-selection.mjs';
import { bindSheetPosition } from './translation-sheet.mjs';

const demoSentences = [
  ['Myslíš hlavní nádraží?', 'Ты имеешь в виду главный вокзал?', 'Ти маєш на увазі головний вокзал?'],
  ['Půjdeme pěšky.', 'Пойдём пешком.', 'Підемо пішки.'],
];
const firstLength = [...demoSentences[0][0]].length;
const demoReply = demoSentences.map(row => row[0]).join(' ');
export const demoTranslation = {
  reply: demoReply,
  sentences: [{ start: 0, end: firstLength }, { start: firstLength + 1, end: [...demoReply].length }],
};

function translateDemo(source) {
  const language = getLanguage();
  const index = language === 'uk' ? 2 : 1;
  const samples = [...demoSentences,
    ['Myslíš', 'Ты имеешь в виду', 'Ти маєш на увазі'],
    ['Myslíš hlavní', 'Ты имеешь в виду главный', 'Ти маєш на увазі головний'],
    ['hlavní', 'главный', 'головний'],
    ['hlavní nádraží', 'главный вокзал', 'головний вокзал'],
    ['nádraží', 'вокзал', 'вокзал'],
    ['Půjdeme', 'Пойдём', 'Підемо'],
    ['pěšky', 'пешком', 'пішки'],
    ['obchodu', 'магазин', 'магазин'],
    ['obchodě', 'магазине', 'магазині'],
    ['výborné', 'отличное', 'чудове'],
    ['předem', 'заранее', 'заздалегідь'],
    ['jablka', 'яблока', 'яблука'],
    ['jablko', 'яблоко', 'яблуко'],
  ];
  const fragment = s => s.replace(/[?.]$/, '');
  const translation = source === demoReply ? demoSentences.map(row => row[index]).join(' ')
    : samples.find(row => fragment(row[0]) === fragment(source))?.[index];
  if (!translation) throw new Error('unknown-demo-fragment');
  return { translation, language };
}

export async function requestTranslation(replyId, initData, range, fetchImpl = fetch) {
  if (!initData || !Number.isSafeInteger(replyId) || replyId < 1) throw new Error('401');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 25000);
  try {
    const body = range ? { start: range.start, end: range.end } : {};
    if (range?.source && range.source !== 'reply') body.source = range.source;
    const response = await fetchImpl(`/api/feedback/${replyId}/translation`, {
      method: 'POST',
      headers: { 'X-Telegram-Init-Data': initData, 'Content-Type': 'application/json' },
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: controller.signal,
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(String(response.status));
    const data = await response.json();
    if (!['ru', 'uk'].includes(data?.language) || typeof data.translation !== 'string' || !data.translation.trim()) {
      throw new Error('invalid-response');
    }
    return data;
  } finally { clearTimeout(timer); }
}

export function initializeReplyTranslation({ feedback, initData, demo, elements = [], doc = document }) {
  const byId = id => doc.getElementById(id);
  const original = byId('reply-text');
  const whole = byId('translate-reply');
  const sheet = byId('translation-sheet');
  const cancelSheetDrag = bindSheetPosition(sheet, byId('translation-handle'));
  const closeButton = byId('translation-close');
  const source = byId('translation-source');
  const status = byId('translation-status');
  const result = byId('translation-result');
  const targets = [{ element: original, text: feedback.reply_cs, source: 'reply' }, ...elements];
  const selections = [];
  let activeTarget = null;
  // The promise also covers a second tap before the first request finishes.
  const translations = new Map();
  let revision = 0;
  let wholeReply = false;

  async function show(target, range) {
    const current = ++revision;
    for (const other of targets) if (other !== target) other.selection?.clear();
    activeTarget = target;
    const text = target.text;
    const chars = [...text];
    const excerpt = range ? chars.slice(range.start, range.end).join('') : text;
    const key = target.source + ':' + (range ? `${range.start}:${range.end}` : 'whole');
    wholeReply = !range;
    source.textContent = range ? excerpt : t('Весь ответ');
    source.lang = range ? 'cs' : getLanguage();
    status.textContent = t('Переводим…');
    result.textContent = '';
    result.hidden = true;
    sheet.hidden = false;
    sheet.querySelector('.translation-sheet-copy').scrollTop = 0;
    try {
      if (!translations.has(key)) {
        const pending = demo ? Promise.resolve(translateDemo(excerpt))
          : requestTranslation(feedback.reply_id, initData,
            range ? { ...range, source: target.source } : null);
        translations.set(key, pending.catch(error => {
          translations.delete(key);
          throw error;
        }));
      }
      const translated = await translations.get(key);
      if (current !== revision) return;
      result.lang = translated.language;
      result.textContent = translated.translation;
      result.hidden = false;
      status.textContent = '';
    } catch (error) {
      if (current !== revision) return;
      const reasons = {
        '401': 'Открой разбор заново из чата.',
        '404': 'Открой разбор заново из чата.',
        '422': 'Выдели фразу в пределах одного предложения.',
        '429': 'Лимит переводов исчерпан. Попробуй позже.',
      };
      status.textContent = t(reasons[error.message] || 'Перевод пока недоступен. Попробуй позже.');
    }
  }

  for (const target of targets) {
    const ranges = feedback.translation_sources?.[target.source]
      || (target.source === 'reply' ? feedback.translation_sentences : null)
      || (demo && target.text.trim() ? [{ start: 0, end: [...target.text].length }] : []);
    target.selection = bindTranslationSelection(target.element, target.text, ranges,
      range => show(target, range), { latinOnly: target.latinOnly });
    selections.push(target.selection);
  }
  function close() {
    revision++;
    cancelSheetDrag();
    sheet.hidden = true;
    result.textContent = '';
    status.textContent = '';
    selections.forEach(selection => selection.clear());
  }
  function dismiss() {
    close();
    if (wholeReply) whole.focus({ preventScroll: true });
    else activeTarget?.selection.focus();
  }
  whole.addEventListener('click', () => {
    selections.forEach(selection => selection.clear());
    return show(targets[0], null);
  });
  closeButton.addEventListener('click', dismiss);
  doc.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !sheet.hidden) {
      event.preventDefault();
      dismiss();
    }
  });
  if (doc.defaultView?.ResizeObserver) {
    const observer = new doc.defaultView.ResizeObserver(() => {
      if (!sheet.hidden) byId('feedback').style.setProperty('--translation-sheet-height', sheet.offsetHeight + 'px');
    });
    observer.observe(sheet);
  }
  byId('translation-help').hidden = false;
  byId('reply-translation').hidden = !feedback.reply_cs.trim();
  return close;
}
