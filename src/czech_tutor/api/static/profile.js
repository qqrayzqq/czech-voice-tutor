import { linkDocuments } from './public-links.mjs';
import { initializeLocalization, getLanguage, setLanguage, t, onLanguageChange } from './localization.mjs';
import { initializeMiniApp, revealMiniApp, buildMiniAppLink, miniAppReturnLink } from './mini-app-ui.mjs';
import { initializeProfileNavigation } from './profile-navigation.mjs';
import { initializePracticeStarters } from './practice-starters.mjs';
import { startPractice } from './practice-client.mjs';
import { initializePilotProfile } from './pilot-profile.mjs';
import { initializePracticeActivity } from './practice-activity.mjs';
import { initializeLearning } from './learning.mjs';
import { initializeGeneralFeedback } from './general-feedback.mjs';
import { createProfilePreferences } from './profile-state.mjs';
import { loadProfile, updateAnswerLength, updateLanguageLevel, updateResponseMode, updateInterfaceLanguage } from './profile-client.mjs';

initializeLocalization();
const byId = id => document.getElementById(id);
const params = new URLSearchParams(window.location.search);
const demo = params.get('demo') === '1';
const previewState = demo ? params.get('state') : null;
let usage = demo ? demoUsage() : null;
let refreshingUsage = false;
let usageNeedsRefresh = false;
let preferences;
let stopPilot;
let activity;
function demoUsage() {
  const period = ['admin', 'daily'].includes(params.get('usage')) ? params.get('usage') : 'trial';
  const admin = period === 'admin';
  const daily = period === 'daily';
  const empty = params.get('usage') === 'empty';
  return {
    period, reset_at: admin ? null : new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
    asr_remaining: admin ? null : empty ? 0 : daily ? 5 : 14, asr_limit: admin ? null : daily ? 6 : 15,
    asr_seconds_remaining: admin ? null : empty ? 0 : daily ? 390 : 1110, asr_seconds_limit: admin ? null : daily ? 480 : 1200,
    llm_remaining: admin ? null : empty ? 0 : daily ? 7 : 24, llm_limit: admin ? null : daily ? 8 : 25,
    tts_remaining: admin ? null : empty ? 0 : daily ? 7 : 24, tts_limit: admin ? null : daily ? 8 : 25,
  };
}

function renderUsage() {
  byId('profile-usage').hidden = false;
  const admin = usage?.period === 'admin';
  byId('usage-unavailable-note').hidden = Boolean(usage);
  byId('usage-status').hidden = !usage;
  byId('usage-status').textContent = t(admin ? 'Администратор' : usage?.period === 'trial' ? 'Пробные 24 часа' : 'На сегодня');
  byId('usage-resources').hidden = admin || !usage;
  byId('usage-admin-note').hidden = !admin;
  byId('usage-reset').hidden = admin || !usage;
  if (admin || !usage) return;
  for (const resource of ['asr', 'llm', 'tts']) {
    const remaining = usage[`${resource}_remaining`];
    const limit = usage[`${resource}_limit`];
    byId(`usage-${resource}-value`).textContent = String(remaining);
    byId(`usage-${resource}-limit`).textContent = t('из {count}', { count: limit });
    byId(`usage-${resource}-meter`).max = Math.max(1, limit);
    byId(`usage-${resource}-meter`).value = remaining;
    byId(`usage-${resource}-resource`).classList.toggle('is-empty', remaining === 0);
  }
  const seconds = usage.asr_seconds_remaining;
  byId('usage-asr-detail').textContent = t('Всего осталось {minutes} мин {seconds} с. Одна запись — до 1 мин 30 с.', {
    minutes: Math.floor(seconds / 60), seconds: seconds % 60,
  });
  if (usage.reset_at) {
    const time = new Intl.DateTimeFormat({ ru: 'ru-RU', uk: 'uk-UA', en: 'en-GB' }[getLanguage()], {
      timeZone: 'Europe/Prague', day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    }).format(new Date(usage.reset_at));
    byId('usage-reset').textContent = t(usage.period === 'trial'
      ? 'Пробный период до {time} по Праге.' : 'Обновится {time} по Праге.', { time });
  } else {
    byId('usage-reset').textContent = t('Пробные 24 часа начнутся после первого ответа.');
  }
}

function markUsageStale() {
  usageNeedsRefresh = true;
}

