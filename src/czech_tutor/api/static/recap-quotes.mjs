let quoteId = 0;

export function createQuoteDisclosure(root, { t = value => value } = {}) {
  const doc = root.ownerDocument;
  const view = doc.defaultView;
  const expanded = new Map();
  let frame = null, destroyed = false, previousWidth = null, focusedControl = null;

  const textsOf = group => [...group.querySelectorAll('[data-quote-text]')];
  const keyOf = (group, texts = textsOf(group)) => JSON.stringify([group.dataset.quoteKey || '', texts.map(node => node.textContent)]);
  const entries = () => [...root.querySelectorAll('[data-quote-disclosure]')].map(group => ({
    group, texts: textsOf(group), button: group.querySelector('[data-quote-toggle]'),
  })).filter(entry => entry.texts.length && entry.button);
  const rendered = node => node.getClientRects().length > 0 && node.clientWidth > 0;

  function apply(entry) {
    const isExpanded = expanded.get(entry.key) === true;
    entry.group.dataset.quoteExpanded = String(isExpanded);
    entry.button.setAttribute('aria-expanded', String(isExpanded));
    entry.button.textContent = t(isExpanded ? 'Свернуть' : 'Показать полностью');
  }

  function focusText(entry) {
    const text = entry.texts[0];
    text.setAttribute('tabindex', '-1');
    text.focus({ preventScroll: true });
  }

  function measure() {
    frame = null;
    if (destroyed) return;
    const groups = entries();
    const currentKeys = new Set();
    for (const entry of groups) {
      entry.key = keyOf(entry.group, entry.texts);
      currentKeys.add(entry.key);
      entry.button.type = 'button';
      for (const text of entry.texts) {
        if (!text.id) {
          let id;
          do { id = `recap-quote-${++quoteId}`; } while (doc.getElementById(id));
          text.id = id;
        }
      }
      if (!entry.button.getAttribute('aria-controls')) entry.button.setAttribute('aria-controls', entry.texts.map(text => text.id).join(' '));
      if (!expanded.has(entry.key)) expanded.set(entry.key, false);
      apply(entry);
    }
    for (const key of expanded.keys()) if (!currentKeys.has(key)) expanded.delete(key);

    const restore = focusedControl && !root.contains(focusedControl.node)
      && (doc.activeElement === doc.body || doc.activeElement === doc.documentElement)
      ? groups.find(entry => entry.key === focusedControl.key) : null;
    if (restore) {
      let details = restore.group.parentElement?.closest('details');
      while (details && root.contains(details)) {
        details.open = true;
        details = details.parentElement?.closest('details');
      }
    }

    const visible = groups.filter(entry => entry.texts.every(rendered));
    for (const entry of visible) entry.group.classList.add('quote-disclosure--measuring');
    const overflowing = visible.map(entry => entry.texts.some(text => text.scrollHeight > text.clientHeight + 1));
    for (let index = 0; index < visible.length; index++) {
      const entry = visible[index];
      entry.group.classList.remove('quote-disclosure--measuring');
      if (!overflowing[index] && doc.activeElement === entry.button) focusText(entry);
      entry.button.hidden = !overflowing[index];
    }
    if (restore && visible.includes(restore)) {
      if (restore.button.hidden) focusText(restore);
      else { restore.button.focus({ preventScroll: true }); focusedControl = { node: restore.button, key: restore.key }; }
    }
    if (focusedControl && !root.contains(focusedControl.node)) focusedControl = null;
  }

  function refresh() {
    if (!destroyed && frame === null) frame = view.requestAnimationFrame(measure);
  }

  function click(event) {
    const button = event.target.closest?.('[data-quote-toggle]');
    if (!button || !root.contains(button) || button.hidden) return;
    const group = button.closest('[data-quote-disclosure]');
    const entry = { group, button, texts: textsOf(group) };
    entry.key = keyOf(group, entry.texts);
    expanded.set(entry.key, expanded.get(entry.key) !== true);
    apply(entry);
    if (expanded.get(entry.key) === false) {
      button.focus({ preventScroll: true });
      button.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'auto' });
    }
  }

  function focusIn(event) {
    const button = event.target.closest?.('[data-quote-toggle]');
    focusedControl = button && root.contains(button) ? { node: button, key: keyOf(button.closest('[data-quote-disclosure]')) } : null;
  }
  function focusOut(event) {
    if (event.relatedTarget) { focusedControl = null; return; }
    const previous = focusedControl;
    queueMicrotask(() => {
      if (!destroyed && focusedControl === previous && previous && root.contains(previous.node) && doc.activeElement !== previous.node) focusedControl = null;
    });
  }
  function visibleAgain() { if (!doc.hidden) refresh(); }
  const observer = view.ResizeObserver ? new view.ResizeObserver(records => {
    const width = records[0]?.contentRect.width;
    if (width === previousWidth) return;
    previousWidth = width;
    if (width > 0) refresh();
  }) : null;
  observer?.observe(root);
  root.addEventListener('click', click);
  root.addEventListener('toggle', refresh, true);
  root.addEventListener('focusin', focusIn);
  root.addEventListener('focusout', focusOut);
  doc.addEventListener('visibilitychange', visibleAgain);
  doc.fonts?.addEventListener('loadingdone', refresh);
  if (!observer) view.addEventListener('resize', refresh);
  refresh();

  return { refresh, destroy() {
    destroyed = true;
    if (frame !== null) view.cancelAnimationFrame(frame);
    frame = null;
    observer?.disconnect();
    expanded.clear(); focusedControl = null;
    root.removeEventListener('click', click);
    root.removeEventListener('toggle', refresh, true);
    root.removeEventListener('focusin', focusIn);
    root.removeEventListener('focusout', focusOut);
    doc.removeEventListener('visibilitychange', visibleAgain);
    doc.fonts?.removeEventListener('loadingdone', refresh);
    if (!observer) view.removeEventListener('resize', refresh);
  } };
}
