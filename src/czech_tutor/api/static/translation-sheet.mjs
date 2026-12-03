import { t } from './localization.mjs';

// Position is a fraction of the available travel, so a resize also keeps the handle on screen.
export function bindSheetPosition(sheet, handle) {
  const view = sheet.ownerDocument.defaultView;
  const telegram = view?.Telegram?.WebApp;
  let position = 0;
  let drag = null;
  let suppressClick = false;

  function place(next) {
    position = Math.max(0, Math.min(1, next));
    sheet.style.setProperty('--sheet-position', String(position));
    sheet.dataset.raised = String(position > 0);
  }

  function label() {
    const action = t(position < .5 ? 'Поднять перевод' : 'Опустить перевод');
    handle.setAttribute('aria-label', action);
    handle.title = t('Потяни панель или нажми, чтобы переместить');
    const caption = handle.querySelector?.('span');
    if (caption) caption.textContent = t(position < .5 ? 'Поднять' : 'Опустить');
  }

  function finish() {
    const { id, restoreSwipes } = drag;
    drag = null;
    if (handle.hasPointerCapture(id)) handle.releasePointerCapture(id);
    view?.removeEventListener('blur', cancel);
    view?.removeEventListener('pagehide', cancel);
    if (restoreSwipes) telegram.enableVerticalSwipes();
    label();
  }

  function cancel() {
    if (!drag) return;
    if (drag.moved) place(drag.start);
    suppressClick = true;
    finish();
  }

  function move(event) {
    const distance = drag.y - event.clientY;
    if (!drag.moved && Math.abs(distance) < 5) return;
    drag.moved = true;
    delete sheet.dataset.snap;
    place(drag.visualStart + distance / drag.travel);
  }

  handle.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0 || drag) return;
    const rail = sheet.parentElement;
    const travel = Math.max(1, rail.clientHeight - sheet.offsetHeight);
    let visualStart = position;
    if (sheet.getAnimations?.().some(animation => animation.playState === 'running')) {
      visualStart = (rail.getBoundingClientRect().bottom - sheet.getBoundingClientRect().bottom) / travel;
    }
    const restoreSwipes = event.pointerType === 'touch' && telegram?.isVerticalSwipesEnabled
      && telegram.isVersionAtLeast?.('7.7');
    handle.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, y: event.clientY, travel, start: position, visualStart, restoreSwipes, moved: false };
    suppressClick = false;
    if (restoreSwipes) telegram.disableVerticalSwipes();
    view?.addEventListener('blur', cancel);
    view?.addEventListener('pagehide', cancel);
  });
  handle.addEventListener('pointermove', event => {
    if (drag?.id === event.pointerId) move(event);
  });
  handle.addEventListener('pointerup', event => {
    if (drag?.id !== event.pointerId) return;
    move(event);
    suppressClick = drag.moved;
    finish();
  });
  for (const type of ['pointercancel', 'lostpointercapture']) {
    handle.addEventListener(type, event => {
      if (drag?.id === event.pointerId) cancel();
    });
  }
  handle.addEventListener('click', event => {
    if (!suppressClick || event.detail === 0) {
      sheet.dataset.snap = 'true';
      place(position < .5 ? 1 : 0);
      label();
    }
    suppressClick = false;
  });
  label();
  return cancel;
}
