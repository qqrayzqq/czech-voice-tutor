import { initializeChoice } from './custom-choice.mjs';
import { pilotRequest } from './pilot-client.mjs';
import { onLanguageChange, t } from './localization.mjs';

export function initializePilotReport({ replyId, initData, demo = false }) {
  const details = document.getElementById('pilot-report');
  if (!details) return { setView() {} };
  details.hidden = false;
  const form = document.getElementById('pilot-report-form');
  const status = document.getElementById('pilot-report-status');
  const submit = form.querySelector('button[type="submit"]');
  const defaultKind = origin => origin === 'reply' ? 'answer' : 'correction';
  const newState = origin => ({ open: false, kind: defaultKind(origin), comment: '', pending: null,
    sending: false, success: false, message: '', error: false });
  const states = { corrections: newState('corrections'), reply: newState('reply') };
  let view = 'corrections';
  const kindRoot = document.getElementById('pilot-kind-choice');
  const kindLabels = { answer: 'Проблема с ответом бота', correction: 'Спорное исправление',
    hint: 'Непонятная подсказка', translation: 'Проблема с переводом',
    voice: 'Проблема с голосом', interface: 'Неудобство интерфейса' };
  const kindOptions = () => Object.entries(kindLabels).map(([value, label]) => ({ value, label: t(label) }));
  const kindChoice = kindRoot ? initializeChoice(kindRoot, {
    options: kindOptions(), value: states[view].kind,
    onChange(value) { states[view].kind = value; },
  }) : null;


  details.addEventListener?.('toggle', () => { if (!details.open) kindChoice?.close(); });

  const success = document.createElement('div');
  success.className = 'pilot-report-success';
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('class', 'icon pilot-report-check');
  icon.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', './assets/icons.svg#check');
  icon.append(use);
  const copy = document.createElement('div');
  copy.className = 'pilot-report-success-copy';
  copy.setAttribute('role', 'status');
  copy.setAttribute('aria-live', 'polite');
  const title = document.createElement('strong');
  const explanation = document.createElement('p');
  copy.append(title, explanation);
  const again = document.createElement('button');
  again.type = 'button';
  again.className = 'pilot-report-again';
  success.append(icon, copy, again);
  details.querySelector('.pilot-body').append(success);

  function rememberDraft() {
    Object.assign(states[view], { open: details.open, kind: form.elements.kind.value,
      comment: form.elements.comment.value });
  }
  function render() {
    const state = states[view];
    const context = document.getElementById('pilot-report-context');
    if (context) context.textContent = t(view === 'reply' ? 'Обращение о тексте этого ответа' : 'Обращение о разборе этого ответа');
    details.open = state.open;
    form.elements.kind.value = state.kind;
    kindChoice?.setOptions(kindOptions());
    kindChoice?.setValue(state.kind);
    form.elements.comment.value = state.comment;
    for (const control of form.elements) control.disabled = state.sending;
    form.hidden = state.success;
    submit.hidden = false;
    form.setAttribute('aria-busy', String(state.sending));
    status.classList.toggle('is-error', state.error);
    status.textContent = t(state.message);
    success.hidden = !state.success;
    title.textContent = t('Отправлено');
    explanation.textContent = t('Спасибо! Сообщение сохранено для автора проекта.');
    again.textContent = t('Отправить ещё');
  }
  again.onclick = () => {
    Object.assign(states[view], newState(view), { open: true });
    render();
    (kindRoot?.querySelector('[data-choice-trigger]') || form.elements.kind).focus();
  };
  onLanguageChange(() => { rememberDraft(); render(); });
  render();

  form.onsubmit = async event => {
    event.preventDefault();
    const origin = view;
    const state = states[origin];
    if (state.sending || state.success || !form.reportValidity()) return;
    rememberDraft();
    const value = { kind: state.kind, comment: state.comment.trim(), origin_view: origin };
    const signature = JSON.stringify(value);
    if (!state.pending || state.pending.signature !== signature) state.pending = {
      signature, body: { ...value, request_id: crypto.randomUUID() },
    };
    Object.assign(state, { sending: true, error: false, message: 'Отправляем…' });
    render();
    try {
      if (!demo) await pilotRequest(`/api/replies/${replyId}/report`, initData, {
        method: 'POST', body: state.pending.body,
      });
      if (demo) state.message = 'В демо отзыв не отправлен.';
      else Object.assign(state, { kind: defaultKind(origin), comment: '', pending: null, success: true, message: '' });
    } catch (error) {
      state.error = true;
      state.message = error.code === 'unauthorized'
        ? 'Открой мини-приложение заново из Telegram. Текст остался в форме.'
        : error.code === 'limit' ? 'На сегодня достаточно обращений. Можно написать автору в разделе «Помощь».'
          : error.code === 'not-found' ? 'Этот ответ больше недоступен. Можно написать автору в разделе «Помощь».'
            : 'Отправка не подтверждена. Текст сохранён в форме — попробуй ещё раз.';
    } finally {
      state.sending = false;
      if (view === origin) {
        state.open = details.open;
        const moveFocus = state.success && document.activeElement === submit;
        render();
        if (moveFocus) again.focus();
      }
    }
  };
  return { setView(nextView) {
    if (!Object.hasOwn(states, nextView) || nextView === view) return;
    rememberDraft();
    view = nextView;
    render();
  } };
}
