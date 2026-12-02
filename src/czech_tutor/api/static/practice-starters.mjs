import { t, onLanguageChange } from './localization.mjs';

export const practiceStarters = Object.freeze({
  intro: 'Ahoj! Pojďme se seznámit. Jak se máš?',
  work: 'Pojďme si procvičit rozhovor s kolegou. Zeptej se mě, jak se mi dnes daří v práci.',
  everyday: 'Zahrajme si situaci v kavárně. Chci si objednat kávu a něco k jídlu.',
});

export async function copyStarter(text, {
  clipboard = globalThis.navigator?.clipboard,
  document = globalThis.document,
} = {}) {
  try {
    if (clipboard?.writeText) {
      await clipboard.writeText(text);
      return true;
    }
  } catch {
    // WebViews may expose the API without granting clipboard access.
  }
  const previousFocus = document?.activeElement;
  let input;
  try {
    input = document.createElement('textarea');
    input.value = text;
    input.readOnly = true;
    input.tabIndex = -1;
    input.style.position = 'fixed';
    input.style.left = '-9999px';
    input.style.fontSize = '16px';
    document.body.appendChild(input);
    input.select();
    input.setSelectionRange(0, text.length);
    return document.execCommand?.('copy') === true;
  } catch {
    return false;
  } finally {
    input?.remove();
    previousFocus?.focus?.({ preventScroll: true });
  }
}

export function initializePracticeStarters({
  document = globalThis.document,
  clipboard = globalThis.navigator?.clipboard,
} = {}) {
  const byId = id => document.getElementById(id);
  const phrase = byId('starter-phrase');
  const copy = byId('starter-copy');
  const status = byId('starter-status');
  let selected = 'intro';
  let result = '';
  let selectionVersion = 0;
  let copying = false;

  function render() {
    for (const key of Object.keys(practiceStarters)) {
      byId(`starter-${key}`).setAttribute('aria-pressed', String(key === selected));
    }
    phrase.value = practiceStarters[selected];
    copy.disabled = copying;
    const messages = {
      copying: 'Копируем…',
      copied: 'Скопировано. Вставь реплику в чат с ботом.',
      failed: 'Не удалось скопировать. Выдели реплику и скопируй вручную.',
    };
    status.textContent = result ? t(messages[result]) : '';
  }

  for (const key of Object.keys(practiceStarters)) {
    byId(`starter-${key}`).addEventListener('click', () => {
      selected = key;
      selectionVersion++;
      result = '';
      render();
    });
  }
  copy.addEventListener('click', async () => {
    if (copying) return;
    const version = selectionVersion;
    copying = true;
    result = 'copying';
    render();
    const copied = await copyStarter(practiceStarters[selected], { clipboard, document });
    copying = false;
    if (version === selectionVersion) {
      result = copied ? 'copied' : 'failed';
      if (!copied) {
        phrase.focus();
        phrase.select();
      }
    }
    render();
  });
  const unsubscribe = onLanguageChange(render);
  render();
  return unsubscribe;
}
