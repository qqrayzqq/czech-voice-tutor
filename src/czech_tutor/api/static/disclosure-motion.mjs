// Preserve native details/toggle semantics; only the visual height is animated.
export function initializeDisclosures(root = document, view = window) {
  const host = root.body;
  if (!host?.querySelectorAll || !view.MutationObserver) return;
  const entries = new WeakMap();
  const reduced = view.matchMedia('(prefers-reduced-motion: reduce)');
  function bind(details) {
    if (entries.has(details) || details.closest('[data-disclosure-ghost]')) return;
    const summary = details.querySelector(':scope > summary');
    if (!summary) return;
    const symbol = details.id === 'pilot-reminders' ? 'sliders-horizontal'
      : details.id === 'general-feedback' ? 'star'
        : details.id === 'pilot-report' || details.classList.contains('starter-preview') ? 'message-circle'
          : details.closest('.help-guide') ? 'life-buoy'
            : details.closest('.privacy-questions') || details.classList.contains('source-transcript__uncertainty') ? 'info' : 'layers';
    const mark = root.createElement('span');
    mark.className = 'disclosure-icon';
    mark.setAttribute('aria-hidden', 'true');
    const svg = root.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'icon');
    const use = root.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', `./assets/icons.svg#${symbol}`);
    svg.append(use); mark.append(svg); summary.prepend(mark);

    const content = root.createElement('div');
    content.className = 'disclosure-content';
    while (summary.nextSibling) content.append(summary.nextSibling);
    details.append(content);
    details.classList.add('ui-disclosure');
    let animation, ghost, revision = 0, desired = details.open;
    function settle(open) {
      revision++;
      animation?.cancel(); animation = null;
      desired = open;
      details.open = open;
      ghost?.remove(); ghost = null;
      details.style.overflow = '';
      content.inert = false;
      content.style.overflow = '';
      delete details.dataset.disclosureMotion;
    }
    function transition(open) {
      const token = ++revision;
      const currentHeight = details.getBoundingClientRect().height;
      const start = details.dataset.disclosureMotion === 'closing'
        ? Math.max(0, currentHeight - summary.offsetHeight - 2) : details.open ? content.getBoundingClientRect().height : 0;
      animation?.cancel(); animation = null;
      desired = open;
      if (reduced.matches || !content.animate) { settle(open); return; }
      ghost?.remove(); ghost = null;
      details.dataset.disclosureMotion = open ? 'opening' : 'closing';
      if (open) {
        details.open = true;
        content.style.overflow = 'hidden';
        animation = content.animate([
          { height: `${start}px`, opacity: start === 0 ? .35 : 1 },
          { height: `${content.scrollHeight}px`, opacity: 1 },
        ], { duration: 300, easing: 'cubic-bezier(.22,1,.36,1)', fill: 'both' });
      } else {
        const fullHeight = currentHeight;
        // A short inert visual copy lets the real details close immediately.
        // Draft/navigation/accessibility state never waits for an animation.
        ghost = content.cloneNode(true);
        ghost.dataset.disclosureGhost = '';
        ghost.className = 'disclosure-content disclosure-ghost';
        ghost.inert = true;
        ghost.setAttribute('aria-hidden', 'true');
        ghost.querySelectorAll('[id]').forEach(node => node.removeAttribute('id'));
        ghost.style.top = `${summary.offsetHeight}px`;
        summary.append(ghost);
        content.style.overflow = '';
        details.open = false;
        details.style.overflow = 'hidden';
        const end = details.getBoundingClientRect().height;
        animation = details.animate([{ height: `${fullHeight}px` }, { height: `${end}px` }],
          { duration: 220, easing: 'cubic-bezier(.4,0,.2,1)', fill: 'both' });
      }
      animation.finished.then(() => {
        if (token === revision) settle(open);
      }).catch(() => { /* Repeated input replaces the current transition. */ });
    }
    summary.addEventListener('click', event => {
      if (event.defaultPrevented) return;
      event.preventDefault();
      const next = !(animation ? desired : details.open);
      // Existing click listeners must read the pre-click state for explicit lazy reads.
      view.queueMicrotask(() => transition(next));
    });
    const observeContent = new view.MutationObserver(() => {
      if (animation && desired) transition(true);
    });
    observeContent.observe(content, { childList: true, subtree: true, characterData: true });
    entries.set(details, { flush() { if (animation) settle(desired); }, observer: observeContent });
    const attributes = new view.MutationObserver(() => {
      if (animation && details.open !== desired) settle(details.open);
    });
    attributes.observe(details, { attributes: true, attributeFilter: ['open'] });
    entries.get(details).attributes = attributes;
  }
  function scan() { host.querySelectorAll('details').forEach(bind); }
  scan();
  const observer = new view.MutationObserver(scan);
  observer.observe(host, { childList: true, subtree: true });
  root.addEventListener('cvt-choice-open', event => {
    let details = event.detail?.closest?.('details');
    while (details) { entries.get(details)?.flush(); details = details.parentElement?.closest('details'); }
  });
  reduced.addEventListener('change', () => host.querySelectorAll('details').forEach(el => entries.get(el)?.flush()));
  view.addEventListener('pagehide', event => {
    if (event.persisted) return;
    observer.disconnect();
    host.querySelectorAll('details').forEach(el => { entries.get(el)?.flush(); entries.get(el)?.observer.disconnect(); entries.get(el)?.attributes.disconnect(); });
  });
}
