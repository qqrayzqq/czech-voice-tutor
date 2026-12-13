import { initializeNavIndicator } from './nav-indicator.mjs';
import { initializeDisclosures } from './disclosure-motion.mjs';
import { reserveBottomNavigation } from './native-layout.mjs';
import { t, onLanguageChange } from './localization.mjs';
import { parseReplyId } from './feedback-client.mjs';
import { parseVoiceJobId } from './voice-client.mjs';
import { readTheme, saveTheme } from './theme.mjs';
import { rememberTelegramContext } from './privacy-telegram.mjs';

export function initialFeedbackTab(search, feedback) {
  const tab = new URLSearchParams(search).get('tab');
  if (tab === 'reply') return 1;
  if (tab === 'corrections') return 0;
  if (!feedback) return 0;
  if (feedback.feedback_status && feedback.feedback_status !== 'evaluated') return 1;
  return feedback.corrections?.length ? 0 : 1;
}

export function buildMiniAppLink(page, search) {
  const source = new URLSearchParams(search);
  const params = new URLSearchParams();
  try {
    params.set('reply_id', String(parseReplyId(search)));
  } catch {
    // The profile is also available without a feedback message.
  }
  try {
    params.set('job_id', String(parseVoiceJobId(search)));
  } catch {
    // Voice identifiers are optional outside the editor.
  }
  const choices = { lang: ['ru', 'uk', 'en'], tab: ['reply', 'corrections'], return_to: ['reply', 'voice'] };
  for (const [key, values] of Object.entries(choices)) {
    const supplied = source.getAll(key);
    if (supplied.length === 1 && values.includes(supplied[0])) params.set(key, supplied[0]);
  }
  if (source.getAll('demo').length === 1 && source.get('demo') === '1') params.set('demo', '1');
  const query = params.toString();
  return `./${page}${query ? `?${query}` : ''}`;
}

export function miniAppReturnLink(search) {
  const safe = new URLSearchParams(buildMiniAppLink('', search).split('?')[1]);
  const source = new URLSearchParams(search);
  if (source.has('return_to') && !safe.has('return_to')) return null;
  const target = safe.get('return_to') || (safe.has('reply_id') ? 'reply' : safe.has('job_id') ? 'voice' : null);
  if (target === 'voice' && (safe.has('job_id') || safe.get('demo') === '1')) {
    return { href: buildMiniAppLink('voice.html', safe), label: 'К голосовому' };
  }
  if (target === 'reply' && (safe.has('reply_id') || safe.get('demo') === '1')) {
    return { href: buildMiniAppLink('', safe), label: 'К разбору' };
  }
  return null;
}

export function initializeMiniApp() {
  reserveBottomNavigation();
  initializeNavIndicator();
  initializeDisclosures();
  const telegram = window.Telegram?.WebApp;
  rememberTelegramContext(telegram);
  const themeButton = document.getElementById('theme-toggle');
  const closeButton = document.getElementById('close-button');
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  let manualTheme = readTheme();
  function applyTheme() {
    const theme = manualTheme || telegram?.colorScheme || (systemTheme.matches ? 'dark' : 'light');
    document.documentElement.dataset.theme = theme;
    themeButton.querySelector?.('use')?.setAttribute('href', './assets/icons.svg#' + (theme === 'dark' ? 'sun' : 'moon'));
    themeButton.setAttribute('aria-label', t(theme === 'dark' ? 'Включить светлую тему' : 'Включить тёмную тему'));
  }
  themeButton.addEventListener('click', () => {
    manualTheme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    saveTheme(manualTheme);
    applyTheme();
  });
  closeButton.hidden = !telegram?.initData;
  closeButton.addEventListener('click', () => telegram?.close());
  if (telegram) {
    if (telegram.initData) telegram.expand();
    telegram.onEvent('themeChanged', applyTheme);
  }
  systemTheme.addEventListener('change', applyTheme);
  onLanguageChange(applyTheme);
  applyTheme();
  return telegram;
}

export function revealMiniApp() {
  delete document.documentElement.dataset.uiPending;
  window.Telegram?.WebApp?.ready();
}
