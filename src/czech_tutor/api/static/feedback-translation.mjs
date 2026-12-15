const learningCloseListeners = new WeakMap();
import { failureCode, learningClient } from './learning-client.mjs';
import { getLanguage, t } from './localization.mjs';
import { bindTranslationSelection } from './translation-selection.mjs';
import { bindSheetPosition } from './translation-sheet.mjs';

const demoSentences = [
  ['Myslíš hlavní nádraží?', 'Ты имеешь в виду главный вокзал?', 'Ти маєш на увазі головний вокзал?', 'Do you mean the main station?'],
  ['Půjdeme pěšky.', 'Пойдём пешком.', 'Підемо пішки.', 'We will walk.'],
];
const firstLength = [...demoSentences[0][0]].length;
const demoReply = demoSentences.map(row => row[0]).join(' ');
export const demoTranslation = {
  reply: demoReply,
  sentences: [{ start: 0, end: firstLength }, { start: firstLength + 1, end: [...demoReply].length }],
};

function translateDemo(source) {
  const language = getLanguage();
  const index = { ru: 1, uk: 2, en: 3 }[language];
  const samples = [...demoSentences,
    ['Myslíš', 'Ты имеешь в виду', 'Ти маєш на увазі', 'Do you mean'],
    ['Myslíš hlavní', 'Ты имеешь в виду главный', 'Ти маєш на увазі головний', 'Do you mean the main'],
    ['hlavní', 'главный', 'головний', 'main'],
    ['hlavní nádraží', 'главный вокзал', 'головний вокзал', 'main station'],
    ['nádraží', 'вокзал', 'вокзал', 'station'],
    ['Půjdeme', 'Пойдём', 'Підемо', 'We will go'],
    ['pěšky', 'пешком', 'пішки', 'on foot'],
    ['obchodu', 'магазин', 'магазин', 'shop'],
    ['obchodě', 'магазине', 'магазині', 'shop'],
    ['výborné', 'отличное', 'чудове', 'excellent'],
    ['předem', 'заранее', 'заздалегідь', 'in advance'],
    ['jablka', 'яблока', 'яблука', 'apples'],
    ['jablko', 'яблоко', 'яблуко', 'apple'],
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
    if (!response.ok) throw new Error(await failureCode(response));
    const data = await response.json();
    if (!['ru', 'uk', 'en'].includes(data?.language) || typeof data.translation !== 'string' || !data.translation.trim()) {
      throw new Error('invalid-response');
    }
    return data;
  } finally { clearTimeout(timer); }
}

export function translationRanges(feedback, target, demo = false) {
  const ranges = feedback.translation_sources?.[target.source]
    || (target.source === 'reply' ? feedback.translation_sentences : null)
    || ((demo || (feedback.learning_available === true && !target.latinOnly
      && /^(reply|correction\.\d+\.(original|corrected))$/.test(target.source)))
      && target.text.trim() ? [{ start: 0, end: [...target.text].length }] : []);
  if (!Array.isArray(ranges)) return [];
  // English prose uses Latin letters too. Sentence boundaries do not identify Czech.
  if (target.latinOnly && (feedback.feedback_language ?? feedback.interface_language) === 'en') {
    return ranges.filter(range => range?.language === 'cs');
  }
  return ranges;
}

