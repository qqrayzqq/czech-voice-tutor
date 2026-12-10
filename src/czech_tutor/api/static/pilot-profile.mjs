import { createQuoteDisclosure } from './recap-quotes.mjs';
import { initializeChoice, minuteOptions } from './custom-choice.mjs';
import { practiceEntry } from './practice-entry.mjs';
import { bindExplicitDisclosure, createVisibleEventTracker, pilotRequest } from './pilot-client.mjs';
import { startPractice, newPracticeRequestId, practiceErrorMessage } from './practice-client.mjs';
import { onLanguageChange, t } from './localization.mjs';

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
  const nextStepRequestIds = new Map();
  const blockedNextSteps = new Set();
  let summaryRequested = false;
  let hourChoice, minuteChoice, zoneChoice;
  let detailsKey;
  let pollVersion = 0;
  let pollTimer;
  let resolvePoll;
  const choices = () => [hourChoice, minuteChoice, zoneChoice].filter(Boolean);
  const setStatus = (section, message, error = false) => {
    const element = byId(`pilot-${section}-status`);
    element.textContent = t(message);
    element.classList.toggle('is-error', error);
  };
  function stopPolling() { pollVersion++; clearTimeout(pollTimer); resolvePoll?.(); resolvePoll = null; }
  function failure(section, error) {
      if (section === 'summary') {
      if (error.code === 'conflict') {
        entry.finishBody = null;
        entry.summaryPath = '/summary';
      }
      setStatus(section, error.code === 'unauthorized' ? 'Открой мини-приложение заново из Telegram.'
        : error.code === 'conflict' ? 'Разговор уже изменился. Обнови итоги и нажми «Подвести итоги» заново.'
        : 'Не удалось загрузить итоги. Попробуй обновить их или вернись в чат.', true);
      return;
    }
    setStatus(section, error.code === 'unauthorized'
      ? 'Открой мини-приложение заново из Telegram. Твой выбор остался на экране.'
      : 'Не удалось подтвердить действие. Твой выбор сохранён на экране — попробуй ещё раз.', true);
  }
  async function perform(section, action, message = 'Загружаем…') {
    if (busy.has(section)) return;
    busy.add(section);
    choices().forEach(choice => choice.close());
    const controls = [...byId(`pilot-${section}`).querySelectorAll('button,input,select,textarea')];
    const previous = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    byId(`pilot-${section}`).setAttribute('aria-busy', 'true');
    setStatus(section, message);
    try { await action(); }
    catch (error) { failure(section, error); }
    finally {
      busy.delete(section);
      byId(`pilot-${section}`).removeAttribute('aria-busy');
      controls.forEach((control, index) => { control.disabled = previous[index]; });
      if (section === 'reminders') renderReminderAvailability();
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
    const updateTime = () => { time.value = `${hourChoice.value}:${minuteChoice.value}`; renderReminderAvailability(); };
    hourChoice = initializeChoice(byId('pilot-hour-choice'), {
      options: Array.from({ length: 13 }, (_, index) => { const value = String(index + 8).padStart(2, '0'); return { value, label: value }; }),
      value: '19', onChange: hour => {
        minuteChoice.setOptions(minuteOptions(hour, minuteChoice.value));
        if (hour === '20' && minuteChoice.value > '30') minuteChoice.setValue('30');
        updateTime();
      },
    });
    minuteChoice = initializeChoice(byId('pilot-minute-choice'), { options: minuteOptions('19'), value: '00', onChange: updateTime });
    zoneChoice = initializeChoice(byId('pilot-timezone-choice'), { options: timezoneOptions(), value: 'Europe/Prague', onChange: () => renderReminderAvailability() });
  }
  function reminderValue() {
    const form = byId('pilot-reminders-form');
    return { enabled: form.elements.enabled.checked,
      days: [...form.querySelectorAll('input[name="day"]:checked')].map(input => Number(input.value)),
      time: form.elements.time.value, timezone: form.elements.timezone.value };
  }
  function reminderPatch() {
    return Object.fromEntries(Object.entries(reminderValue()).filter(([key, next]) => JSON.stringify(next) !== JSON.stringify(reminders?.[key])));
  }
  function renderReminderAvailability() {
    if (!reminders) return;
    const form = byId('pilot-reminders-form');
    const available = reminders.available !== false;
    byId('pilot-reminders-unavailable').hidden = available;
    for (const control of form.elements) control.disabled = !available || busy.has('reminders');
    byId('pilot-reminders-options').hidden = !form.elements.enabled.checked;
    form.querySelector('button[type="submit"]').disabled = !available || busy.has('reminders') || !Object.keys(reminderPatch()).length;
    byId('pilot-reminders-pause').hidden = !reminders.enabled || !available;
    byId('pilot-reminders-pause').disabled = !available || busy.has('reminders');
  }
  function renderReminders() {
    ensureChoices();
    const form = byId('pilot-reminders-form');
    form.elements.enabled.checked = reminders.enabled;
    form.elements.time.value = reminders.time;
    const [hour, minute] = reminders.time.split(':');
    hourChoice.setValue(hour);
    minuteChoice.setOptions(minuteOptions(hour, minute));
    minuteChoice.setValue(minute);
    zoneChoice.setOptions(timezoneOptions());
    zoneChoice.setValue(reminders.timezone);
    for (const input of form.querySelectorAll('input[name="day"]')) input.checked = reminders.days.includes(Number(input.value));
    renderReminderAvailability();
  }
  function pauseStatus() {
    if (!reminders?.snoozed_until) return '';
    const date = new Intl.DateTimeFormat({ ru: 'ru-RU', uk: 'uk-UA', en: 'en-GB' }[document.documentElement.lang], {
      dateStyle: 'medium', timeZone: reminders.timezone,
    }).format(new Date(reminders.snoozed_until));
    return t('Напоминания на паузе до {date}.', { date });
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
        addText(row, 'span', t('Разбирали в {count} репликах', { count: point.occurrences }), 'recap-evidence-label');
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
    addText(details, 'summary', t('Примеры и подробности'));
    bindExplicitDisclosure(details, () => {
      if (!parent.hidden && !byId('panel-practice').hidden) {
        void trackOpen('summary_details_opened', { session_id: sessionId });
      }
    });
    const hasGenerated = includeGenerated && (compact.topics.length || summary.recap_successes?.length || summary.recap_phrases?.length);
    parent.hidden = !(hasGenerated || compact.observations.length || compact.allReview.length || summary.practice_points?.length || summary.recap_next_step);
    if (parent.hidden) return;
    if (compact.topics.length) {
      const list = addText(recapSection(details, 'Что обсудили'), 'ul', '');
      for (const item of compact.topics) addText(list, 'li', item.text);
    }
    const reuse = compact.observations.filter(item => item.kind === 'reuse');
    const successes = includeGenerated ? summary.recap_successes || [] : [];
    if (reuse.length || successes.length) {
      const block = recapSection(details, 'Что получилось');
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
        addText(block, 'p', item.text);
        if (item.quote_cs) {
          const group = addText(block, 'div', '');
          const quote = addText(group, 'blockquote', item.quote_cs);
          quote.lang = 'cs'; quote.dataset.quoteText = '';
          quoteToggle(group, `success:${item.quote_cs}`);
        }
      }
    }
    if (compact.allReview.length || summary.practice_points?.length) {
      const block = recapSection(details, 'Что можно повторить');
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
      const block = recapSection(details, 'Выражения из разговора');
      for (const item of summary.recap_phrases) {
        const row = addText(block, 'div', '', 'recap-phrase');
        addText(row, 'strong', item.phrase_cs).lang = 'cs';
        if (item.meaning) addText(row, 'span', item.meaning);
      }
    }
    if (summary.recap_next_step) addText(recapSection(details, 'Следующий шаг'), 'p', summary.recap_next_step);
    for (const item of compact.observations.filter(item => item.kind !== 'reuse')) addText(details, 'p', item.text, 'pilot-note recap-participation');
    if (includeGenerated) addText(details, 'p', t(summary.recap_partial
      ? 'Этот итог охватывает последнюю часть разговора. Одного удачного употребления недостаточно, чтобы считать выражение выученным.'
      : 'Попробуй эти выражения в новой ситуации — следующий шаг поможет начать.'), 'pilot-note');
    parent.append(details);
  }
  function renderSummary() {
    if (!summary) return;
    const state = recapState(summary);
    byId('pilot-summary-title').textContent = t(summary.recap_partial
      ? 'Итог последней части разговора' : 'Итоги разговора');
    const empty = !summary.exchange_count;
    const messages = {
      not_requested: empty && resumePrompt(summary) ? 'Ответь на этот вопрос в чате. Итог можно подвести после нескольких реплик.'
        : empty ? 'Начни разговор, а потом вернись за итогом: что обсудили, какие фразы пригодились и что повторить.'
        : 'Разговор можно продолжить или подвести итоги сейчас. Итог появится только по твоему запросу.',
      generating: 'Собираем итоги разговора… Можно остаться здесь или вернуться в чат.',
      ready: '', unavailable: summary.practice_points?.length
        ? 'Полный итог этого разговора недоступен. Ниже остались сохранённые исправления. Продолжи разговор — подведём итоги новых реплик.'
        : 'Полный итог этого разговора недоступен. Продолжи разговор — подведём итоги новых реплик.',
      too_short: 'Пока мало материала для подробного итога. Продолжи разговор — вернёмся к итогам после нескольких реплик.',
    };
    byId('pilot-summary-state').textContent = t(messages[state]);
    byId('pilot-summary-state').classList.toggle('is-generating', state === 'generating');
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
    byId('pilot-summary-instructions').hidden = Boolean(summary.finished_at);
    const resume = byId('pilot-resume');
    resume.classList.toggle('pilot-primary', !summary.finished_at);
    (summary.finished_at ? byId('pilot-summary-actions') : byId('pilot-resume-actions')).append(resume);
    const prompt = summary.can_resume && !summary.finished_at ? resumePrompt(summary) : '';
    byId('pilot-resume-context').hidden = !prompt;
    byId('pilot-resume-prompt').textContent = prompt;
    byId('pilot-resume-context').dataset.quoteKey = `resume:${prompt}`;
    renderNextStepAvailability();
    byId('pilot-finish').hidden = empty || ['ready', 'generating', 'too_short', 'unavailable'].includes(state);
    byId('pilot-finish').textContent = t('Подвести итоги');
    byId('pilot-summary-retry').hidden = empty;
    quotes.refresh();
    recordVisibleSummary();
  }
  function recordVisibleSummary() {
    if (!summary?.session_id || byId('panel-practice').hidden) return;
    if (byId('pilot-summary-content').hidden && byId('pilot-summary-points').hidden) return;
    void trackOpen('summary_opened', { session_id: summary.session_id });
  }
  function renderNextStepAvailability() {
    const button = byId('pilot-next-step');
    button.hidden = !(summary?.finished_at && recapState(summary) === 'ready' && summary.recap_next_step?.trim());
    button.disabled = busy.has('summary') || blockedNextSteps.has(summary?.session_id);
  }
  const samples = {
    reminders: { enabled: false, days: [0, 2, 4], time: '19:00', timezone: 'Europe/Prague', available: true, snoozed_until: null },
    summary: { session_id: null, exchange_count: 4, recap_status: 'not_requested', can_resume: true, resume_question: 'Co bys chtěl v nové práci dělat?', rating_requested: false, practice_points: [] },
  };
  async function load(section) {
    if (section === 'summary') stopPolling();
    await perform(section, async () => {
      const finishing = section === 'summary' && entry.finishBody && !demo;
      const path = section === 'summary' ? entry.summaryPath : `/${section}`;
      const data = demo ? structuredClone(samples[section])
        : finishing ? await request('/finish', 'POST', entry.finishBody) : await request(path);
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
    });
  }
  for (const section of ['reminders']) {
    byId(`pilot-${section}`).addEventListener('toggle', () => {
      if (byId(`pilot-${section}`).open && !loaded.has(section)) void load(section);
      if (section === 'reminders' && !byId('pilot-reminders').open) choices().forEach(choice => choice.close());
    });
    byId(`pilot-${section}-retry`).addEventListener('click', () => load(section));
    if (byId(`pilot-${section}`).open) void load(section);
  }
  byId('pilot-summary-retry').addEventListener('click', () => load('summary'));
  const loadVisibleSummary = () => {
    recordVisibleSummary();
    if (!byId('panel-practice').hidden && !summaryRequested) { summaryRequested = true; void load('summary'); }
  };
  document.addEventListener('click', loadVisibleSummary);
  window.addEventListener('hashchange', loadVisibleSummary);
  window.addEventListener('popstate', loadVisibleSummary);
  document.addEventListener('visibilitychange', recordVisibleSummary);
  loadVisibleSummary();
  byId('pilot-reminders-form').addEventListener('change', () => { setStatus('reminders', ''); renderReminderAvailability(); });
  byId('pilot-reminders-form').addEventListener('submit', event => {
    event.preventDefault();
    if (!reminders || reminders.available === false) return;
    const value = reminderValue();
    if (value.enabled && !value.days.length) { setStatus('reminders', 'Выбери хотя бы один день.', true); byId('pilot-reminders-form').querySelector('[name="day"]').focus(); return; }
    const patch = reminderPatch();
    if (!Object.keys(patch).length) return;
    void perform('reminders', async () => {
      reminders = demo ? { ...reminders, ...patch } : await request('/reminders', 'PATCH', patch);
      renderReminders();
      setStatus('reminders', demo ? 'В демо настройки не сохраняются.' : 'Настройки напоминаний сохранены.');
    }, 'Сохраняем…');
  });
  byId('pilot-reminders-pause').addEventListener('click', () => {
    void perform('reminders', async () => {
      reminders = demo ? { ...reminders, snoozed_until: new Date(Date.now() + 7 * 86400000).toISOString() }
        : await request('/reminders/snooze', 'POST', { days: 7 });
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
  byId('pilot-finish').addEventListener('click', () => {
    if (busy.has('summary')) return;
    stopPolling(); finishId ||= crypto.randomUUID();
    void perform('summary', async () => {
      summary = demo ? { ...summary, session_id: 1, finished_at: new Date().toISOString(), recap_status: 'ready', recap_topics: [{ text: t('Разговор о работе'), source_ids: [] }], recap_successes: [], recap_phrases: [], recap_next_step: t('В следующий раз можно уточнить условия новой роли.'), general_feedback_requested: true }
        : await request('/finish', 'POST', { request_id: finishId });
      finishId = null;
      renderSummary(); setStatus('summary', '');
      generalFeedback?.offer(summary.general_feedback_requested === true);
      if (recapState(summary) === 'generating' && summary.session_id) void pollRecap(summary.session_id);
    }, 'Подводим итоги…');
  });
  byId('pilot-next-step').addEventListener('click', () => {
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
    }, 'Открываем разговор…');
  });
  byId('pilot-resume').addEventListener('click', () => telegram?.close());
  window.addEventListener('pagehide', stopPolling);
  const stop = onLanguageChange(() => { if (zoneChoice) zoneChoice.setOptions(timezoneOptions()); renderSummary(); });
  return () => {
    stop(); stopPolling(); quotes.destroy(); choices().forEach(choice => choice.destroy());
    document.removeEventListener('click', loadVisibleSummary);
    window.removeEventListener('hashchange', loadVisibleSummary);
    window.removeEventListener('popstate', loadVisibleSummary);
    window.removeEventListener('pagehide', stopPolling);
  };
}
