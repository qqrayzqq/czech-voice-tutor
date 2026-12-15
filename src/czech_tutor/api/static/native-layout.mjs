// A fixed navigation bar can grow when labels wrap or the user enlarges text.
// Keep its measured height separate from its CSS minimum to avoid resize loops.
export function reserveBottomNavigation({ doc = document, view = window } = {}) {
  const nav = doc.querySelector?.('.app-nav, .feedback-nav');
  if (!nav || !view.ResizeObserver) return;
  // Tab may leave focus behind a fixed bar even with scroll-padding on the root.
  let frame;
  function keepFocusVisible() {
    const target = doc.activeElement;
    // Programmatically focused headings deliberately preserve the tab's scroll position.
    if (!target?.matches?.(':focus-visible') || target.tabIndex < 0 || nav.contains(target)) return;
    if (target.closest('.translation-rail, [role="listbox"]')) return;
    const rect = (target.closest('label') || target).getBoundingClientRect();
    const bar = nav.getBoundingClientRect();
    const viewport = view.visualViewport;
    const top = viewport?.offsetTop || 0;
    const bottom = Math.min(top + (viewport?.height || view.innerHeight), bar.height ? bar.top : Infinity);
    if (!rect.height || rect.height > bottom - top - 16) return;
    if (rect.bottom > bottom - 8) view.scrollBy({ top: rect.bottom - bottom + 8, behavior: 'instant' });
    else if (rect.top < top + 8) view.scrollBy({ top: rect.top - top - 8, behavior: 'instant' });
  }
  const schedule = () => {
    view.cancelAnimationFrame(frame);
    frame = view.requestAnimationFrame(keepFocusVisible);
  };
  const update = () => {
    const height = Math.ceil(nav.getBoundingClientRect().height);
    doc.documentElement.style.setProperty('--bottom-nav-height', `${height}px`);
  };
  const observer = new view.ResizeObserver(update);
  observer.observe(nav);
  update();
  doc.addEventListener?.('focusin', schedule);
  view.visualViewport?.addEventListener('resize', schedule);
  view.addEventListener('pagehide', event => {
    if (event.persisted) return;
    observer.disconnect();
    view.cancelAnimationFrame?.(frame);
    doc.removeEventListener?.('focusin', schedule);
    view.visualViewport?.removeEventListener('resize', schedule);
  });
}
