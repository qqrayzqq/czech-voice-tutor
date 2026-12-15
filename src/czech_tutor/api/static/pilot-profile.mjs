import { setButtonWaiting } from './button-waiting.mjs';
import { createQuoteDisclosure } from './recap-quotes.mjs';
import { initializeChoice, minuteOptions } from './custom-choice.mjs';
import { practiceEntry } from './practice-entry.mjs';
import { bindExplicitDisclosure, createVisibleEventTracker, pilotRequest } from './pilot-client.mjs';
import { startPractice, newPracticeRequestId, practiceErrorMessage } from './practice-client.mjs';
import { getLanguage, onLanguageChange, t } from './localization.mjs';
import { reminderPermissionPatch } from './reminder-permission.mjs';

const l = (ru, uk, en) => ({ ru, uk, en })[getLanguage()] || ru;

export function recapEvidenceCount(count, language = getLanguage()) {
  const value = Number.isSafeInteger(count) && count > 0 ? count : 1;
  if (language === 'en') return value === 1 ? 'Practised in one message' : 'Practised in ' + value + ' messages';
  const singular = value % 10 === 1 && value % 100 !== 11;
  if (language === 'uk') return value === 1 ? 'Розібрали в одній репліці'
    : 'Розібрали в ' + value + (singular ? ' репліці' : ' репліках');
  return value === 1 ? 'Разобрали в одной реплике'
    : 'Разобрали в ' + value + (singular ? ' реплике' : ' репликах');
}

export function canFinishCurrent(summary = {}) {
  return summary.can_finish_current === true
    || (!summary.finished_at && summary.recap_status === 'not_requested' && summary.exchange_count >= 3);
}

export function recapState(summary = {}) {
  const known = ['not_requested', 'generating', 'ready', 'unavailable', 'too_short'];
  const status = known.includes(summary.recap_status) ? summary.recap_status : 'not_requested';
  const content = [...(summary.recap_topics || []), ...(summary.recap_successes || []), ...(summary.recap_phrases || []), ...(summary.progress_observations || [])];
  return status === 'ready' && !content.some(item => item.text?.trim() || item.phrase_cs?.trim())
    ? 'unavailable' : status;
}

function shortRecapText(value, limit = 140) {
  const text = typeof value === 'string' ? value.trim().replace(/\s+/g, ' ') : '';
  return text.length > limit ? `${text.slice(0, limit - 1).trimEnd()}…` : text;
}
const recapKey = value => String(value || '').trim().toLocaleLowerCase().replace(/\s+/g, ' ');

export function compactRecap(summary = {}, includeGenerated = true) {
  const observations = [];
  for (const observation of summary.progress_observations || []) {
    const matches = observation.kind === 'reuse' ? (summary.practice_points || []).filter(point => point.original && point.corrected
      && recapKey(observation.before).includes(recapKey(point.original)) && recapKey(observation.after).includes(recapKey(point.corrected))) : [];
    const item = matches.length === 1 ? { ...observation, original: observation.original || matches[0].original, corrected: observation.corrected || matches[0].corrected } : observation;
    const duplicate = item.kind === 'reuse' && observations.find(other => other.kind === 'reuse'
      && ((item.original && item.corrected && recapKey(item.original) === recapKey(other.original) && recapKey(item.corrected) === recapKey(other.corrected))
        || (item.after && recapKey(item.after) === recapKey(other.after))));
    if (duplicate) {
      duplicate.before_examples = [...new Set([...duplicate.before_examples, item.before].filter(Boolean))];
      duplicate.after_examples = [...new Set([...duplicate.after_examples, item.after].filter(Boolean))];
      duplicate.text_examples = [...new Set([...duplicate.text_examples, item.text].filter(Boolean))];
    } else observations.push({ ...item, before_examples: item.before ? [item.before] : [], after_examples: item.after ? [item.after] : [], text_examples: item.text ? [item.text] : [] });
  }
  const allReview = [];
  for (const item of summary.review_focus?.length ? summary.review_focus : summary.practice_points || []) {
    const previous = allReview.find(other => recapKey(other.original) === recapKey(item.original)
      && recapKey(other.corrected) === recapKey(item.corrected));
    const used = typeof item.used_later === 'boolean' ? item.used_later : observations.some(other => other.kind === 'reuse'
      && ((other.original && recapKey(other.original) === recapKey(item.original) && recapKey(other.corrected) === recapKey(item.corrected))
        || (item.corrected && recapKey(other.after).includes(recapKey(item.corrected)))));
    const sources = item.source_ids || (item.source_message_id ? [item.source_message_id] : []);
    if (previous) {
      previous.source_ids = [...new Set([...previous.source_ids, ...sources])];
      previous.occurrences = Math.max(previous.occurrences, item.occurrences || 1, previous.source_ids.length);
      previous.used_later ||= used;
    } else allReview.push({ ...item, source_ids: [...sources], occurrences: Math.max(item.occurrences || 1, sources.length), used_later: used });
  }
  const reuse = observations.find(item => item.kind === 'reuse' && item.text?.trim());
  const success = includeGenerated && summary.recap_successes?.find(item => item.text?.trim());
  const review = allReview.filter(point => !(point.used_later && reuse
    && recapKey(point.original) === recapKey(reuse.original) && recapKey(point.corrected) === recapKey(reuse.corrected)))
    .sort((a, b) => Number(a.used_later) - Number(b.used_later));
  return {
    topic: includeGenerated ? (summary.recap_topics || []).map(item => item.text?.trim()).filter(Boolean).join(' ') : '',
    topics: includeGenerated ? summary.recap_topics || [] : [],
    success: reuse ? { kind: 'reuse', text: shortRecapText(reuse.text), corrected: shortRecapText(reuse.corrected, 70) }
      : success ? { kind: 'success', text: shortRecapText(success.text) } : null,
    review: review.slice(0, 2), allReview, observations,
  };
}

