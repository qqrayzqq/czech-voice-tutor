function el(doc, tag, cls, text) {
  const node = doc.createElement(tag); node.className = cls;
  if (text) node.textContent = text;
  return node;
}
export function setButtonWaiting(trigger, label) {
  const doc = trigger.ownerDocument;
  const original = [...trigger.childNodes];
  trigger.dataset.waiting = '';
  trigger.setAttribute('aria-busy', 'true');
  const caption = el(doc, 'span', 'talk-button-caption');
  caption.setAttribute('aria-hidden', 'true');
  const waiting = el(doc, 'span', 'talk-button-waiting');
  const spinner = el(doc, 'span', 'talk-button-spinner');
  spinner.setAttribute('aria-hidden', 'true');
  waiting.append(spinner, el(doc, 'span', '', label));
  trigger.replaceChildren(caption, waiting);
  caption.append(...original);
  return () => {
    trigger.replaceChildren(...original);
    trigger.removeAttribute('aria-busy');
    delete trigger.dataset.waiting;
  };
}
