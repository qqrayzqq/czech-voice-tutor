import { t, onLanguageChange } from './localization.mjs';

const screens = {
  practice: ['Практика', 'Немного чешского в твоём дне.'],
  profile: ['Профиль', 'Твой уровень и доступ к практике.'],
  settings: ['Настройки', 'Подстрой разговор под себя.'],
  help: ['Помощь', 'Всё, что может пригодиться.'],
};
const stateKey = 'cvtProfileNavigation';

export function profileScreen(search, hash) {
  const fragment = hash?.replace(/^#/, '');
  if (Object.hasOwn(screens, fragment)) return fragment;
  const launch = new URLSearchParams(fragment);
  if (fragment && ![...launch.keys()].some(key => key.startsWith('tgWebApp'))) return 'profile';
  const params = new URLSearchParams(search);
  const requested = params.getAll('view').length === 1 ? params.get('view') : null;
  return Object.hasOwn(screens, requested) ? requested : 'profile';
}

export function initializeProfileNavigation(telegram, { returnLink = null, onShowProfile } = {}) {
  const byId = id => document.getElementById(id);
  const buttons = Object.keys(screens).map(key => [key, byId(`nav-${key}`)]);
  const route = () => profileScreen(window.location.search, window.location.hash);
  const params = new URLSearchParams(window.location.search);
  const feedbackEntry = params.getAll('feedback').length === 1 && params.get('feedback') === '1';
  if (feedbackEntry) window.history.replaceState(window.history.state, '', '#help');
  let current = route();
  const positions = new Map();
  let depth = window.history.state?.[stateKey]?.depth || 0;
  const previousRestoration = window.history.scrollRestoration;
  window.history.scrollRestoration = 'manual';

  function remember() {
    const scroll = Math.max(0, window.scrollY || 0);
    positions.set(current, scroll);
    window.history.replaceState({ ...window.history.state, [stateKey]: { screen: current, scroll, depth } }, '');
  }

  function restoreScroll() {
    const saved = window.history.state?.[stateKey];
    const scroll = positions.get(current) ?? (saved?.screen === current ? saved.scroll : 0);
    window.scrollTo({ top: Number.isFinite(scroll) ? scroll : 0, behavior: 'auto' });
  }

  function render() {
    for (const [key, button] of buttons) {
      byId(`panel-${key}`).hidden = key !== current;
      if (key === current) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
    byId('account-area').hidden = current === 'help';
    if (current === 'profile') onShowProfile?.();
    byId('page-title').textContent = t(screens[current][0]);
    byId('page-description').textContent = t(screens[current][1]);
    document.title = `${t(screens[current][0])} · Czech Voice Tutor`;
    if (telegram?.initData && telegram.BackButton) {
      if (depth > 0 || current !== 'profile' || returnLink) telegram.BackButton.show();
      else telegram.BackButton.hide();
    }
  }

  function navigate(key, { replace = false } = {}) {
    if (key === current) return;
    remember();
    if (!replace) depth++;
    const scroll = positions.get(key) || 0;
    const state = { ...window.history.state, [stateKey]: { screen: key, scroll, depth } };
    window.history[replace ? 'replaceState' : 'pushState'](state, '', `#${key}`);
    current = key;
    render();
    restoreScroll();
    byId('page-title').focus({ preventScroll: true });
  }

  for (const [key, button] of buttons) {
    button.addEventListener('click', event => {
      event.preventDefault();
      navigate(key);
    });
  }

  byId('home-link').addEventListener('click', event => {
    event.preventDefault();
    navigate('profile');
  });

  function restore() {
    const next = route();
    if (next !== current) positions.set(current, Math.max(0, window.scrollY || 0));
    current = next;
    depth = window.history.state?.[stateKey]?.depth || 0;
    render();
    restoreScroll();
  }
  window.addEventListener('hashchange', restore);
  window.addEventListener('popstate', restore);
  window.addEventListener('pageshow', restore);

  const back = () => {
    if (depth > 0) window.history.back();
    else if (current !== 'profile') navigate('profile', { replace: true });
    else if (returnLink) window.location.assign(returnLink.href);
  };
  if (telegram?.initData) telegram.BackButton?.onClick(back);

  const unsubscribe = onLanguageChange(render);
  window.addEventListener('pagehide', event => {
    remember();
    if (event.persisted) return;
    unsubscribe();
    telegram?.BackButton?.offClick(back);
    window.history.scrollRestoration = previousRestoration;
    window.removeEventListener('hashchange', restore);
    window.removeEventListener('popstate', restore);
    window.removeEventListener('pageshow', restore);
  });
  if (!window.history.state?.[stateKey]) remember();
  render();
  return { restoreScroll };
}
