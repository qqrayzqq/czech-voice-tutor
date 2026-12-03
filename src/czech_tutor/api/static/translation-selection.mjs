const WORD = /[\p{L}\p{N}][\p{L}\p{N}\p{M}]*(?:[’'‐‑-][\p{L}\p{N}][\p{L}\p{N}\p{M}]*)*/gu;
const HOLD_MS = 340;
const SCROLL_SLOP = 8;

function renderWords(original, text, sentences, latinOnly) {
  const doc = original.ownerDocument;
  const chars = [...text];
  const fragment = doc.createDocumentFragment();
  const words = [];
  let previous = 0;
  for (const sentence of sentences ?? []) {
    if (!Number.isInteger(sentence?.start) || !Number.isInteger(sentence?.end)
      || sentence.start < previous || sentence.start >= sentence.end || sentence.end > chars.length) continue;
    fragment.append(chars.slice(previous, sentence.start).join(''));
    const line = chars.slice(sentence.start, sentence.end).join('');
    let offset = sentence.start;
    let last = 0;
    let region = sentence;
    for (const match of line.matchAll(WORD)) {
      const gap = line.slice(last, match.index);
      fragment.append(gap);
      offset += [...gap].length;
      const end = offset + [...match[0]].length;
      if (latinOnly && !/\p{Script=Latin}/u.test(match[0])) {
        fragment.append(match[0]);
        offset = end;
        last = match.index + match[0].length;
        // A phrase drag must not cross native-language explanation words.
        region = { ...sentence };
        continue;
      }
      const element = doc.createElement('span');
      if (latinOnly) element.lang = 'cs';
      element.className = 'translation-word';
      element.dataset.word = String(words.length);
      element.tabIndex = -1;
      element.setAttribute('role', 'button');
      element.textContent = match[0];
      fragment.append(element);
      words.push({ element, start: offset, end, sentence: region });
      offset = end;
      last = match.index + match[0].length;
    }
    fragment.append(line.slice(last));
    previous = sentence.end;
  }
  fragment.append(chars.slice(previous).join(''));
  original.replaceChildren(fragment);
  return words;
}

export function bindTranslationSelection(original, text, sentences, onSelect, { latinOnly = false } = {}) {
  const doc = original.ownerDocument;
  const words = renderWords(original, text, sentences, latinOnly);
  if (!words.length) return { clear() {}, cancel() {}, focus() {} };
  original.classList.add('translation-enabled');
  original.setAttribute('role', 'group');
  original.setAttribute('aria-describedby', 'translation-hint translation-keys');

  let gesture = null;
  let committed = null;
  let cursor = 0;
  let keyboardAnchor = null;

  function setCursor(index) {
    const previous = words[cursor].element;
    previous.tabIndex = -1;
    previous.removeAttribute('aria-describedby');
    cursor = index;
    const active = words[cursor].element;
    active.tabIndex = 0;
    active.setAttribute('aria-describedby', 'translation-hint translation-keys');
  }
  setCursor(0);

  function focus() {
    words[cursor].element.focus({ preventScroll: true });
  }

  function indexOf(element) {
    const word = element?.closest?.('.translation-word');
    const index = Number(word?.dataset.word);
    return word && words[index]?.element === word ? index : null;
  }

  function rangeOf(anchor, end) {
    // Limit both forward and reverse drags to the sentence containing the first word.
    const sentence = words[anchor].sentence;
    let last = anchor;
    const step = Math.sign(end - anchor);
    while (last !== end && words[last + step].sentence === sentence) last += step;
    return { first: Math.min(anchor, last), last: Math.max(anchor, last) };
  }

  function paint(range, eligible) {
    for (const [index, word] of words.entries()) {
      word.element.classList.toggle('is-eligible', word.sentence === eligible);
      word.element.classList.toggle('is-selected', Boolean(range && index >= range.first && index <= range.last));
    }
  }

  function stopGesture() {
    if (!gesture) return;
    clearTimeout(gesture.timer);
    const { id, touch } = gesture;
    gesture = null;
    doc.defaultView?.removeEventListener('blur', cancel);
    if (touch) doc.removeEventListener('touchstart', cancelMultitouch, true);
    if (!touch && original.hasPointerCapture?.(id)) original.releasePointerCapture(id);
  }

  function cancel() {
    stopGesture();
    keyboardAnchor = null;
    paint(committed, null);
  }

  function clear() {
    committed = null;
    cancel();
  }

  function select(anchor, end) {
    stopGesture();
    keyboardAnchor = null;
    setCursor(end);
    committed = rangeOf(anchor, end);
    paint(committed, null);
    onSelect({ start: words[committed.first].start, end: words[committed.last].end });
  }

  function begin(id, anchor, x, y, touch) {
    cancel();
    gesture = { id, anchor, end: anchor, x, y, touch, dragging: false };
    doc.defaultView?.addEventListener('blur', cancel);
    if (touch) doc.addEventListener('touchstart', cancelMultitouch, { passive: true, capture: true });
    gesture.timer = setTimeout(() => {
      gesture.dragging = true;
      paint(rangeOf(anchor, anchor), words[anchor].sentence);
    }, HOLD_MS);
  }

  function cancelMultitouch(event) {
    // The second finger may land outside the reply. Give the entire gesture back to zoom.
    if (event.touches.length > 1) cancel();
  }

  function move(x, y) {
    const g = gesture;
    if (!g.dragging) {
      if (Math.hypot(x - g.x, y - g.y) < (g.touch ? SCROLL_SLOP : 3)) return;
      if (g.touch) return cancel();
      clearTimeout(g.timer);
      g.dragging = true;
      paint(rangeOf(g.anchor, g.end), words[g.anchor].sentence);
    }
    const hit = indexOf(doc.elementFromPoint(x, y));
    if (hit === null || g.end === hit) return;
    // Keep the focus and committed index in bounds even when released over the next sentence.
    const range = rangeOf(g.anchor, hit);
    g.end = hit < g.anchor ? range.first : range.last;
    paint(range, words[g.anchor].sentence);
  }

  original.addEventListener('pointerdown', event => {
    if (event.pointerType === 'touch' || !event.isPrimary || event.button !== 0) return;
    const index = indexOf(event.target);
    if (index === null) return;
    event.preventDefault();
    begin(event.pointerId, index, event.clientX, event.clientY, false);
    original.setPointerCapture(event.pointerId);
  });
  original.addEventListener('pointermove', event => {
    if (gesture && !gesture.touch && gesture.id === event.pointerId) move(event.clientX, event.clientY);
  });
  original.addEventListener('pointerup', event => {
    if (!gesture || gesture.touch || gesture.id !== event.pointerId) return;
    move(event.clientX, event.clientY);
    select(gesture.anchor, gesture.end);
  });
  for (const name of ['pointercancel', 'lostpointercapture']) original.addEventListener(name, event => {
    if (gesture && !gesture.touch && gesture.id === event.pointerId) cancel();
  });

  original.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) return cancel();
    const index = indexOf(event.target);
    if (index === null) return;
    const point = event.touches[0];
    begin(point.identifier, index, point.clientX, point.clientY, true);
  }, { passive: true });
  original.addEventListener('touchmove', event => {
    if (!gesture?.touch) return;
    const point = event.touches[0];
    if (event.touches.length !== 1 || point.identifier !== gesture.id) return cancel();
    if (gesture.dragging) {
      if (!event.cancelable) return cancel();
      event.preventDefault();
    }
    move(point.clientX, point.clientY);
  }, { passive: false });
  original.addEventListener('touchend', event => {
    if (!gesture?.touch) return;
    const point = Array.from(event.changedTouches).find(touch => touch.identifier === gesture.id);
    if (!point || event.touches.length) return cancel();
    move(point.clientX, point.clientY);
    if (!gesture) return;
    if (event.cancelable) event.preventDefault();
    select(gesture.anchor, gesture.end);
  }, { passive: false });
  original.addEventListener('touchcancel', () => { if (gesture?.touch) cancel(); });
  original.addEventListener('contextmenu', event => {
    if (gesture || indexOf(event.target) !== null) event.preventDefault();
  });

  original.addEventListener('click', event => {
    // Assistive technology may activate a word without a pointer event.
    const index = indexOf(event.target);
    if (event.detail === 0 && index !== null) select(index, index);
  });
  original.addEventListener('focusin', event => {
    const index = indexOf(event.target);
    if (index !== null && index !== cursor) setCursor(index);
  });
  original.addEventListener('keydown', event => {
    const index = indexOf(event.target) ?? cursor;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      if (!event.repeat) select(keyboardAnchor ?? index, index);
      return;
    }
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || event.altKey || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    const step = event.key === 'ArrowLeft' ? -1 : 1;
    const next = Math.max(0, Math.min(words.length - 1, index + step));
    keyboardAnchor = event.shiftKey ? (keyboardAnchor ?? index) : null;
    if (keyboardAnchor !== null && words[keyboardAnchor].sentence !== words[next].sentence) return;
    setCursor(next);
    words[cursor].element.focus();
    paint(rangeOf(keyboardAnchor ?? cursor, cursor), keyboardAnchor === null ? null : words[cursor].sentence);
  });
  original.addEventListener('focusout', event => {
    if (!original.contains(event.relatedTarget) && !gesture) cancel();
  });
  return { clear, cancel, focus };
}