export function initializeReplyTranslation({ feedback, initData, demo, elements = [], doc = document, learning = null }) {
  const cards = feedback.learning_available === true && !demo;
  const resolve = cards ? learningClient(initData) : null;
  const l = (ru, uk, en) => ({ ru, uk, en })[getLanguage()] || ru;
  const byId = id => doc.getElementById(id);
  const original = byId('reply-text');
  const whole = byId('translate-reply');
  const sheet = byId('translation-sheet');
  const cancelSheetDrag = bindSheetPosition(sheet, byId('translation-handle'));
  const closeButton = byId('translation-close');
  const source = byId('translation-source');
  const status = byId('translation-status');
  const result = byId('translation-result');
  const retry = byId('translation-retry');
  const permissions = byId('translation-permissions');
  const targets = [{ element: original, text: feedback.reply_cs, source: 'reply' }, ...elements];
  const selections = [];
  let activeTarget = null;
  let activeRange = null;
  // The promise also covers a second tap before the first request finishes.
  const translations = new Map();
  let revision = 0;
  let wholeReply = false;

  function revealWord(word) {
    if (sheet.hidden || !word?.getBoundingClientRect) return;
    const bounds = word.getBoundingClientRect();
    const overlay = sheet.getBoundingClientRect();
    const view = doc.defaultView;
    const navTop = doc.querySelector?.('.feedback-nav')?.getBoundingClientRect().top;
    const bottom = Number.isFinite(navTop) ? Math.min(view.innerHeight, navTop) : view.innerHeight;
    const visibleAbove = bounds.top >= 12 && bounds.bottom <= overlay.top - 12;
    const visibleBelow = bounds.top >= overlay.bottom + 12 && bounds.bottom <= bottom - 12;
    if (visibleAbove || visibleBelow) return;
    const above = overlay.top - 12;
    const below = bottom - overlay.bottom - 12;
    view.scrollBy({ top: above >= below ? bounds.bottom - overlay.top + 12
      : bounds.top - overlay.bottom - 12, behavior: 'instant' });
  }

  function updateSheetSpace() {
    if (sheet.hidden) return;
    byId('feedback').style.setProperty('--translation-sheet-height', sheet.offsetHeight + 'px');
    if (!wholeReply) revealWord(activeTarget?.element.querySelector('.translation-word.is-selected[tabindex="0"]'));
  }

  async function show(target, range) {
    const current = ++revision;
    for (const other of targets) if (other !== target) other.selection?.clear();
    activeTarget = target;
    activeRange = range;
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
    retry.hidden = true;
    if (permissions) permissions.hidden = true;
    learning?.clearSelection();
    sheet.hidden = false;
    sheet.querySelector('.translation-sheet-copy').scrollTop = 0;
    updateSheetSpace();
    try {
      if (!translations.has(key)) {
        const selection = range ? { ...range, reply_id: feedback.reply_id, source: target.source } : null;
        const canResolve = selection && /^(reply|correction\.\d+\.(original|corrected))$/.test(target.source);
        const pending = demo ? Promise.resolve(translateDemo(excerpt))
          : cards && canResolve ? resolve('drafts/resolve', selection).then(async draft => {
            let translated = { translation: draft.translation || '', language: draft.language, draft };
            if (!translated.translation && feedback.translation_available) {
              try { translated = { ...await requestTranslation(feedback.reply_id, initData, selection), draft }; }
              catch { /* Saving a word stays available when the translator fails. */ }
            }
            return translated;
          }) : requestTranslation(feedback.reply_id, initData,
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
      result.hidden = !translated.translation;
      if (range && !demo) learning?.selection({ reply_id: feedback.reply_id, source: target.source,
        start: range.start, end: range.end }, excerpt, translated);
      status.textContent = translated.translation ? '' : l(
        'Укажи значение при добавлении карточки.',
        'Вкажи значення під час додавання картки.',
        'Add a meaning when you save the card.');
      updateSheetSpace();
    } catch (error) {
      if (current !== revision) return;
      const reasons = {
        '403': 'Нет доступа к этому переводу.',
        privacy_permission_required: 'Для перевода нужно разрешить переписку с ботом.',
        '401': 'Открой разбор заново из чата.',
        '404': 'Открой разбор заново из чата.',
        '422': 'Выдели фразу в пределах одного предложения.',
        '429': 'Лимит переводов исчерпан. Попробуй позже.',
      };
      const reason = reasons[error.message];
      if (permissions && error.message === 'privacy_permission_required') {
        permissions.href = './permissions.html?lang=' + getLanguage();
        permissions.hidden = false;
      }
      status.textContent = t(reason || 'Не удалось загрузить перевод. Попробуй ещё раз.');
      retry.hidden = Boolean(reason) || demo;
      updateSheetSpace();
    }
  }

  for (const target of targets) {
    const ranges = translationRanges(feedback, target, demo);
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
    retry.hidden = true;
    if (permissions) permissions.hidden = true;
    learning?.clearSelection();
    selections.forEach(selection => selection.clear());
  }
  function dismiss() {
    close();
    if (wholeReply) whole.focus({ preventScroll: true });
    else activeTarget?.selection.focus();
  }
  whole.addEventListener('click', event => {
    selections.forEach(selection => selection.clear());
    const pending = show(targets[0], null);
    if (event.detail === 0) byId('translation-handle').focus({ preventScroll: true });
    return pending;
  });
  closeButton.addEventListener('click', dismiss);
  retry.addEventListener('click', () => show(activeTarget, activeRange));
  doc.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && !sheet.hidden && !doc.querySelector?.('[data-learning-open]')) {
      event.preventDefault();
      dismiss();
    }
  });
  doc.addEventListener('focusin', event => {
    if (event.target.matches?.('.translation-word')) revealWord(event.target);
  });
  if (doc.defaultView?.ResizeObserver) {
    const observer = new doc.defaultView.ResizeObserver(updateSheetSpace);
    observer.observe(sheet);
  }
  const previousListener = learningCloseListeners.get(doc);
  if (previousListener) doc.removeEventListener?.('learning-closed', previousListener);
  learningCloseListeners.set(doc, updateSheetSpace);
  doc.addEventListener('learning-closed', updateSheetSpace);
  byId('translation-help').hidden = false;
  byId('reply-translation').hidden = !feedback.reply_cs.trim() || (!demo && !feedback.translation_available);
  return close;
}
