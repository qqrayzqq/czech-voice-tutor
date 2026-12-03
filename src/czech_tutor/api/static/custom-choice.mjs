// Select-only combobox behavior follows WAI-ARIA APG; DOM focus stays on its button.
export function choiceNavigation(key, index, length, open) {
  const last = Math.max(0, length - 1);
  if (key === 'Escape') return { index, open: false, commit: false };
  if (key === 'Home') return { index: 0, open: true, commit: false };
  if (key === 'End') return { index: last, open: true, commit: false };
  if (key === 'ArrowDown') return { index: open ? Math.min(last, index + 1) : index, open: true, commit: false };
  if (key === 'ArrowUp') return { index: open ? Math.max(0, index - 1) : 0, open: true, commit: false };
  if (['Enter', ' ', 'Tab'].includes(key)) return { index, open: !open && key !== 'Tab', commit: open };
  return null;
}

export function minuteOptions(hour, savedMinute) {
  const values = ['00', '15', '30', '45'].filter(value => hour !== '20' || value <= '30');
  if (/^[0-5][0-9]$/.test(savedMinute || '') && (hour !== '20' || savedMinute <= '30') && !values.includes(savedMinute)) values.push(savedMinute);
  return values.sort().map(value => ({ value, label: value }));
}

export function initializeChoice(root, { options, value, onChange = () => {} }) {
  const trigger = root.querySelector('[data-choice-trigger]');
  const label = root.querySelector('[data-choice-value]');
  const list = root.querySelector('[role="listbox"]');
  const input = root.querySelector('input[type="hidden"]');
  let items = options;
  let selected = String(value);
  let active = 0;
  let open = false;
  let search = '';
  let searchAt = 0;
  let pointerWithin = false;
  const indexOfValue = () => Math.max(0, items.findIndex(item => item.value === selected));
  function renderValue() {
    label.textContent = items.find(item => item.value === selected)?.label || selected;
    if (input) input.value = selected;
    for (const [index, option] of [...list.children].entries()) {
      option.setAttribute('aria-selected', String(items[index].value === selected));
    }
  }
  function highlight() {
    for (const [index, option] of [...list.children].entries()) option.classList.toggle('is-active', index === active);
    if (open && list.children[active]) {
      trigger.setAttribute('aria-activedescendant', list.children[active].id);
      list.children[active].scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
    } else trigger.removeAttribute('aria-activedescendant');
  }
  function close(commit = false) {
    if (commit && items[active]) {
      const previous = selected;
      selected = items[active].value;
      renderValue();
      if (previous !== selected) onChange(selected);
    }
    open = false;
    list.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    trigger.removeAttribute('aria-activedescendant');
    root.classList.remove('is-open');
    search = '';
  }
  function show() {
    if (trigger.disabled) return;
    document.dispatchEvent(new CustomEvent('cvt-choice-open', { detail: root }));
    active = indexOfValue();
    const bounds = trigger.getBoundingClientRect();
    const viewport = window.visualViewport;
    const bottom = viewport ? viewport.offsetTop + viewport.height : window.innerHeight;
    const below = bottom - bounds.bottom - 90;
    const above = bounds.top - (viewport?.offsetTop || 0) - 16;
    const flip = below < 160 && above > below;
    root.classList.toggle('opens-up', flip);
    list.style.maxHeight = `${Math.max(88, Math.min(256, flip ? above : below))}px`;
    open = true;
    list.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    root.classList.add('is-open');
    highlight();
  }
  function toggle() {
    if (open) close(); else show();
  }
  function keydown(event) {
    if (trigger.disabled) return;
    const action = choiceNavigation(event.key, active, items.length, open);
    if (action) {
      if (event.key !== 'Tab') event.preventDefault();
      if (!open && action.open) show();
      active = action.index;
      if (action.open) highlight(); else close(action.commit);
      return;
    }
    if (event.key.length === 1 && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      const now = Date.now();
      search = now - searchAt > 700 ? event.key : search + event.key;
      searchAt = now;
      if (!open) show();
      const needle = search.toLocaleLowerCase();
      const found = items.findIndex(item => item.label.toLocaleLowerCase().startsWith(needle));
      if (found >= 0) { active = found; highlight(); }
    }
  }
  function choose(event) {
    const option = event.target.closest('[role="option"]');
    if (!option || trigger.disabled) return;
    active = Number(option.dataset.index);
    close(true);
    trigger.focus({ preventScroll: true });
  }
  function outside(event) { if (open && !root.contains(event.target)) close(true); }
  function focusout(event) { if (open && !pointerWithin && !root.contains(event.relatedTarget)) close(true); }
  function pointerdown() { pointerWithin = true; }
  function pointerend() { pointerWithin = false; }
  function otherChoice(event) { if (event.detail !== root && open) close(true); }
  function cancel() { close(); }
  function renderOptions() {
    list.replaceChildren();
    for (const [index, item] of items.entries()) {
      const option = document.createElement('button');
      option.type = 'button';
      option.tabIndex = -1;
      option.id = `${root.id}-option-${index}`;
      option.setAttribute('role', 'option');
      option.dataset.index = String(index);
      option.textContent = item.label;
      list.append(option);
    }
    active = indexOfValue();
    renderValue();
  }
  trigger.addEventListener('click', toggle);
  trigger.addEventListener('keydown', keydown);
  list.addEventListener('click', choose);
  root.addEventListener('focusout', focusout);
  root.addEventListener('pointerdown', pointerdown);
  document.addEventListener('pointerdown', outside);
  document.addEventListener('pointerup', pointerend);
  document.addEventListener('pointercancel', pointerend);
  document.addEventListener('cvt-choice-open', otherChoice);
  window.addEventListener('resize', cancel);
  window.addEventListener('pagehide', cancel);
  renderOptions();
  return {
    get value() { return selected; },
    setValue(next) { close(); selected = String(next); active = indexOfValue(); renderValue(); },
    setOptions(next) { close(); items = next; renderOptions(); },
    close,
    destroy() {
      close();
      trigger.removeEventListener('click', toggle);
      trigger.removeEventListener('keydown', keydown);
      list.removeEventListener('click', choose);
      root.removeEventListener('focusout', focusout);
      root.removeEventListener('pointerdown', pointerdown);
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('pointerup', pointerend);
      document.removeEventListener('pointercancel', pointerend);
      document.removeEventListener('cvt-choice-open', otherChoice);
      window.removeEventListener('resize', cancel);
      window.removeEventListener('pagehide', cancel);
    },
  };
}
