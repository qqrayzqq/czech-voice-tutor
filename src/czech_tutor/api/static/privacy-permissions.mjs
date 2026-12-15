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
let state, busy = false, epoch = 0, needsRefresh = false, declined = false;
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
  byId('permission-list').hidden = first || declined;
  byId('permissions-details').hidden = first;
  byId('permission-info').hidden = !enabled;
  byId('permissions-refresh').hidden = busy || !needsRefresh && Boolean(state);
  for (const control of actions.querySelectorAll('button, input')) control.disabled = needsRefresh;
  status.hidden = !status.textContent;
  byId('data-contact-title').textContent = l('Копия или удаление данных', 'Копія або видалення даних', 'Copy or delete your data');
  byId('data-contact-explanation').textContent = l('Здесь можно запросить копию или удаление данных. Выбери удобный контакт и опиши запрос.', 'Тут можна запросити копію або видалення даних. Обери зручний контакт і опиши запит.', 'Request a copy or deletion of your data. Choose a contact and describe your request.');
  byId('data-contact-telegram').textContent = l('Написать в Telegram', 'Написати в Telegram', 'Contact on Telegram');
  byId('data-contact-copy').textContent = l('Скопировать адрес', 'Скопіювати адресу', 'Copy email address');
  links();
  if (!enabled) return;
  const notice = state.mini_app_notice ?? state.notice;
  byId('start-notice').textContent = first ? notice : '';
  byId('permissions-notice').textContent = first ? '' : notice;
  byId('permissions-begin').textContent = l('Начать с голосом', 'Почати з голосом', 'Start with voice');
  byId('permissions-text-only').textContent = l('Только текст', 'Лише текст', 'Text only');
  byId('permission-voice-label').textContent = l('Распознавание голосовых', 'Розпізнавання голосових', 'Voice message recognition');
  byId('permission-voice').checked = state.voice_processing.granted;
  byId('permission-chat').textContent = l('Приостановить занятия', 'Призупинити заняття', 'Pause practice');
}
async function update(command) {
  if (busy || command && needsRefresh) return;
  busy = true;
  const requestEpoch = ++epoch;
  actions.inert = true;
  status.textContent = command ? '' : l('Загрузка…', 'Завантаження…', 'Loading…');
  try {
    const result = await requestPermissions(telegram?.initData, {command, language:language()});
    if (requestEpoch !== epoch) return;
    state = result;
    needsRefresh = false;
    declined = Boolean(command && command.purpose === 'text_practice' && ['refuse', 'withdraw'].includes(command.action));
    status.textContent = state.enforced ? '' : l('Управление данными доступно через чат с ботом.', 'Керування даними доступне в чаті з ботом.', 'Manage your data in the bot chat.');
    if (declined) status.textContent = command.action === 'refuse'
      ? l('Занятия не включены. Твой выбор сохранён.', 'Заняття не ввімкнено. Твій вибір збережено.', 'Practice is off. Your choice is saved.')
      : l('Занятия приостановлены. Выбор сохранён. История остаётся.', 'Заняття призупинено. Вибір збережено. Історія залишається.', 'Practice is paused. Your choice is saved. Your history is kept.');
  } catch (error) {
    if (requestEpoch !== epoch) return;
    if (error.message === 'conflict') {
      needsRefresh = true;
      try {
        state = await requestPermissions(telegram?.initData, {language: language()});
        if (requestEpoch !== epoch) return;
        needsRefresh = false;
        declined = false;
        status.textContent = l('Разрешения изменились. Показано актуальное состояние — выбери действие ещё раз.', 'Дозволи змінилися. Показано актуальний стан — вибери дію ще раз.', 'Permissions changed. The current state is shown — choose your action again.');
      } catch {
        status.textContent = l('Не удалось обновить разрешения. Обнови состояние перед повтором.', 'Не вдалося оновити дозволи. Онови стан перед повтором.', 'Could not refresh permissions. Refresh the state before trying again.');
      }
      return;
    }
    status.textContent = error.message === 'unauthorized'
      ? l('Открой эту страницу из Telegram.', 'Відкрий цю сторінку з Telegram.', 'Open this page from Telegram.')
      : l('Не удалось сохранить выбор. Попробуй ещё раз.', 'Не вдалося зберегти вибір. Спробуй ще раз.', 'Could not save your choice. Try again.');
    // Keep the confirmed choice visible when a save fails.
    if (!command) needsRefresh = true;
  } finally {
    if (requestEpoch === epoch) {
      busy = false;
      actions.inert = false;
      render();
      if (command && !status.hidden) status.scrollIntoView({ block: 'nearest' });
    }
  }
}
function choose(purpose, action) {
  if (state?.enforced && !busy) void update(permissionCommand({...state, language:language()}, purpose, action));
}
function begin(voice) {
  if (state?.enforced && !busy) void update(practiceCommand({...state, language:language()}, voice));
}
byId('permission-chat').addEventListener('click', () => choose('text_practice', 'withdraw'));
byId('permission-voice').addEventListener('change', () => choose('voice_processing', state.voice_processing.granted ? 'withdraw' : 'grant'));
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

byId('data-contact-copy').addEventListener('click', async () => {
  const email = byId('data-contact-email');
  try {
    await navigator.clipboard.writeText(email.textContent);
    byId('data-contact-status').textContent = l('Адрес скопирован.', 'Адресу скопійовано.', 'Email address copied.');
  } catch {
    const selection = window.getSelection();
    const range = document.createRange(); range.selectNodeContents(email);
    selection.removeAllRanges(); selection.addRange(range); email.focus();
    byId('data-contact-status').textContent = l('Выделен адрес. Скопируй его через меню устройства.', 'Адресу виділено. Скопіюй її через меню пристрою.', 'Email selected. Copy it using your device menu.');
  }
});
