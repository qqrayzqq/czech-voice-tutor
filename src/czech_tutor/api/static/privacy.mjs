import { initializeNavIndicator } from './nav-indicator.mjs';
import { initializeDisclosures } from './disclosure-motion.mjs';
import { reserveBottomNavigation } from './native-layout.mjs';
import { readTheme } from './theme.mjs';
import { buildMiniAppLink } from './mini-app-ui.mjs';
import { loadPrivacyTelegram } from './privacy-telegram.mjs';

reserveBottomNavigation();
initializeNavIndicator();
initializeDisclosures();
const telegram = await loadPrivacyTelegram();
function applyTheme() {
  const theme = readTheme() || telegram?.colorScheme;
  if (theme) document.documentElement.dataset.theme = theme;
}
applyTheme();
telegram?.onEvent?.('themeChanged', applyTheme);

// Keep only public context when moving between policy languages and account views.
const inherited = new URLSearchParams(buildMiniAppLink('', window.location.search).split('?')[1]);
document.querySelectorAll('a[href^="./"]').forEach(link => {
  const target = new URL(link.getAttribute('href'), window.location.href);
  const page = target.pathname.split('/').pop();
  const context = new URLSearchParams(inherited);
  const language = page === 'privacy.en.html' ? 'en' : page === 'privacy.uk.html' ? 'uk'
    : page === 'privacy.html' ? 'ru' : document.documentElement.lang;
  context.set('lang', language);
  const section = target.searchParams.get('view');
  const hash = ['practice', 'cards', 'profile', 'settings', 'help'].includes(section) ? `#${section}` : '';
  link.href = buildMiniAppLink(page, context) + hash;
});

const helpContext = new URLSearchParams(inherited);
helpContext.set('lang', document.documentElement.lang);
const back = () => window.location.assign(buildMiniAppLink('profile.html', helpContext) + '#help');
if (telegram?.initData) {
  telegram.BackButton?.show();
  telegram.BackButton?.onClick(back);
}
window.addEventListener?.('pagehide', event => {
  if (event.persisted) return;
  telegram?.BackButton?.offClick(back);
  telegram?.offEvent?.('themeChanged', applyTheme);
});
telegram?.ready?.();