async function refreshUsageOnReturn() {
  if (!usageNeedsRefresh || !ready || demo || document.hidden || byId('panel-profile').hidden || refreshingUsage) return;
  usageNeedsRefresh = false;
  refreshingUsage = true;
  try {
    usage = (await loadProfile(telegram.initData)).usage ?? null;
    byId('usage-stale').hidden = true;
  } catch {
    byId('usage-stale').hidden = !usage;
  } finally {
    refreshingUsage = false;
    renderUsage();
  }
}

function onVisibilityChange() {
  if (document.hidden) markUsageStale();
  else void refreshUsageOnReturn();
}

function setPreferences(settings = {}) {
  const profile = createProfilePreferences(settings);
  preferences = { level: profile.languageLevel, length: profile.answerLength, mode: profile.responseMode, locale: profile.interfaceLanguage };
}
setPreferences(demo ? {
  language_level: 'B2', answer_length: 'medium',
  interface_language: ['ru', 'uk', 'en'].includes(params.get('lang')) ? params.get('lang') : 'ru',
} : {});
const radios = {
  level: [...document.querySelectorAll('input[name="language_level"]')],
  length: [...document.querySelectorAll('input[name="answer_length"]')],
  locale: [...document.querySelectorAll('input[name="interface_language"]')],
};
const levelHints = {
  A1: 'В разговоре — простые слова, короткие фразы и знакомые темы.',
  A2: 'В разговоре — повседневные ситуации: покупки, встречи, работа и отдых.',
  B1: 'В разговоре — истории, планы и обсуждения с понятными объяснениями.',
  B2: 'В разговоре — развёрнутые ответы, аргументы и более разнообразная речь.',
  C1: 'В разговоре — сложные темы, точные формулировки и оттенки смысла.',
  C2: 'В разговоре — свободное обсуждение, стилистика и тонкости формулировок.',
};
const lengthHints = {
  short: 'Коротко и по делу — удобно для живого диалога.',
  medium: 'Чуть больше деталей и примеров, чтобы поддержать разговор.',
  long: 'Развёрнутые ответы с подробностями и пояснениями.',
};
const lengthNames = { short: 'короткие', medium: 'средние', long: 'длинные' };
const failNextSave = {
  level: ['save-error', 'level-save-error'].includes(previewState),
  length: previewState === 'length-save-error',
  locale: previewState === 'locale-save-error',
};
let loading = false;
let ready = false;
let menuUpdated;
const localPreview = Boolean(window.localConversation || document.documentElement?.hasAttribute?.('data-owner-practice'));
let localDialogue;
let learning;

const telegram = initializeMiniApp();
const terms = document.querySelector?.('[data-document="terms"]');
if (terms) terms.hidden = !localPreview;
const generalFeedback = initializeGeneralFeedback({ telegram, demo, onOpenHelp: () => byId('nav-help').click() });
const returnLink = miniAppReturnLink(window.location.search);
const navigation = initializeProfileNavigation(telegram, { returnLink, onScreen: (key, reset) => learning?.show(key, reset), onShowProfile: () => {
  void refreshUsageOnReturn();
  void activity?.refresh();
} });
const stopStarters = initializePracticeStarters({
  localStart: window.localConversation ? async topic => (await localDialogue)?.start(topic) : null,
  demo,
  startPractice: telegram?.initData ? (topic, id) => startPractice(topic, id, telegram.initData) : null,
  onStarted: () => telegram?.close(),
});
byId('profile-demo-link').href = '?demo=1';
const textResponseToggle = byId('text-response-toggle');
textResponseToggle.addEventListener('change', () => {
  selectPreference('mode', textResponseToggle.checked ? 'text' : 'voice');
});
textResponseToggle.addEventListener('click', event => {
  if (preferences.mode.saving) event.preventDefault();
});
textResponseToggle.addEventListener('keydown', event => {
  if (preferences.mode.saving && event.key === ' ') event.preventDefault();
});

