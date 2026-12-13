const CONTEXT_KEY = 'cvt:telegram-context';

// A session-scoped capability hint for navigation, never an authentication decision.
export function rememberTelegramContext(telegram, host = window) {
  if (!telegram?.initData) return;
  try { host.sessionStorage?.setItem(CONTEXT_KEY, '1'); } catch {}
}

export async function loadPrivacyTelegram(host = window, root = document) {
  if (host.Telegram?.WebApp) return host.Telegram.WebApp;
  let context = false;
  try { context = host.sessionStorage?.getItem(CONTEXT_KEY) === '1'; } catch {}
  const hash = new URLSearchParams((host.location?.hash || '').replace(/^#/, ''));
  if (!context && !hash.has('tgWebAppData') && !host.TelegramWebviewProxy) return undefined;
  await new Promise(resolve => {
    const script = root.createElement('script');
    script.src = 'https://telegram.org/js/telegram-web-app.js';
    script.onload = script.onerror = resolve;
    root.head.append(script);
  });
  return host.Telegram?.WebApp;
}
