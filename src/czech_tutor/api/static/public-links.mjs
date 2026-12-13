// Documents never inherit a Mini App query, hash, return target or Telegram identity.
export function documentPath(kind, lang) {
  if (!['privacy', 'terms'].includes(kind)) throw new TypeError('Unknown document');
  return '/' + kind + '?lang=' + (['ru', 'uk', 'en'].includes(lang) ? lang : 'ru');
}

export function linkDocuments(telegram, lang, root = document, preview = true) {
  for (const link of root.querySelectorAll('a[data-document]')) {
    const path = !preview && link.dataset.document === 'privacy'
      ? '/mini-app/privacy' + (['uk', 'en'].includes(lang) ? '.' + lang : '') + '.html'
      : documentPath(link.dataset.document, lang);
    link.href = path;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.onclick = event => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (!telegram?.initData || typeof telegram.openLink !== 'function') return;
      try {
        telegram.openLink(new URL(path, (root.ownerDocument || root).location.origin).href);
        event.preventDefault();
      } catch {
        // Leave the native anchor action intact in older or unsupported clients.
      }
    };
  }
}