function renderPreference(key) {
  const preference = preferences[key];
  const statusId = key === 'mode' ? 'response-mode-status' : key + '-status';
  byId(statusId).hidden = !demo && !preference.saving && !preference.error && !preference.confirmed
    && !(key === 'level' && !preference.savedValue);
  if (key === 'locale') {
    radios.locale.forEach(radio => {
      radio.checked = radio.value === preference.selectedValue;
      radio.setAttribute('aria-disabled', String(preference.saving));
    });
    byId('locale-fieldset').setAttribute('aria-busy', String(preference.saving));
    byId('locale-save-error').hidden = !preference.error;
    byId('locale-status').textContent = preference.saving ? t('Сохраняем…')
      : preference.error ? '' : t(demo ? 'Язык выбран в демо.' : menuUpdated === false
        ? 'Язык сохранён. Если меню Telegram осталось прежним, открой чат заново.' : 'Язык сохранён.');
    return;
  }
  if (key === 'mode') {
    textResponseToggle.checked = preference.selectedValue === 'text';
    textResponseToggle.setAttribute('aria-disabled', String(preference.saving));
    byId('response-mode-status').textContent = preference.saving ? t('Сохраняем…')
      : preference.error ? t('Сохранение не подтверждено. Повтори попытку.')
      : t(demo ? preference.savedValue === 'text' ? 'В демо выбран текстовый ответ.' : 'В демо выбран голосовой ответ.' : preference.savedValue === 'text' ? 'Сохранён текстовый ответ.' : 'Сохранён голосовой ответ.');
    byId('mode-save-error').hidden = !preference.error;
    return;
  }
  radios[key].forEach(radio => {
    radio.checked = radio.value === preference.selectedValue;
    radio.setAttribute('aria-disabled', String(preference.saving));
  });
  byId(`${key}-fieldset`).setAttribute('aria-busy', String(preference.saving));
  byId(`${key}-save-error`).hidden = !preference.error;
  const status = byId(`${key}-status`);
  status.classList.toggle('is-confirmed', preference.confirmed);
  if (preference.saving) {
    status.textContent = t(demo ? 'Применяем выбор в демо…' : 'Сохраняем…');
  } else if (preference.error) {
    status.textContent = t(demo ? 'Выбор пока не применён.' : 'Сохранение не подтверждено.');
  } else if (key === 'level') {
    status.textContent = preference.savedValue
      ? t(demo ? 'В демо выбран уровень {level}.' : 'Сохранён уровень {level}.', { level: preference.savedValue })
      : t('Нажми на уровень — он выберется сразу.');
  } else {
    status.textContent = t(demo ? 'В демо выбраны {length} ответы.' : 'Сохранены {length} ответы.', { length: t(lengthNames[preference.savedValue]) });
  }
  if (key === 'level') {
    if (preference.selectedValue) byId('level-hint').textContent = t(levelHints[preference.selectedValue]);
  } else {
    byId('length-hint').textContent = t(lengthHints[preference.selectedValue]);
  }
}

async function selectPreference(key, value) {
  if (!ready) return;
  const pending = preferences[key].select(value, async selected => {
    if (demo) {
      await new Promise(resolve => setTimeout(resolve, 500));
      if (failNextSave[key]) {
        failNextSave[key] = false;
        throw new Error('Synthetic profile preference save failure');
      }
    } else {
      const save = { level: updateLanguageLevel, length: updateAnswerLength, mode: updateResponseMode, locale: updateInterfaceLanguage }[key];
      const result = await save(selected, telegram.initData);
      if (key === 'locale') menuUpdated = result.menu_updated;
    }
  });
  if (key === 'locale') setLanguage(preferences.locale.selectedValue);
  renderPreference(key);
  await pending;
  if (key === 'locale') setLanguage(preferences.locale.selectedValue);
  renderPreference(key);
}

