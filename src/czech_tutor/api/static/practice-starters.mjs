import { setButtonWaiting } from './button-waiting.mjs';
import { t, onLanguageChange } from './localization.mjs';
import { newPracticeRequestId, practiceErrorMessage } from './practice-client.mjs';

export const practiceStarters = Object.freeze({
  "intro": "Ahoj! Pojďme se seznámit. Jak se máš?",
  "work": "Pojďme si procvičit rozhovor s kolegou. Zeptej se mě, jak se mi dnes daří v práci.",
  "everyday": "Zahrajme si situaci v kavárně. Chci si objednat kávu a něco k jídlu.",
  "shopping": "Zahrajme si situaci v obchodě. Ty jsi prodavač a já hledám potraviny na večeři. Začni jednou krátkou otázkou.",
  "housing": "Zahrajme si rozhovor o bydlení. Ty jsi pronajímatel a já chci nahlásit závadu v bytě a domluvit opravu. Začni jednou krátkou otázkou.",
  "health": "Zahrajme si telefonát do ordinace. Ty pracuješ na recepci a já se chci objednat k lékaři. Procvičujeme jen jazyk, ne zdravotní rady. Začni jednou krátkou otázkou.",
  "transport": "Zahrajme si situaci na nádraží. Ty pracuješ u pokladny a já si chci koupit jízdenku a zeptat se na spoj. Začni jednou krátkou otázkou.",
  "documents": "Zahrajme si rozhovor na pracovišti MVČR/OAMP. Ty jsi pracovník přepážky a já si chci domluvit návštěvu a zeptat se na doklad. Procvičujeme jen jazyk: nevymýšlej právní požadavky, lhůty ani rozhodnutí o pobytu. Začni jednou krátkou otázkou.",
  "post": "Zahrajme si situaci na poště. Ty pracuješ u přepážky a já chci poslat balík. Začni jednou krátkou otázkou."
});

export async function copyStarter(text, {
  clipboard = globalThis.navigator?.clipboard,
  document = globalThis.document,
} = {}) {
  try {
    if (clipboard?.writeText) {
      await clipboard.writeText(text);
      return true;
    }
  } catch {
    // WebViews may expose the API without granting clipboard access.
  }
  const previousFocus = document?.activeElement;
  let input;
  try {
    input = document.createElement('textarea');
    input.value = text;
    input.readOnly = true;
    input.tabIndex = -1;
    input.style.position = 'fixed';
    input.style.left = '-9999px';
    input.style.fontSize = '16px';
    document.body.appendChild(input);
    input.select();
    input.setSelectionRange(0, text.length);
    return document.execCommand?.('copy') === true;
  } catch {
    return false;
  } finally {
    input?.remove();
    previousFocus?.focus?.({ preventScroll: true });
  }
}

export function initializePracticeStarters({
  document = globalThis.document,
  clipboard = globalThis.navigator?.clipboard,
  localStart = null, startPractice = null, onStarted = () => {}, makeRequestId = newPracticeRequestId, demo = false,
} = {}) {
  const byId = id => document.getElementById(id);
  const phrase = byId('starter-phrase');
  const copy = byId('starter-copy');
  const status = byId('starter-status');
  const start = byId('starter-start');
  const startStatus = byId('starter-start-status');
  let selected = 'intro';
  let result = '';
  let selectionVersion = 0;
  let copying = false;
  let starting = false;
  let sent = false;
  let requestId = null;
  const requestIds = new Map();
  const sentTopics = new Set();
  const blockedTopics = new Map();
  let startMessage = '';
  let startFailed = false;
  let restoreWaiting;

  function render() {
    for (const key of Object.keys(practiceStarters)) {
      byId(`starter-${key}`).setAttribute('aria-pressed', String(key === selected));
      byId(`starter-${key}`).disabled = starting;
    }
    phrase.value = practiceStarters[selected];
    copy.disabled = copying || starting;
    start.disabled = starting || sent || blockedTopics.has(selected) || (!startPractice && !demo);
    restoreWaiting?.(); restoreWaiting = null;
    byId('starter-start-label').textContent = t(sent ? 'Разговор начат'
      : startFailed ? 'Попробовать ещё раз' : 'Начать разговор');
    if (starting) restoreWaiting = setButtonWaiting(start, t('Начинаем…'));
    startStatus.textContent = t(startMessage);
    startStatus.classList?.toggle('is-announcement', starting);
    const messages = {
      copying: 'Копируем…',
      copied: 'Скопировано. Вставь реплику в чат с ботом.',
      failed: 'Не удалось скопировать. Выдели реплику и скопируй вручную.',
    };
    status.textContent = result ? t(messages[result]) : '';
  }

  for (const key of Object.keys(practiceStarters)) {
    byId(`starter-${key}`).addEventListener('click', () => {
      if (starting || key === selected) return;
      selected = key;
      selectionVersion++;
      result = '';
      sent = sentTopics.has(key);
      requestId = requestIds.get(key) ?? null;
      startMessage = blockedTopics.get(key) || '';
      startFailed = Boolean(startMessage);
      render();
    });
  }
  copy.addEventListener('click', async () => {
    if (copying) return;
    const version = selectionVersion;
    copying = true;
    result = 'copying';
    render();
    const copied = await copyStarter(practiceStarters[selected], { clipboard, document });
    copying = false;
    if (version === selectionVersion) {
      result = copied ? 'copied' : 'failed';
      if (!copied) {
        phrase.focus();
        phrase.select();
      }
    }
    render();
  });
  start.addEventListener('click', async () => {
    if (starting || sent || blockedTopics.has(selected)) return;
    if (localStart) {
      starting = true; render();
      try { await localStart(selected); }
      finally { starting = false; render(); }
      return;
    }
    if (demo || !startPractice) {
      startMessage = 'Открой профиль в Telegram, чтобы начать разговор.';
      render();
      return;
    }
    starting = true;
    result = '';
    startFailed = false;
    startMessage = 'Бот готовит первый ответ…';
    render();
    try {
      requestId ||= makeRequestId();
      requestIds.set(selected, requestId);
      await startPractice(selected, requestId);
      sent = true;
      sentTopics.add(selected);
      startMessage = 'Разговор начат. Вернись в чат с ботом.';
    } catch (error) {
      startFailed = true;
      startMessage = practiceErrorMessage(error);
      if (error.retryAvailable === false) blockedTopics.set(selected, startMessage);
    } finally {
      starting = false;
      render();
    }
    if (sent) onStarted();
  });
  const unsubscribe = onLanguageChange(render);
  render();
  return unsubscribe;
}
