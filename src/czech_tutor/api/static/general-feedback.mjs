import { pilotRequest } from './pilot-client.mjs';
import { newPracticeRequestId } from './practice-client.mjs';
import { onLanguageChange, t } from './localization.mjs';

export function initializeGeneralFeedback({ telegram, demo = false, root = document,
  search = typeof window === 'undefined' ? '' : window.location.search, onOpenHelp,
  request = body => pilotRequest('/api/feedback', telegram?.initData, { method: 'POST', body }),
} = {}) {
  const byId = id => root.getElementById(`general-feedback${id ? `-${id}` : ''}`);
  const details = byId(''), form = byId('form');
  if (!details || !form?.querySelector) return null;
  const submit = form.querySelector('button[type="submit"]');
  let pending, sending = false, success = false, message = '', error = false, offered = false, dismissed = false, stopped = false;
  const params = new URLSearchParams(search);
  details.open = params.getAll('feedback').length === 1 && params.get('feedback') === '1';
  const stars = [...form.querySelectorAll('input[name="value"]')];
  function renderRating() {
    const selected = Number(form.elements.value.value);
    for (const star of stars) star.closest('.feedback-star').classList.toggle('is-filled', Number(star.value) <= selected);
    byId('rating-note').textContent = selected ? t('{count} из 5', { count: selected }) : t('Выбери оценку от 1 до 5');
  }
  function render() {
    renderRating();
    form.hidden = success;
    form.setAttribute('aria-busy', String(sending));
    for (const control of form.elements) control.disabled = sending;
    submit.textContent = t(sending ? 'Отправляем…' : 'Отправить отзыв');
    byId('status').textContent = t(message);
    byId('status').classList.toggle('is-error', error);
    byId('success').hidden = !success;
    byId('success-title').textContent = t('Отправлено');
    byId('success-note').textContent = t('Спасибо за отзыв!');
    byId('again').textContent = t('Оставить ещё отзыв');
    byId('nudge').hidden = !offered || dismissed || success;
  }
  async function send(event) {
    event.preventDefault();
    if (sending || success || stopped || !form.reportValidity()) return;
    const value = form.elements.value.value;
    const rawComment = form.elements.comment.value;
    if (!['1', '2', '3', '4', '5'].includes(value) || rawComment.length > 1000) return;
    const payload = { value, comment: rawComment.trim() };
    const signature = JSON.stringify(payload);
    if (!pending || signature !== pending.signature) pending = { signature, body: { ...payload, request_id: newPracticeRequestId() } };
    sending = true; error = false; message = 'Отправляем…'; render();
    try {
      if (demo) { message = 'В демо отзыв не отправлен.'; return; }
      const result = await request(pending.body);
      if (stopped) return;
      if (result?.ok !== true) throw new Error('Invalid feedback response');
      form.reset(); pending = null; success = true; dismissed = true; message = '';
    } catch (failure) {
      if (stopped) return;
      error = true;
      message = failure.code === 'unauthorized' ? 'Открой мини-приложение заново из Telegram. Текст остался в форме.'
        : failure.code === 'limit' ? 'На сегодня достаточно отзывов. Текст остался в форме — можно отправить позже.'
          : 'Отправка не подтверждена. Текст сохранён в форме — попробуй ещё раз.';
    } finally { sending = false; if (!stopped) render(); }
  }
  const open = () => { dismissed = true; onOpenHelp?.(); details.open = true; render(); };
  const dismiss = () => { dismissed = true; render(); };
  const again = () => { success = false; message = ''; error = false; details.open = true; render(); };
  form.addEventListener('change', renderRating);
  form.addEventListener('submit', send);
  byId('open').addEventListener('click', open);
  byId('dismiss').addEventListener('click', dismiss);
  byId('again').addEventListener('click', again);
  const unsubscribe = onLanguageChange(render);
  render();
  return {
    offer(requested) { if (requested === true && !offered && !dismissed && !success) { offered = true; render(); } },
    stop() {
      stopped = true;
      unsubscribe();
      form.removeEventListener('change', renderRating);
      form.removeEventListener('submit', send);
      byId('open').removeEventListener('click', open);
      byId('dismiss').removeEventListener('click', dismiss);
      byId('again').removeEventListener('click', again);
    },
  };
}
