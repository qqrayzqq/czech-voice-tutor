import { pilotRequest } from './pilot-client.mjs';
import { t } from './localization.mjs';

export function initializePilotReport({ replyId, initData, demo = false }) {
  const details = document.getElementById('pilot-report');
  if (!details) return;
  details.hidden = false;
  const form = document.getElementById('pilot-report-form');
  const status = document.getElementById('pilot-report-status');
  const submit = form.querySelector('button[type="submit"]');
  let pending;
  let sending = false;
  form.onsubmit = async event => {
    event.preventDefault();
    if (sending || !form.reportValidity()) return;
    const value = { kind: form.elements.kind.value, comment: form.elements.comment.value.trim() };
    const signature = JSON.stringify(value);
    if (!pending || pending.signature !== signature) pending = {
      signature, body: { ...value, request_id: crypto.randomUUID() },
    };
    sending = true;
    submit.disabled = true;
    status.classList.remove('is-error');
    status.textContent = t('Отправляем…');
    try {
      if (!demo) await pilotRequest(`/api/replies/${replyId}/report`, initData, {
        method: 'POST', body: pending.body,
      });
      status.textContent = t(demo ? 'В демо отзыв не отправлен.' : 'Спасибо! Сообщение сохранено для автора проекта.');
      submit.hidden = true;
      for (const control of form.elements) if (control !== submit) control.disabled = true;
    } catch (error) {
      status.classList.add('is-error');
      status.textContent = t(error.code === 'unauthorized'
        ? 'Открой мини-приложение заново из Telegram. Текст остался в форме.'
        : error.code === 'limit' ? 'На сегодня достаточно обращений. Можно написать автору в разделе «Помощь».'
          : error.code === 'not-found' ? 'Этот ответ больше недоступен. Можно написать автору в разделе «Помощь».'
            : 'Отправка не подтверждена. Текст сохранён в форме — попробуй ещё раз.');
    } finally { sending = false; submit.disabled = false; }
  };
}
