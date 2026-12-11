// A fixed navigation bar can grow when labels wrap or the user enlarges text.
// Keep its measured height separate from its CSS minimum to avoid resize loops.
export function reserveBottomNavigation({ doc = document, view = window } = {}) {
  const nav = doc.querySelector?.('.app-nav');
  if (!nav || !view.ResizeObserver) return;
  const update = () => {
    const height = Math.ceil(nav.getBoundingClientRect().height);
    doc.documentElement.style.setProperty('--bottom-nav-height', `${height}px`);
  };
  const observer = new view.ResizeObserver(update);
  observer.observe(nav);
  update();
  view.addEventListener('pagehide', event => {
    if (!event.persisted) observer.disconnect();
  });
}
