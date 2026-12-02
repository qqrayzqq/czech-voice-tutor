const THEME_KEY = 'czech-tutor-theme';

export function readTheme() {
  try {
    const value = window.sessionStorage?.getItem(THEME_KEY);
    return ['light', 'dark'].includes(value) ? value : null;
  } catch {
    return null;
  }
}

export function saveTheme(value) {
  try {
    window.sessionStorage?.setItem(THEME_KEY, value);
  } catch {
    // Theme controls remain usable when browser storage is unavailable.
  }
}