async function showProfile({ showError = false, keepLoading = false } = {}) {
  if (loading) return;
  loading = true;
  ready = false;
  byId('profile-loading').hidden = false;
  byId('profile-content').hidden = true;
  byId('profile-unavailable').hidden = true;
  byId('profile-load-error').hidden = true;
  byId('main-content').setAttribute('aria-busy', 'true');
  try {
    if (demo) {
      await new Promise(resolve => setTimeout(resolve, 350));
      if (keepLoading) return;
      if (showError) throw new Error('Synthetic profile load failure');
    } else {
      if (!telegram?.initData) {
        byId('profile-unavailable').hidden = false;
        return;
      }
      const settings = await loadProfile(telegram.initData);
      setPreferences(settings);
      byId('owner-tools').hidden = settings.can_open_crm !== true;
      usage = settings.usage ?? null;
      setLanguage(settings.interface_language);
    }
    byId('profile-demo-notice').hidden = !demo;
    byId('profile-live-notice').hidden = demo;
    byId('profile-content').hidden = false;
    Object.keys(preferences).forEach(renderPreference);
    renderUsage();
    ready = true;
    if (!demo) {
      learning ||= initializeLearning(telegram, true, () => preferences.level.selectedValue);
      learning?.show(navigation.current());
      if (!localDialogue && document.querySelector?.('[data-quick-practice]')) {
        localDialogue = import('./dialogue.mjs').then(({ mountDialogue }) => mountDialogue(telegram));
      }
    }
    activity ||= initializePracticeActivity({ telegram, demo });
    stopPilot ||= initializePilotProfile({ telegram, demo, generalFeedback });
  } catch (error) {
    const messages = {
      unauthorized: 'Сессия истекла или доступ недоступен. Закрой мини-приложение и открой его снова из Telegram.',
      'not-found': 'Твой профиль пока не найден. Вернись в чат с ботом.',
    };
    byId('profile-load-error-message').textContent = t(messages[error.code]
      || 'Не удалось загрузить настройки. Попробуй ещё раз немного позже.');
    byId('profile-load-error').hidden = false;
  } finally {
    if (!(demo && keepLoading)) {
      byId('profile-loading').hidden = true;
      byId('main-content').setAttribute('aria-busy', 'false');
    }
    loading = false;
    navigation.restoreScroll();
    const recapTarget = byId('recap-disclosure');
    if (recapTarget?.classList?.contains?.('recap-entry') && navigation.current() === 'practice') {
      await document.fonts?.ready;
      const statusHeight = byId('pilot-summary-state').getBoundingClientRect().height;
      recapTarget.style.setProperty('--recap-entry-status-height', statusHeight + 'px');
      window.scrollBy({top: recapTarget.getBoundingClientRect().top - 16, behavior: 'instant'});
    }
    revealMiniApp();
  }
}

Object.keys(radios).forEach(key => {
  radios[key].forEach(radio => {
    radio.addEventListener('change', () => selectPreference(key, radio.value));
    radio.addEventListener('click', event => {
      if (preferences[key].saving) event.preventDefault();
    });
    radio.addEventListener('keydown', event => {
      if (preferences[key].saving && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', ' ', 'Home', 'End'].includes(event.key)) {
        event.preventDefault();
      }
    });
  });
  if (key !== 'locale') byId(`${key}-retry`).addEventListener('click', () => {
    selectPreference(key, preferences[key].selectedValue);
  });
});

byId('mode-retry').addEventListener('click', () => selectPreference('mode', preferences.mode.selectedValue));

function updatePrivacyLink() {
  linkDocuments(telegram, getLanguage(), document, localPreview);
  const privacyParams = new URLSearchParams(window.location.search);
  privacyParams.set('lang', getLanguage());
  const privacyTitle = byId('permissions-link-title');
  if (privacyTitle) privacyTitle.textContent = ({
    ru: 'Данные и конфиденциальность', uk: 'Дані й конфіденційність', en: 'Privacy and data'
  })[getLanguage()];
  byId('permissions-link').href = buildMiniAppLink('permissions.html', privacyParams);
  byId('context-return').hidden = !returnLink;
  if (returnLink) {
    const returnParams = new URLSearchParams(window.location.search);
    returnParams.set('lang', getLanguage());
    returnLink.href = miniAppReturnLink(returnParams).href;
    byId('context-return').href = returnLink.href;
    byId('context-return-label').textContent = t(returnLink.label);
  }
}
updatePrivacyLink();
const stopLocaleUpdates = onLanguageChange(() => {
  updatePrivacyLink();
  Object.keys(preferences).forEach(renderPreference);
  renderUsage();
});
document.addEventListener('visibilitychange', onVisibilityChange);
window.addEventListener('pageshow', refreshUsageOnReturn);
telegram?.onEvent('deactivated', markUsageStale);
telegram?.onEvent('activated', refreshUsageOnReturn);
window.addEventListener('pagehide', event => {
  if (event.persisted) {
    markUsageStale();
  } else {
    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('pageshow', refreshUsageOnReturn);
    telegram?.offEvent?.('deactivated', markUsageStale);
    telegram?.offEvent?.('activated', refreshUsageOnReturn);
    stopLocaleUpdates();
    stopStarters();
    stopPilot?.();
    activity?.stop();
    generalFeedback?.stop();
  }
});
byId('profile-retry').addEventListener('click', () => showProfile());
showProfile({ showError: previewState === 'error', keepLoading: previewState === 'loading' });
