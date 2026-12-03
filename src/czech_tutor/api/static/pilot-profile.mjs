import { pilotRequest } from './pilot-client.mjs';
import { onLanguageChange, t } from './localization.mjs';

export function initializePilotProfile({ telegram, demo = false }) {
  const byId = id => document.getElementById(id);
  const request = (path, method, body) => pilotRequest(path, telegram?.initData, { method, body });
  const loaded = new Set();
  const busy = new Set();
  let reminders;
  let summary;
  let finishId;
  let ratingValue;
  let renderedSessionId;
  const setStatus = (section, message, error = false) => {
    const element = byId(`pilot-${section}-status`);
    element.textContent = t(message);
    element.classList.toggle('is-error', error);
  };
  const failure = (section, error) => setStatus(section, error.code === 'unauthorized'
    ? 'Открой мини-приложение заново из Telegram.'
    : 'Не удалось подтвердить действие. Попробуй ещё раз.', true);
  async function perform(section, action) {
    if (busy.has(section)) return;
    busy.add(section);
    const controls = [...byId(`pilot-${section}`).querySelectorAll('button,input,select,textarea')];
    const previous = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    setStatus(section, 'Загружаем…');
    try { await action(); }
    catch (error) { failure(section, error); }
    finally {
      busy.delete(section);
      controls.forEach((control, index) => { control.disabled = previous[index]; });
      if (section === 'reminders') renderReminderAvailability();
    }
  }
  function renderReminderAvailability() {
    if (!reminders) return;
    const available = reminders.available !== false;
    byId('pilot-reminders-unavailable').hidden = available;
    for (const control of byId('pilot-reminders-form').elements) control.disabled = !available;
    byId('pilot-reminders-pause').hidden = !reminders.enabled || !available;
    byId('pilot-reminders-pause').disabled = !available;
  }
  function renderReminders() {
    const form = byId('pilot-reminders-form');
    form.elements.enabled.checked = reminders.enabled;
    form.elements.time.value = reminders.time;
    const zones = form.elements.timezone;
    if (![...zones.options].some(option => option.value === reminders.timezone)) {
      zones.add(new Option(reminders.timezone, reminders.timezone));
    }
    zones.value = reminders.timezone;
    for (const input of form.querySelectorAll('input[name="day"]')) input.checked = reminders.days.includes(Number(input.value));
    renderReminderAvailability();
    if (reminders.snoozed_until) {
      const date = new Intl.DateTimeFormat(document.documentElement.lang === 'uk' ? 'uk-UA' : 'ru-RU', {
        dateStyle: 'medium', timeZone: reminders.timezone,
      }).format(new Date(reminders.snoozed_until));
      byId('pilot-reminders-status').textContent = t('Напоминания на паузе до {date}.', { date });
    }
  }
  function renderSummary() {
    if (!summary) return;
    if (renderedSessionId !== summary.session_id) {
      byId('pilot-rating-form').reset();
      renderedSessionId = summary.session_id;
    }
    byId('pilot-summary-count').textContent = summary.exchange_count
      ? t('Твоих реплик в занятии: {count}.', { count: summary.exchange_count })
      : t('Пока нет доставленных ответов для итогов. Сначала немного пообщайся с ботом.');
    const list = byId('pilot-summary-evidence');
    list.replaceChildren();
    for (const item of summary.repeated_phrases || []) {
      const row = document.createElement('li');
      row.textContent = t('После исправления использовано в более поздней реплике: «{phrase}».', { phrase: item.phrase });
      list.append(row);
    }
    byId('pilot-summary-note').hidden = !summary.exchange_count;
    byId('pilot-summary-note').textContent = t(summary.repeated_phrases?.length
      ? 'В следующий раз попробуй использовать это выражение без подсказки.'
      : 'В следующий раз можно продолжить эту тему или выбрать новую.');
    const excerpt = byId('pilot-summary-excerpt');
    excerpt.hidden = !summary.last_user_excerpt;
    excerpt.textContent = summary.last_user_excerpt || '';
    byId('pilot-resume').hidden = !summary.can_resume;
    byId('pilot-finish').hidden = !summary.exchange_count || Boolean(summary.finished_at);
    byId('pilot-rating').hidden = !summary.rating_requested || Boolean(summary.rating) || !summary.session_id;
  }
  const samples = {
    goal: { goal: 'general' },
    reminders: { enabled: false, days: [0, 2, 4], time: '19:00', timezone: 'Europe/Prague', available: true, snoozed_until: null },
    summary: { session_id: null, exchange_count: 4, repeated_phrases: [], last_user_excerpt: 'Chtěl bych si ujasnit podmínky nové práce.', can_resume: true, rating_requested: false },
  };
  async function load(section) {
    await perform(section, async () => {
      const data = demo ? structuredClone(samples[section]) : await request(`/${section}`);
      if (section === 'goal') byId('pilot-goal-select').value = data.goal;
      if (section === 'reminders') { reminders = data; renderReminders(); }
      if (section === 'summary') { summary = data; renderSummary(); }
      if (section !== 'summary') byId(`pilot-${section}-form`).hidden = false;
      byId(`pilot-${section}-retry`).hidden = section !== 'summary'
        && !(section === 'reminders' && reminders.available === false);
      loaded.add(section);
      if (!reminders?.snoozed_until || section !== 'reminders') setStatus(section, '');
    });
  }
  for (const section of ['goal', 'reminders', 'summary']) {
    byId(`pilot-${section}`).addEventListener('toggle', () => {
      if (byId(`pilot-${section}`).open && !loaded.has(section)) void load(section);
    });
    byId(`pilot-${section}-retry`).addEventListener('click', () => load(section));
  }
  byId('pilot-goal-form').addEventListener('submit', event => {
    event.preventDefault();
    void perform('goal', async () => {
      const goal = byId('pilot-goal-select').value;
      if (!demo) await request('/goal', 'PATCH', { goal });
      setStatus('goal', demo ? 'В демо настройки не сохраняются.' : 'Цель сохранена.');
    });
  });
  byId('pilot-reminders-form').addEventListener('submit', event => {
    event.preventDefault();
    if (!reminders || reminders.available === false) return;
    const form = event.currentTarget;
    const value = {
      enabled: form.elements.enabled.checked,
      days: [...form.querySelectorAll('input[name="day"]:checked')].map(input => Number(input.value)),
      time: form.elements.time.value, timezone: form.elements.timezone.value,
    };
    if (value.enabled && !value.days.length) { setStatus('reminders', 'Выбери хотя бы один день.', true); return; }
    const patch = Object.fromEntries(Object.entries(value).filter(([key, next]) => JSON.stringify(next) !== JSON.stringify(reminders[key])));
    if (!Object.keys(patch).length) { setStatus('reminders', 'Изменений нет.'); return; }
    void perform('reminders', async () => {
      reminders = demo ? { ...reminders, ...patch } : await request('/reminders', 'PATCH', patch);
      renderReminders();
      setStatus('reminders', demo ? 'В демо настройки не сохраняются.' : 'Настройки напоминаний сохранены.');
    });
  });
  byId('pilot-reminders-pause').addEventListener('click', () => {
    void perform('reminders', async () => {
      reminders = demo ? { ...reminders, snoozed_until: new Date(Date.now() + 7 * 86400000).toISOString() }
        : await request('/reminders/snooze', 'POST', { days: 7 });
      renderReminders();
    });
  });
  byId('pilot-finish').addEventListener('click', () => {
    finishId ||= crypto.randomUUID();
    void perform('summary', async () => {
      summary = demo ? { ...summary, session_id: 1, finished_at: new Date().toISOString(), rating_requested: true }
        : await request('/finish', 'POST', { request_id: finishId });
      finishId = null;
      renderSummary(); setStatus('summary', demo ? 'В демо занятие не сохраняется.' : 'Итоги сохранены. Можно вернуться к разговору в любое время.');
    });
  });
  byId('pilot-rating-form').addEventListener('submit', event => {
    event.preventDefault();
    if (!summary?.session_id) return;
    const form = event.currentTarget;
    ratingValue = { session_id: summary.session_id, value: form.elements.value.value, comment: form.elements.comment.value.trim() };
    void perform('summary', async () => {
      if (!demo) await request('/rating', 'POST', ratingValue);
      summary.rating = ratingValue.value;
      renderSummary(); setStatus('summary', demo ? 'В демо отзыв не отправлен.' : 'Спасибо за обратную связь!');
    });
  });
  byId('pilot-resume').addEventListener('click', () => telegram?.close());
  const stop = onLanguageChange(() => { renderSummary(); });
  return () => stop();
}
