import { linkDocuments } from './public-links.mjs';
import { initializeDisclosures } from './disclosure-motion.mjs';
import { initializeLocalization } from './localization.mjs';
import { buildMiniAppLink } from './mini-app-ui.mjs';
import { loadPrivacyTelegram } from './privacy-telegram.mjs';
import { readTheme } from './theme.mjs';
import { requestPermissions, permissionCommand, practiceCommand } from './privacy-permissions-client.mjs';

initializeLocalization();
initializeDisclosures();
const byId = id => document.getElementById(id);
const language = () => document.documentElement.lang;
const l = (ru, uk, en) => ({ru, uk, en})[language()] || ru;
const status = byId('permissions-status');
const actions = byId('permissions-actions');
let state, busy = false, epoch = 0;
const telegram = await loadPrivacyTelegram();
const localPreview = Boolean(document.documentElement?.hasAttribute?.('data-owner-practice'));
function theme() {
  document.documentElement.dataset.theme = readTheme() || telegram?.colorScheme
    || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
}
theme(); telegram?.onEvent?.('themeChanged', theme);
function links() {
  const context = new URLSearchParams(window.location.search);
  context.set('lang', language());
  byId('permissions-back').href = buildMiniAppLink('profile.html', context) + '#settings';
  linkDocuments(telegram, language(), document, localPreview);
}
function render() {
  const enabled = Boolean(state?.enforced);
  const first = enabled && !state.text_practice.granted;
  actions.hidden = !enabled;
  for (const link of document.querySelectorAll('[data-document="terms"]')) link.hidden = !localPreview;
  byId('permissions-title').textContent = l('Конфиденциальность и данные', 'Конфіденційність і дані', 'Privacy and data');
  byId('permissions-start').hidden = !first;
  byId('permission-list').hidden = first;
  byId('permissions-details').hidden = first;
  byId('permission-info').hidden = !enabled;
  byId('permissions-refresh').hidden = busy || Boolean(state);
  status.hidden = !status.textContent;
  links();
  if (!enabled) return;
  const notice = state.mini_app_notice ?? state.notice;
  byId('start-notice').textContent = first ? notice : '';
  byId('permissions-notice').textContent = first ? '' : notice;
  byId('permissions-begin').textContent = l('Начать с голосом', 'Почати з голосом', 'Start with voice');
  byId('permissions-text-only').textContent = l('Только текст', 'Лише текст', 'Text only');
  const voice = state.voice_processing.granted;
  byId('practice-state').textContent = voice
    ? l('Ты занимаешься голосом и текстом.', 'Ти займаєшся голосом і текстом.', 'You practise with voice and text.')
    : l('Ты занимаешься текстом.', 'Ти займаєшся текстом.', 'You practise with text.');
  byId('permission-voice').textContent = voice
    ? l('Выключить голосовой формат', 'Вимкнути голосовий формат', 'Turn off voice practice')
    : l('Включить голосовой формат', 'Увімкнути голосовий формат', 'Enable voice practice');
  byId('permission-chat').textContent = l('Приостановить занятия', 'Призупинити заняття', 'Pause practice');
}
async function update(command) {
  if (busy) return;
  busy = true;
  const requestEpoch = ++epoch;
  actions.inert = true;
  status.textContent = command ? '' : l('Загрузка…', 'Завантаження…', 'Loading…');
  try {
    const result = await requestPermissions(telegram?.initData, {command, language:language()});
    if (requestEpoch !== epoch) return;
    state = result;
    status.textContent = state.enforced ? '' : l('Управление данными доступно через чат с ботом.', 'Керування даними доступне в чаті з ботом.', 'Manage your data in the bot chat.');
  } catch (error) {
    if (requestEpoch !== epoch) return;
    status.textContent = error.message === 'unauthorized'
      ? l('Открой эту страницу из Telegram.', 'Відкрий цю сторінку з Telegram.', 'Open this page from Telegram.')
      : l('Не удалось сохранить выбор. Попробуй ещё раз.', 'Не вдалося зберегти вибір. Спробуй ще раз.', 'Could not save your choice. Try again.');
    // Keep the confirmed choice visible when a save fails.
    if (!command) state = undefined;
  } finally {
    if (requestEpoch === epoch) {busy = false; actions.inert = false; render();}
  }
}
function choose(purpose, action) {
  if (state?.enforced && !busy) void update(permissionCommand({...state, language:language()}, purpose, action));
}
function begin(voice) {
  if (state?.enforced && !busy) void update(practiceCommand({...state, language:language()}, voice));
}
byId('permission-chat').addEventListener('click', () => choose('text_practice', 'withdraw'));
byId('permission-voice').addEventListener('click', () => choose('voice_processing', state.voice_processing.granted ? 'withdraw' : 'grant'));
byId('permissions-begin').addEventListener('click', () => begin(true));
byId('permissions-text-only').addEventListener('click', () => begin(false));
byId('permissions-refuse').addEventListener('click', () => choose('text_practice', 'refuse'));
byId('permissions-refresh').addEventListener('click', () => void update());
const back = () => window.location.assign(byId('permissions-back').href);
if (telegram?.initData) {telegram.BackButton?.show(); telegram.BackButton?.onClick(back);}
window.addEventListener('pagehide', event => {
  if (event.persisted) return;
  epoch++; state = undefined; actions.hidden = true;
  byId('permissions-notice').textContent = ''; byId('start-notice').textContent = '';
  telegram?.BackButton?.offClick(back); telegram?.offEvent?.('themeChanged', theme);
});
links(); telegram?.ready?.(); void update();
