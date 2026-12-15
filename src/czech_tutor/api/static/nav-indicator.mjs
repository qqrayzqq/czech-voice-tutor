// One shared surface follows the current destination; ARIA/navigation stays immediate.
export function initializeNavIndicator({ doc = document, view = window } = {}) {
  const nav = doc.querySelector?.('.app-nav');
  if (!nav || !view.MutationObserver || !view.ResizeObserver) return;
  const indicator = doc.createElement('span');
  indicator.className = 'app-nav-indicator';
  indicator.setAttribute('aria-hidden', 'true');
  nav.prepend(indicator);
  nav.classList.add('has-moving-indicator');
  const reduced = view.matchMedia('(prefers-reduced-motion: reduce)');
  let animation, placed = false, keyboard = false;
  function sync(animate = false) {
    const selected = nav.querySelector('.app-nav-item[aria-current="page"]');
    if (!selected) return;
    const base = nav.getBoundingClientRect(), target = selected.getBoundingClientRect();
    const from = indicator.getBoundingClientRect();
    const x = target.left - base.left - nav.clientLeft;
    const y = target.top - base.top - nav.clientTop;
    const transform = `translate(${x}px, ${y}px)`;
    const travel = Math.abs(from.left - target.left) + Math.abs(from.top - target.top);
    animation?.cancel(); animation = null;
    indicator.style.width = `${target.width}px`;
    indicator.style.height = `${target.height}px`;
    indicator.style.transform = transform;
    if (animate && placed && !keyboard && !reduced.matches && travel > .5
      && !doc.documentElement.hasAttribute('data-ui-pending') && indicator.animate) {
      animation = indicator.animate([
        { transform: `translate(${from.left - base.left - nav.clientLeft}px, ${from.top - base.top - nav.clientTop}px)` },
        { transform },
      ], { duration: Math.min(420, 330 + travel * .16), easing: 'cubic-bezier(.22,.8,.25,1)' });
    }
    placed = true;
    keyboard = false;
  }
  const attributes = new view.MutationObserver(() => sync(true));
  attributes.observe(nav, { subtree: true, attributes: true, attributeFilter: ['aria-current'] });
  const resize = new view.ResizeObserver(() => sync());
  resize.observe(nav);
  // Changing language can redistribute the tabs without resizing the bar.
  for (const item of nav.querySelectorAll('.app-nav-item')) resize.observe(item);
  const onKey = event => { if (['Enter', ' '].includes(event.key)) keyboard = true; };
  const onClick = event => { if (event.detail > 0) keyboard = false; };
  nav.addEventListener('keydown', onKey, true);
  nav.addEventListener('click', onClick, true);
  const onMotion = () => sync();
  reduced.addEventListener('change', onMotion);
  doc.fonts?.ready?.then(() => sync());
  sync();
  view.addEventListener('pagehide', event => {
    if (event.persisted) return;
    animation?.cancel(); attributes.disconnect(); resize.disconnect();
    nav.removeEventListener('keydown', onKey, true);
    nav.removeEventListener('click', onClick, true);
    reduced.removeEventListener('change', onMotion);
  });
}