export function resumePrompt(summary = {}) {
  const reply = typeof summary.resume_reply === 'string' ? summary.resume_reply.trim() : '';
  if (reply) return reply;
  return typeof summary.resume_question === 'string' ? summary.resume_question.trim() : '';
}

export function initializePilotProfile({ telegram, demo = false, generalFeedback } = {}) {
  const byId = id => document.getElementById(id);
  const quotes = createQuoteDisclosure(byId('pilot-summary'), { t });
  const request = (path, method, body) => pilotRequest(path, telegram?.initData, { method, body });
  const trackOpen = createVisibleEventTracker({ initData: telegram?.initData, demo });
  const loaded = new Set();
  const busy = new Set();
  let reminders, summary, finishId;
  const entry = practiceEntry(window.location.search);
  const recapDisclosure = byId('recap-disclosure');
  // Telegram also links to the latest recap without a session id. The tab itself uses #practice.
  const views = new URLSearchParams(window.location.search).getAll('view');
  const recapEntry = recapDisclosure && views.length === 1 && views[0] === 'practice';
  let stopRecapFocus = () => {};
  let recapInteracted = false;
  if (recapEntry) {
    recapDisclosure.classList.add('recap-entry');
    byId('panel-practice').classList.add('recap-direct-entry');
    // A recap deep link shows its target first, so later practice refreshes cannot move it.
    recapDisclosure.parentElement.prepend(recapDisclosure);
    recapDisclosure.open = true;
    byId('conversation-disclosure').open = false;
    const state = byId('pilot-summary-state');
    state.textContent = l('Готовим итог разговора…', 'Готуємо підсумок розмови…', 'Preparing your conversation recap…');
    state.classList.add('is-generating');
    // Follow asynchronous content inserted above the recap until the learner interacts.
    let active = true;
    let frame;
    const focusRecap = () => {
      if (!active || byId('panel-practice').hidden || !recapDisclosure.open) return;
      if (typeof window.requestAnimationFrame !== 'function') return;
      window.cancelAnimationFrame?.(frame);
      frame = window.requestAnimationFrame(() => {
        if (!active) return;
        const top = recapDisclosure.getBoundingClientRect?.().top;
        if (Number.isFinite(top) && Math.abs(top - 16) > 2)
          window.scrollBy?.({ top: top - 16, behavior: 'instant' });
      });
    };
    const observer = window.ResizeObserver ? new window.ResizeObserver(focusRecap) : null;
    observer?.observe(byId('panel-practice'));
    observer?.observe(recapDisclosure);
    const events = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
    const stop = (event) => {
      if (event) recapInteracted = true;
      active = false;
      observer?.disconnect();
      window.cancelAnimationFrame?.(frame);
      events.forEach(name => document.removeEventListener(name, stop, true));
    };
    events.forEach(name => document.addEventListener(name, stop, { capture: true, passive: true }));
    const timer = setTimeout(stop, 8000);
    stopRecapFocus = () => { clearTimeout(timer); stop(); };
    focusRecap();
  }
  const nextStepRequestIds = new Map();
  const blockedNextSteps = new Set();
  let summaryRequested = false;
  let hourChoice, minuteChoice, zoneChoice;
  let detailsKey;
  let pollVersion = 0;
  let pollTimer;
  let resolvePoll;
  const choices = () => [hourChoice, minuteChoice, zoneChoice].filter(Boolean);
  function reserveRecapLayout() {
    if (!recapEntry || !recapDisclosure.open) return;
    const panel = byId('panel-practice');
    const height = panel.getBoundingClientRect?.().height;
    if (!Number.isFinite(height) || height <= 0) return;
    const neighbor = recapInteracted ? [...panel.children].find(node => node !== recapDisclosure && node.getBoundingClientRect().bottom > 12 && node.getBoundingClientRect().top < innerHeight - 80) : null;
    const layout = { y: window.scrollY, documentHeight: document.documentElement.scrollHeight, height, neighbor, neighborTop: neighbor?.getBoundingClientRect().top };
    panel.style.minHeight = height + 'px';
    return layout;
  }
  function restoreRecapLayout(layout) {
    if (!layout) return;
    const lostHeight = layout.documentHeight - document.documentElement.scrollHeight;
    if (lostHeight > 0) {
      byId('panel-practice').style.minHeight = layout.height + lostHeight + 'px';
      // A synchronous height decrease may clamp scrollY before scroll anchoring runs.
      window.scrollTo(0, layout.y);
    }
    if (layout.neighbor?.isConnected) window.scrollBy(0, layout.neighbor.getBoundingClientRect().top - layout.neighborTop);
  }
  const setStatus = (section, message, error = false) => {
    const layout = section === 'summary' ? reserveRecapLayout() : null;
    const element = byId(`pilot-${section}-status`);
    if (error) { element.classList.remove('is-announcement'); if (section === 'summary') queueMicrotask(() => element.scrollIntoView({ block: 'nearest' })); }
    element.textContent = t(message);
    element.classList.toggle('is-error', error);
    restoreRecapLayout(layout);
  };
  function stopPolling() { pollVersion++; clearTimeout(pollTimer); resolvePoll?.(); resolvePoll = null; }
  function failure(section, error) {
    const layout = section === 'summary' ? reserveRecapLayout() : null;
    if (section === 'summary') {
      if (!summary) {
        byId('pilot-summary-state').textContent = '';
        byId('pilot-summary-state').classList.remove('is-generating');
        byId('pilot-summary-retry').hidden = false;
      }
      if (error.code === 'conflict') {
        entry.finishBody = null;
        entry.summaryPath = '/summary';
      }
      setStatus(section, error.code === 'trial_limit' ? l('Тестовый бюджет закончился. Сохранённые итоги доступны.', 'Тестовий бюджет закінчився. Збережені підсумки доступні.', 'The test budget is used up. Saved recaps are still available.') : error.code === 'unauthorized' ? 'Открой мини-приложение заново из Telegram.'
        : error.code === 'conflict' ? l('Разговор изменился. Закрой этот итог и открой свежий из чата.', 'Розмова змінилася. Закрий цей підсумок і відкрий новий із чату.', 'The conversation has changed. Close this recap and open the latest one from chat.')
        : 'Не удалось загрузить итоги. Попробуй обновить их или вернись в чат.', true);
      restoreRecapLayout(layout);
      return;
    }
    // A failed save retries the mutation; GET would discard the visible draft.
    const retrySave = reminderRetryAction === 'save';
    showReminderRetry(retrySave, !retrySave);
    if (reminderRetryAction === 'refresh') {
      setStatus(section, l('Не удалось обновить настройки. Повтори загрузку.', 'Не вдалося оновити налаштування. Повтори завантаження.', 'Could not refresh settings. Retry loading.'), true);
      return;
    }
    setStatus(section, error.code === 'unauthorized'
      ? 'Открой мини-приложение заново из Telegram. Твой выбор остался на экране.'
      : 'Не удалось подтвердить действие. Твой выбор сохранён на экране — попробуй ещё раз.', true);
  }
  async function perform(section, action, message = 'Загружаем…', trigger = null) {
    if (busy.has(section)) return;
    busy.add(section);
    choices().forEach(choice => choice.close());
    const controls = [...byId(`pilot-${section}`).querySelectorAll('button,input,select,textarea')];
    const previous = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    byId(`pilot-${section}`).setAttribute('aria-busy', 'true');
    const initialRecap = section === 'summary' && recapEntry && !summary && !trigger;
    if (initialRecap) { byId('pilot-summary-retry').hidden = true; byId('pilot-summary-instructions').hidden = true; }
    const restoreWaiting = trigger ? setButtonWaiting(trigger, t(message === 'Открываем разговор…' ? 'Начинаем…' : message)) : () => {};
    setStatus(section, initialRecap ? '' : message);
    byId(`pilot-${section}-status`).classList.toggle('is-announcement', Boolean(trigger));
    if (trigger) byId('pilot-summary-status').classList.remove('is-error');
    try { await action(); }
    catch (error) { failure(section, error); }
    finally {
      restoreWaiting();
      byId(`pilot-${section}-status`).classList.remove('is-announcement');
      busy.delete(section);
      byId(`pilot-${section}`).removeAttribute('aria-busy');
      controls.forEach((control, index) => { control.disabled = previous[index]; });
      if (section === 'reminders') {
        renderReminderAvailability();
        const status = byId('pilot-reminders-status');
        if (status.classList.contains('is-error')) status.scrollIntoView({ block: 'nearest' });
      }
      if (section === 'summary') renderNextStepAvailability();
    }
  }
  function timezoneOptions() {
    const items = [{ value: 'Europe/Prague', label: t('Прага') }, { value: 'Europe/Kyiv', label: t('Киев') }];
    if (reminders && !items.some(item => item.value === reminders.timezone)) items.push({ value: reminders.timezone, label: reminders.timezone });
    return items;
  }
  function ensureChoices() {
    if (hourChoice) return;
    const time = byId('pilot-reminders-form').elements.time;
    const updateTime = () => { time.value = `${hourChoice.value}:${minuteChoice.value}`; renderReminderAvailability(); queueReminderSave(); };
    hourChoice = initializeChoice(byId('pilot-hour-choice'), {
      options: Array.from({ length: 13 }, (_, index) => { const value = String(index + 8).padStart(2, '0'); return { value, label: value }; }),
      value: '19', onChange: hour => {
        minuteChoice.setOptions(minuteOptions(hour, minuteChoice.value));
        if (hour === '20' && minuteChoice.value > '30') minuteChoice.setValue('30');
        updateTime();
      },
    });
    minuteChoice = initializeChoice(byId('pilot-minute-choice'), { options: minuteOptions('19'), value: '00', onChange: updateTime });
    zoneChoice = initializeChoice(byId('pilot-timezone-choice'), { options: timezoneOptions(), value: 'Europe/Prague', onChange: () => { renderReminderAvailability(); queueReminderSave(); } });
  }
  function reminderValue() {
    const form = byId('pilot-reminders-form');
    return { enabled: form.elements.enabled.checked,
      days: [...form.querySelectorAll('input[name="day"]:checked')].map(input => Number(input.value)),
      time: form.elements.time.value, timezone: form.elements.timezone.value };
  }
  function reminderPatch() {
    return reminderPermissionPatch(reminders, reminderValue());
  }
  let reminderSaveTimer;
  let reminderRetryAction;
  function showReminderRetry(save, reload) {
    const form = byId('pilot-reminders-form');
    const submit = form.querySelector('.reminder-save-fallback');
    const retry = byId('pilot-reminders-retry');
    const status = byId('pilot-reminders-status');
    submit.hidden = !save;
    retry.hidden = !reload;
    if (save) {
      const anchor = form.elements.enabled.checked !== reminders.enabled
        ? form.querySelector('.pilot-switch-row') : byId('pilot-reminders-options');
      anchor.after(status, submit);
    } else {
      retry.parentElement.after(status);
    }
  }

  // Keep only fields edited locally. Unrelated changes from another session win.
  async function refreshReminderDraft() {
    reminderRetryAction = 'refresh';
    const patch = reminderPatch();
    const fresh = await request('/reminders');
    const draft = { ...fresh };
    for (const key of ['enabled', 'days', 'time', 'timezone']) {
      if (key in patch) draft[key] = patch[key];
    }
    reminders = fresh;
    renderReminders(draft);
    const changed = Object.keys(reminderPatch()).length > 0;
    reminderRetryAction = fresh.available === false ? 'refresh' : changed ? 'save' : null;
    showReminderRetry(reminderRetryAction === 'save', reminderRetryAction === 'refresh');
    if (fresh.available === false) {
      setStatus('reminders', l('Выбор не сохранён.', 'Вибір не збережено.', 'Selection not saved.'), true);
    } else {
      setStatus('reminders', changed
        ? l('Настройки изменились. Проверь выбор и сохрани ещё раз.', 'Налаштування змінилися. Перевір вибір і збережи ще раз.', 'Settings changed. Review your selection and save again.')
        : t('Настройки напоминаний сохранены.'), changed);
    }
  }
  function queueReminderSave() {
    clearTimeout(reminderSaveTimer);
    if (reminderRetryAction === 'save') {
      if (!Object.keys(reminderPatch()).length) {
        reminderRetryAction = null;
        showReminderRetry(false, false);
      }
      return;
    }
    reminderSaveTimer = setTimeout(saveReminderChanges, 450);
  }
  function renderReminderAvailability() {
    if (!reminders) return;
    const form = byId('pilot-reminders-form');
    const available = reminders.available !== false && reminderRetryAction !== 'refresh';
    byId('pilot-reminders-unavailable').hidden = reminders.available !== false;
    for (const control of form.elements) control.disabled = !available || busy.has('reminders');
    byId('pilot-reminders-options').hidden = !form.elements.enabled.checked;
    const changed = Object.keys(reminderPatch()).length > 0;
    form.querySelector('button[type="submit"]').disabled = !available || busy.has('reminders') || !changed;
    byId('pilot-reminders-pause').hidden = !reminders.enabled || !available;
    byId('pilot-reminders-pause').disabled = !available || busy.has('reminders') || changed;
  }
  function renderReminders(value = reminders) {
    ensureChoices();
    const form = byId('pilot-reminders-form');
    form.elements.enabled.checked = value.enabled;
    form.elements.time.value = value.time;
    const [hour, minute] = value.time.split(':');
    hourChoice.setValue(hour);
    minuteChoice.setOptions(minuteOptions(hour, minute));
    minuteChoice.setValue(minute);
    zoneChoice.setOptions(timezoneOptions());
    zoneChoice.setValue(value.timezone);
    for (const input of form.querySelectorAll('input[name="day"]')) input.checked = value.days.includes(Number(input.value));
    const notice = byId('pilot-reminders-permission-notice');
    if (notice) notice.hidden = true;
    const fallback = byId('reminder-fallback');
    if (fallback) fallback.hidden = true;
    renderReminderAvailability();
  }
  function pauseStatus() {
    if (!reminders?.snoozed_until) return '';
    const date = new Intl.DateTimeFormat({ ru: 'ru-RU', uk: 'uk-UA', en: 'en-GB' }[document.documentElement.lang], {
      dateStyle: 'medium', timeZone: reminders.timezone,
    }).format(new Date(reminders.snoozed_until));
    // The translated sentence already supplies the period after «г.» or «р.».
    return t('Напоминания на паузе до {date}.', { date: date.replace(/\.$/, '') });
  }
  function addText(parent, tag, text, className = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    parent.append(node);
    return node;
  }
  function recapSection(content, title) {
    const node = document.createElement('section'); node.className = 'recap-section';
    addText(node, 'h3', t(title)); content.append(node); return node;
  }
  function renderRecapSections(includeGenerated = true) {
    const content = byId('pilot-summary-content');
    content.replaceChildren();
    const compact = compactRecap(summary, includeGenerated);
    if (compact.topic) addText(recapSection(content, 'Тема'), 'p', compact.topic, 'recap-topic');
    if (compact.success) {
      const block = recapSection(content, 'Получилось');
      addText(block, 'p', compact.success?.kind === 'reuse'
        ? compact.success.corrected ? t('После исправления получилось использовать «{phrase}» в новой реплике.', { phrase: compact.success.corrected }) : compact.success.text
        : compact.success.text, 'recap-success');
    }
    if (compact.review.length) {
      const block = recapSection(content, 'Повторить');
      for (const point of compact.review) {
        const row = document.createElement('div'); row.className = 'recap-review';
        if (point.used_later) addText(row, 'span', t('Вернуться к правилу'), 'recap-evidence-label');
        const pair = addText(row, 'p', '', 'recap-review-pair'); pair.lang = 'cs';
        if (!point.used_later) {
          addText(pair, 'del', shortRecapText(point.original, 70));
          addText(pair, 'span', ' → ');
        }
        addText(pair, 'strong', shortRecapText(point.corrected, 70));
        addText(row, 'span', recapEvidenceCount(point.occurrences), 'recap-evidence-label');
        block.append(row);
      }
    }
    if (summary.recap_next_step) {
      const block = recapSection(content, 'Следующий шаг');
      if (!includeGenerated) block.classList.add('recap-fallback');
      addText(block, 'p', shortRecapText(summary.recap_next_step, 180));
    }
    content.hidden = !content.childElementCount;
    renderRecapDetails(compact, includeGenerated);
  }
  function quoteToggle(group, key) {
    group.dataset.quoteDisclosure = '';
    group.dataset.quoteKey = key;
    const button = addText(group, 'button', t('Показать полностью'));
    button.type = 'button'; button.dataset.quoteToggle = ''; button.hidden = true;
  }
  function renderRecapDetails(compact, includeGenerated) {
    const parent = byId('pilot-summary-points');
    const key = JSON.stringify([summary.session_id, summary.source_message_ids || []]);
    const wasOpen = key === detailsKey && parent.querySelector('details')?.open;
    parent.replaceChildren();
    const details = document.createElement('details');
    const sessionId = summary.session_id;
    details.open = Boolean(wasOpen);
    detailsKey = key;
    details.className = 'recap-examples';
    const detailsTitle = addText(details, 'summary', '');
    addText(detailsTitle, 'span', t('Примеры и подробности'));
    const examplesBody = addText(details, 'div', '', 'recap-examples-body');
    bindExplicitDisclosure(details, () => {
      if (!parent.hidden && !byId('panel-practice').hidden) {
        void trackOpen('summary_details_opened', { session_id: sessionId });
      }
    });
    const hasGenerated = includeGenerated && (compact.topics.length || summary.recap_successes?.length || summary.recap_phrases?.length);
    parent.hidden = !(hasGenerated || compact.observations.length || compact.allReview.length || summary.practice_points?.length || summary.recap_next_step);
    if (parent.hidden) return;
    const reuse = compact.observations.filter(item => item.kind === 'reuse');
    const successes = includeGenerated ? summary.recap_successes || [] : [];
    if (reuse.length || successes.length) {
      const block = recapSection(examplesBody, 'Что получилось');
      for (const item of reuse) {
        const row = addText(block, 'div', '', 'recap-progress');
        for (const text of item.text_examples) addText(row, 'p', text);
        for (const before of item.before_examples) {
          addText(row, 'span', t('Раньше'), 'recap-evidence-label');
          const quote = addText(row, 'blockquote', before);
          quote.lang = 'cs'; quote.dataset.quoteText = '';
        }
        for (const after of item.after_examples) {
          addText(row, 'span', t('В новой реплике'), 'recap-evidence-label');
          const quote = addText(row, 'blockquote', after);
          quote.lang = 'cs'; quote.dataset.quoteText = '';
        }
        quoteToggle(row, `reuse:${JSON.stringify([item.before_examples, item.after_examples])}`);
      }
      for (const item of successes) {
        if (compact.success?.text !== item.text) addText(block, 'p', item.text);
        if (item.quote_cs) {
          const group = addText(block, 'div', '');
          const quote = addText(group, 'blockquote', item.quote_cs);
          quote.lang = 'cs'; quote.dataset.quoteText = '';
          quoteToggle(group, `success:${item.quote_cs}`);
        }
      }
    }
    if (compact.allReview.length || summary.practice_points?.length) {
      const block = recapSection(examplesBody, 'Что можно повторить');
      const points = [...compact.allReview];
      for (const point of summary.practice_points || []) {
        if (!points.some(item => item.original === point.original && item.corrected === point.corrected && item.explanation === point.explanation)) points.push(point);
      }
      for (const point of points) {
        const row = addText(block, 'div', '', 'recap-practice-point');
        const before = addText(row, 'p', point.original, 'recap-before');
        before.lang = 'cs'; before.dataset.quoteText = '';
        const after = addText(row, 'p', point.corrected, 'recap-after');
        after.lang = 'cs'; after.dataset.quoteText = '';
        if (point.explanation) addText(row, 'p', point.explanation, 'pilot-note');
        quoteToggle(row, `review:${JSON.stringify([point.original, point.corrected])}`);
      }
    }
    if (includeGenerated && summary.recap_phrases?.length) {
      const block = recapSection(examplesBody, 'Выражения из разговора');
      for (const item of summary.recap_phrases) {
        const row = addText(block, 'div', '', 'recap-phrase');
        addText(row, 'strong', item.phrase_cs).lang = 'cs';
        if (item.meaning) addText(row, 'span', item.meaning);
      }
    }

    for (const item of compact.observations.filter(item => item.kind !== 'reuse')) addText(examplesBody, 'p', item.text, 'pilot-note recap-participation');
    if (includeGenerated && summary.recap_partial) addText(examplesBody, 'p',
      l('Только последняя часть разговора.', 'Лише остання частина розмови.', 'Only the latest part of the conversation.'), 'pilot-note');
    parent.hidden = !examplesBody.childElementCount;
    parent.append(details);
  }
  function renderSummary() {
    if (!summary) return;
    const layout = reserveRecapLayout();
    const state = recapState(summary);
    byId('pilot-summary-title').textContent = t(summary.recap_partial
      ? 'Итог последней части разговора' : 'Итоги разговора');
    const empty = !summary.exchange_count;
    const messages = {
      not_requested: empty && resumePrompt(summary) ? 'Ответь на этот вопрос в чате. Итог можно подвести после нескольких реплик.'
        : empty ? 'Начни разговор, а потом вернись за итогом: что обсудили, какие фразы пригодились и что повторить.'
        : 'Разговор можно продолжить или подвести итоги сейчас. Итог появится только по твоему запросу.',
      generating: 'Собираем итоги разговора…',
      ready: '', unavailable: summary.practice_points?.length
        ? l('Не удалось собрать полный итог. Сохранённые исправления доступны ниже.', 'Не вдалося зібрати повний підсумок. Збережені виправлення доступні нижче.', 'The full recap could not be created. Your saved corrections are below.')
        : l('Не удалось собрать итог этого разговора.', 'Не вдалося зібрати підсумок цієї розмови.', 'The recap could not be created.'),
      too_short: 'Пока мало материала для подробного итога. Продолжи разговор — вернёмся к итогам после нескольких реплик.',
    };
    const status = byId('pilot-summary-state');
    status.classList.toggle('is-generating', state === 'generating');
    if (state === 'generating') {
      const title = document.createElement('strong');
      title.textContent = t(messages[state]);
      status.replaceChildren(title, ' ' + t('Можно остаться здесь или вернуться в чат.'));
    } else {
      status.textContent = t(messages[state]);
    }
    byId('pilot-summary-content').hidden = state !== 'ready';
    const savedLanguage = byId('pilot-recap-language');
    savedLanguage.hidden = state !== 'ready' || !['ru', 'uk', 'en'].includes(summary.recap_language)
      || summary.recap_language === document.documentElement.lang;
    savedLanguage.textContent = t({ ru: 'Итог сохранён на русском.', uk: 'Итог сохранён на украинском.', en: 'Итог сохранён на английском.' }[summary.recap_language] || 'Итог сохранён на русском.');
    if (['ready', 'too_short', 'unavailable'].includes(state)) renderRecapSections(state === 'ready');
    else {
      byId('pilot-summary-content').replaceChildren();
      byId('pilot-summary-content').hidden = true;
      byId('pilot-summary-points').replaceChildren();
      byId('pilot-summary-points').hidden = true;
    }
    byId('pilot-summary-note').hidden = true;
    byId('pilot-resume').hidden = !summary.can_resume;
    byId('pilot-summary-instructions').hidden = true;
    const resume = byId('pilot-resume');
    resume.classList.toggle('pilot-primary', !summary.finished_at);
    (summary.finished_at ? byId('pilot-summary-actions') : byId('pilot-resume-actions')).append(resume);
    const prompt = summary.can_resume && !summary.finished_at ? resumePrompt(summary) : '';
    byId('pilot-resume-context').hidden = !prompt;
    byId('pilot-resume-prompt').textContent = prompt;
    byId('pilot-resume-context').dataset.quoteKey = `resume:${prompt}`;
    renderNextStepAvailability();
    byId('pilot-finish').hidden = !canFinishCurrent(summary) || state === 'generating';
    byId('pilot-finish').textContent = summary.finished_at
      ? l('Подвести итоги новых реплик', 'Підбити підсумки нових реплік', 'Recap new messages')
      : t('Подвести итоги');
    byId('pilot-summary-retry').hidden = state !== 'generating';
    byId('pilot-summary-retry').textContent = t('Обновить данные');
    quotes.refresh();
    recordVisibleSummary();
    restoreRecapLayout(layout);
  }
  function recordVisibleSummary() {
    if (!summary?.session_id || byId('panel-practice').hidden || (recapDisclosure && !recapDisclosure.open)) return;
    if (byId('pilot-summary-content').hidden && byId('pilot-summary-points').hidden) return;
    void trackOpen('summary_opened', { session_id: summary.session_id });
  }
  function renderNextStepAvailability() {
    const button = byId('pilot-next-step');
    const usable = recapState(summary) === 'ready'
      || (recapState(summary) === 'unavailable' && (summary.review_focus?.length || summary.practice_points?.length));
    button.hidden = !(summary?.finished_at && usable && summary.recap_next_step?.trim());
    button.disabled = busy.has('summary') || blockedNextSteps.has(summary?.session_id);
    if (!button.hasAttribute('data-waiting')) button.textContent = l('Попробовать в разговоре', 'Спробувати в розмові', 'Try it in conversation');
  }
  const samples = {
    reminders: { enabled: false, days: [0, 2, 4], time: '19:00', timezone: 'Europe/Prague', available: true, snoozed_until: null },
    summary: { session_id: null, exchange_count: 4, recap_status: 'not_requested', can_resume: true, resume_question: 'Co bys chtěl v nové práci dělat?', rating_requested: false, practice_points: [] },
  };
  async function load(section, trigger = null) {
    if (section === 'summary') stopPolling();
    await perform(section, async () => {
      const finishing = section === 'summary' && entry.finishBody && !demo;
      const path = section === 'summary' ? entry.summaryPath : `/${section}`;
      let data;
      if (finishing) {
        try {
          data = await request('/finish', 'POST', entry.finishBody);
        } catch (error) {
          if (error.code !== 'conflict') throw error;
          // A newer reply invalidates an invitation. Only read until the learner
          // explicitly chooses to finish the current conversation.
          entry.finishBody = null;
          data = await request('/summary');
        }
      } else {
        data = demo ? structuredClone(samples[section]) : await request(path);
      }
      if (finishing) {
        entry.finishBody = null;
        if (data.session_id) entry.summaryPath = `/summary?session_id=${data.session_id}`;
        generalFeedback?.offer(data.general_feedback_requested === true);
      }
      if (section === 'reminders') { reminders = data; renderReminders(); }
      if (section === 'summary') {
        summary = data; renderSummary();
        if (recapState(summary) === 'generating' && summary.session_id) void pollRecap(summary.session_id);
      }
      if (section !== 'summary') byId(`pilot-${section}-form`).hidden = false;
      if (section !== 'summary') byId(`pilot-${section}-retry`).hidden = !(section === 'reminders' && reminders.available === false);
      loaded.add(section);
      setStatus(section, section === 'reminders' ? pauseStatus() : '');
    }, 'Загружаем…', trigger);
  }
  for (const section of ['reminders']) {
    byId(`pilot-${section}`).addEventListener('toggle', () => {
      if (byId(`pilot-${section}`).open && !loaded.has(section)) void load(section);
      if (section === 'reminders' && !byId('pilot-reminders').open) choices().forEach(choice => choice.close());
    });
    byId(`pilot-${section}-retry`).addEventListener('click', () => {
      if (reminderRetryAction === 'refresh') void perform('reminders', refreshReminderDraft);
      else if (reminderRetryAction === 'pause') byId('pilot-reminders-pause').click();
      else if (reminders?.available !== false && reminders && Object.keys(reminderPatch()).length) saveReminderChanges();
      else void load(section);
    });
    if (byId(`pilot-${section}`).open) void load(section);
  }
  byId('pilot-summary-retry').addEventListener('click', event => load('summary', event.currentTarget));
  const loadVisibleSummary = () => {
    recordVisibleSummary();
    if (!byId('panel-practice').hidden && !summaryRequested) { summaryRequested = true; void load('summary'); }
  };
  recapDisclosure?.addEventListener('toggle', recordVisibleSummary);
  document.addEventListener('click', loadVisibleSummary);
  window.addEventListener('hashchange', loadVisibleSummary);
  window.addEventListener('popstate', loadVisibleSummary);
  document.addEventListener('visibilitychange', recordVisibleSummary);
  loadVisibleSummary();
  byId('pilot-reminders-form').addEventListener('change', () => { setStatus('reminders', ''); renderReminderAvailability(); queueReminderSave(); });
  byId('pilot-reminders-form').addEventListener('submit', event => {
    event.preventDefault();
    clearTimeout(reminderSaveTimer);
    saveReminderChanges();
  });
  function saveReminderChanges() {
    if (!reminders || reminders.available === false || reminderRetryAction === 'refresh') return;
    const value = reminderValue();
    if (value.enabled && !value.days.length) { setStatus('reminders', 'Выбери хотя бы один день.', true); byId('pilot-reminders-form').querySelector('[name="day"]').focus(); return; }
    const patch = reminderPatch();
    if (!Object.keys(patch).length) return;
    reminderRetryAction = 'save';
    void perform('reminders', async () => {
      try {
        reminders = demo ? { ...reminders, ...patch } : await request('/reminders', 'PATCH', patch);
      } catch (error) {
        if (error.code !== 'conflict') throw error;
        await refreshReminderDraft();
        return;
      }
      reminderRetryAction = null;
      renderReminders();
      const fallback = byId('pilot-reminders-form').querySelector('.reminder-save-fallback');
      if (fallback) fallback.hidden = true;
      byId('pilot-reminders-retry').hidden = true;
      setStatus('reminders', demo ? 'В демо настройки не сохраняются.' : 'Настройки напоминаний сохранены.');
    }, 'Сохраняем…');
  }
  byId('pilot-reminders-pause').addEventListener('click', () => {
    reminderRetryAction = 'pause';
    void perform('reminders', async () => {
      reminders = demo ? { ...reminders, snoozed_until: new Date(Date.now() + 7 * 86400000).toISOString() }
        : await request('/reminders/snooze', 'POST', { days: 7 });
      reminderRetryAction = null;
      byId('pilot-reminders-retry').hidden = true;
      renderReminders(); setStatus('reminders', pauseStatus());
    }, 'Сохраняем…');
  });
  async function pollRecap(sessionId) {
    const version = ++pollVersion;
    for (let attempt = 0; attempt < 6; attempt++) {
      await new Promise(resolve => { resolvePoll = resolve; pollTimer = setTimeout(resolve, 2000); });
      if (version === pollVersion) resolvePoll = null;
      if (version !== pollVersion || document.hidden || summary?.session_id !== sessionId || busy.has('summary')) return;
      await perform('summary', async () => {
        const data = await request(`/summary?session_id=${sessionId}`);
        if (version !== pollVersion || summary?.session_id !== sessionId) return;
        summary = data; renderSummary(); setStatus('summary', '');
      });
      if (recapState(summary) !== 'generating') return;
    }
  }
  byId('pilot-finish').addEventListener('click', event => {
    if (busy.has('summary')) return;
    stopPolling(); finishId ||= crypto.randomUUID();
    void perform('summary', async () => {
      summary = demo ? { ...summary, session_id: 1, finished_at: new Date().toISOString(), recap_status: 'ready', recap_topics: [{ text: t('Разговор о работе'), source_ids: [] }], recap_successes: [], recap_phrases: [], recap_next_step: t('В следующий раз можно уточнить условия новой роли.'), general_feedback_requested: true }
        : await request('/finish', 'POST', { request_id: finishId });
      finishId = null;
      entry.finishBody = null;
      if (summary.session_id) entry.summaryPath = '/summary?session_id=' + summary.session_id;
      renderSummary(); setStatus('summary', '');
      generalFeedback?.offer(summary.general_feedback_requested === true);
      if (recapState(summary) === 'generating' && summary.session_id) void pollRecap(summary.session_id);
    }, 'Подводим итоги…', event.currentTarget);
  });
  byId('pilot-next-step').addEventListener('click', event => {
    if (busy.has('summary') || byId('pilot-next-step').hidden || blockedNextSteps.has(summary?.session_id)) return;
    const sessionId = summary.session_id;
    if (!nextStepRequestIds.has(sessionId)) nextStepRequestIds.set(sessionId, newPracticeRequestId());
    void perform('summary', async () => {
      if (demo) { setStatus('summary', 'В демо разговор не запускается.'); return; }
      try {
        await startPractice('next_step', nextStepRequestIds.get(sessionId), telegram?.initData, { sessionId });
      } catch (error) {
        if (error.retryAvailable === false) blockedNextSteps.add(sessionId);
        setStatus('summary', practiceErrorMessage(error), true);
        return;
      }
      setStatus('summary', 'Разговор открыт в чате.');
      telegram?.close();
    }, 'Открываем разговор…', event.currentTarget);
  });
  byId('pilot-resume').addEventListener('click', () => telegram?.close());
  window.addEventListener('pagehide', stopPolling);
  const stop = onLanguageChange(() => { if (zoneChoice) zoneChoice.setOptions(timezoneOptions()); renderSummary(); });
  return () => {
    stopRecapFocus(); clearTimeout(reminderSaveTimer); stop(); stopPolling(); quotes.destroy(); choices().forEach(choice => choice.destroy());
    recapDisclosure?.removeEventListener('toggle', recordVisibleSummary);
    document.removeEventListener('click', loadVisibleSummary);
    window.removeEventListener('hashchange', loadVisibleSummary);
    window.removeEventListener('popstate', loadVisibleSummary);
    window.removeEventListener('pagehide', stopPolling);
  };
}
