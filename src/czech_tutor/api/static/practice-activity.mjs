import { getLanguage, onLanguageChange, t } from './localization.mjs';
import { pilotRequest } from './pilot-client.mjs';
import { createStreakCelebration } from './streak-celebration.mjs';

const dayMs = 86400000;
const dateValue = value => {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return NaN;
  const timestamp = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0, 10) === value ? timestamp : NaN;
};
const natural = value => Number.isSafeInteger(value) && value >= 0;
const plural = (count, forms) => t(forms[new Intl.PluralRules(getLanguage()).select(count)] || forms.other);
const repliesText = count => `${count} ${plural(count, { one: 'реплика', few: 'реплики', many: 'реплик', other: 'реплик' })}`;

export function activityView(data) {
  const today = dateValue(data?.today);
  const monday = today - ((new Date(today).getUTCDay() + 6) % 7) * dayMs;
  let validZone = false;
  try { validZone = typeof data?.timezone === 'string' && Boolean(new Intl.DateTimeFormat('en', { timeZone: data.timezone })); } catch {}
  if (!Number.isFinite(today) || !validZone || !natural(data.streak_days)
    || !['active', 'available', 'broken', 'new'].includes(data.state) || data.days?.length !== 7
    || data.days.some((day, index) => dateValue(day.date) !== monday + index * dayMs || !natural(day.replies) || !natural(day.voice_seconds)
      || (dateValue(day.date) > today && (day.replies !== 0 || day.voice_seconds !== 0)))) throw new Error('Invalid activity response');
  const locale = { ru: 'ru-RU', uk: 'uk-UA', en: 'en-GB' }[getLanguage()];
  const shortDay = new Intl.DateTimeFormat(locale, { weekday: 'short', timeZone: 'UTC' });
  const fullDay = new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC' });
  const count = data.days.reduce((sum, day) => sum + day.replies, 0);
  const seconds = data.days.reduce((sum, day) => sum + day.voice_seconds, 0);
  return {
    heading: data.streak_days ? t('{count} {days} подряд', { count: data.streak_days, days: plural(data.streak_days, { one: 'день', few: 'дня', many: 'дней', other: 'дней' }) }) : t('Серия практики'),
    status: t(data.state === 'active' ? 'Сегодня уже практиковались' : data.state === 'available' ? 'Продолжи серию сегодня' : 'Начни новую серию'),
    state: data.state,
    week: t('Эта неделя'),
    timezone: t('Дни по часовому поясу {timezone}', { timezone: data.timezone }),
    replies: t('{replies} за неделю', { replies: repliesText(count) }),
    voice: seconds ? t('Голосом: {minutes} мин {seconds} с', { minutes: Math.floor(seconds / 60), seconds: seconds % 60 }) : '',
    days: data.days.map(day => {
      const date = new Date(dateValue(day.date));
      const isToday = day.date === data.today;
      return { weekday: shortDay.format(date).replace('.', ''), number: String(date.getUTCDate()), date: day.date,
        today: isToday, active: day.replies > 0, future: day.date > data.today,
        label: `${fullDay.format(date)}${isToday ? `, ${t('сегодня')}` : ''}: ${day.date > data.today ? t('впереди') : repliesText(day.replies)}` };
    }),
  };
}

function demoActivity() {
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Prague' });
  const todayValue = dateValue(today);
  const monday = todayValue - ((new Date(todayValue).getUTCDay() + 6) % 7) * dayMs;
  return { today, timezone: 'Europe/Prague', state: 'active', streak_days: 3,
    days: Array.from({ length: 7 }, (_, index) => {
      const timestamp = monday + index * dayMs;
      const active = timestamp <= todayValue && timestamp >= todayValue - 2 * dayMs;
      return { date: new Date(timestamp).toISOString().slice(0, 10), replies: active ? 4 : 0, voice_seconds: active ? 45 : 0 };
    }) };
}

export function initializePracticeActivity({ telegram, demo = false, root = document, windowImpl,
  request = () => pilotRequest('/activity', telegram?.initData),
} = {}) {
  const card = root.getElementById('practice-activity');
  if (!card || !root.createElement) return null;
  const hostWindow = windowImpl || window;
  const byId = id => root.getElementById(`activity-${id}`);
  let data, version = 0, stopped = false, loading = false, failed = false, calendarSignature;
  let storage;
  try { if (!demo) storage = hostWindow.localStorage; } catch {}
  const celebration = createStreakCelebration({ telegram: demo ? null : telegram, storage });
  const motionPreference = hostWindow.matchMedia?.('(prefers-reduced-motion: reduce)');
  let animations = [], startTimer;
  let appActive = telegram?.isActive !== false;
  const initialHeight = telegram?.viewportHeight, stableHeight = telegram?.viewportStableHeight;
  let viewportStable = !(initialHeight > 0 && stableHeight > 0 && Math.abs(initialHeight - stableHeight) > 1);
  let emblemInView = !hostWindow.IntersectionObserver;
  function cancelStart() {
    if (startTimer !== undefined) hostWindow.clearTimeout(startTimer);
    startTimer = undefined;
  }
  function readyForMotion() {
    return !stopped && visible() && appActive && telegram?.isActive !== false && viewportStable && emblemInView
      && !root.documentElement?.hasAttribute('data-ui-pending') && !byId('content').hidden;
  }
  function queueCelebration() {
    if (startTimer !== undefined || loading || failed || data?.state !== 'active' || !readyForMotion()) return;
    startTimer = hostWindow.setTimeout(() => {
      startTimer = undefined;
      if (!loading && !failed && readyForMotion()) celebrate();
    }, 350);
  }
  function stopMotion() {
    cancelStart();
    animations.forEach(animation => animation.cancel());
    animations = [];
  }
  function celebrate() {
    if (!readyForMotion() || !celebration.consume(data, { reducedMotion: motionPreference?.matches })) return;
    stopMotion();
    const options = { duration: 1400, easing: 'cubic-bezier(.22,1,.36,1)' };
    const effects = [
      ['.activity-emblem', [
        { transform: 'translateY(0) scale(1,1) rotate(0)' },
        { transform: 'translateY(1px) scale(1.025,.97) rotate(0)', offset: .12 },
        { transform: 'translateY(-3px) scale(1.04,1.1) rotate(-2deg)', offset: .34 },
        { transform: 'translateY(-1px) scale(1.025,1.04) rotate(1.5deg)', offset: .62 },
        { transform: 'translateY(0) scale(1,1) rotate(0)' },
      ]],
      ['.activity-core', [
        { transform: 'scale(1,1)', opacity: 1 },
        { transform: 'scale(.88,1.18) rotate(-3deg)', opacity: .8, offset: .3 },
        { transform: 'scale(1.08,.96) rotate(2deg)', opacity: 1, offset: .6 },
        { transform: 'scale(1,1) rotate(0)', opacity: 1 },
      ], { duration: 1250, delay: 80 }],
      ['.activity-halo', [
        { opacity: 0, transform: 'scale(.88)' },
        { opacity: .38, transform: 'scale(1.12)', offset: .36 },
        { opacity: .12, transform: 'scale(1.18)', offset: .68 },
        { opacity: 0, transform: 'scale(1.2)' },
      ]],
      ['.activity-day.is-today .activity-date', [
        { transform: 'scale(1)' },
        { transform: 'scale(1.045)', offset: .4 },
        { transform: 'scale(1)' },
      ], { duration: 700, delay: 180 }],
    ];
    for (const [selector, frames, timing] of effects) {
      const element = card.querySelector(selector);
      if (element?.animate) animations.push(element.animate(frames, { ...options, ...timing }));
    }
  }

  const visible = () => !root.hidden && !root.getElementById('panel-profile')?.hidden && !root.getElementById('profile-content')?.hidden;
  function render() {
    card.hidden = false;
    card.setAttribute('aria-busy', String(loading));
    byId('retry').hidden = !failed;
    byId('retry').textContent = t('Обновить');
    byId('content').hidden = !data || failed;
    byId('message').hidden = Boolean(data) && !failed;
    byId('message').textContent = t(failed ? 'Практика пока недоступна. Попробуй обновить.' : 'Загружаем практику…');
    if (!data || failed) { stopMotion(); return; }
    const view = activityView(data);
    card.dataset.state = view.state;
    if (view.state !== 'active') stopMotion();
    byId('title').textContent = view.heading;
    byId('status').textContent = view.status;
    byId('week-label').textContent = view.week;
    byId('week').setAttribute('aria-label', `${view.week}. ${view.timezone}`);
    const signature = JSON.stringify(view.days);
    if (signature !== calendarSignature) byId('week').replaceChildren(...view.days.map(day => {
      const cell = root.createElement('li');
      cell.className = `activity-day${day.active ? ' is-active' : ''}${day.today ? ' is-today' : ''}${day.future ? ' is-future' : ''}`;
      cell.setAttribute('aria-label', day.label);
      if (day.today) cell.setAttribute('aria-current', 'date');
      for (const [className, text] of [['activity-weekday', day.weekday], ['activity-date', day.number], ['activity-today', day.today ? t('Сегодня') : '']]) {
        const label = root.createElement('span');
        label.className = className;
        label.textContent = text;
        label.setAttribute('aria-hidden', 'true');
        cell.append(label);
      }
      return cell;
    }));
    calendarSignature = signature;
    byId('replies').textContent = view.replies;
    byId('voice').textContent = view.voice;
    byId('voice').hidden = !view.voice;
  }
  async function refresh() {
    if (stopped || !visible()) return;
    const current = ++version;
    loading = true;
    failed = false;
    render();
    try {
      const result = demo ? demoActivity() : await request();
      activityView(result);
      if (stopped || current !== version) return;
      data = result;
    } catch {
      if (stopped || current !== version) return;
      failed = true;
    } finally {
      if (!stopped && current === version) { loading = false; render(); if (!failed) queueCelebration(); }
    }
  }
  const returnToApp = () => { if (!root.hidden) void refresh(); };
  const invalidate = () => { version++; loading = false; stopMotion(); };
  const onActivated = () => { appActive = true; returnToApp(); };
  const onDeactivated = () => { appActive = false; invalidate(); };
  const onViewportChanged = event => {
    viewportStable = event?.isStateStable !== false;
    cancelStart();
    if (viewportStable) queueCelebration(); else stopMotion();
  };
  const onMotionChange = () => { stopMotion(); queueCelebration(); };
  const onVisibility = () => { if (root.hidden) invalidate(); else returnToApp(); };
  const onPageHide = event => { if (event.persisted) invalidate(); else stop(); };
  function stop() {
    stopped = true;
    stopMotion();
    panelObserver?.disconnect();
    intersectionObserver?.disconnect();
    motionPreference?.removeEventListener?.('change', onMotionChange);
    version++;
    root.removeEventListener('visibilitychange', onVisibility);
    hostWindow.removeEventListener('pageshow', returnToApp);
    hostWindow.removeEventListener('pagehide', onPageHide);
    telegram?.offEvent?.('activated', onActivated);
    telegram?.offEvent?.('deactivated', onDeactivated);
    telegram?.offEvent?.('viewportChanged', onViewportChanged);
    byId('retry').removeEventListener('click', refresh);
    unsubscribe();
  }
  const panelObserver = hostWindow.MutationObserver ? new hostWindow.MutationObserver(() => {
    if (readyForMotion()) queueCelebration(); else stopMotion();
  }) : null;
  const intersectionObserver = hostWindow.IntersectionObserver ? new hostWindow.IntersectionObserver(entries => {
    emblemInView = entries.some(entry => entry.isIntersecting && entry.intersectionRatio >= .9);
    if (emblemInView) queueCelebration(); else stopMotion();
  }, { threshold: .9 }) : null;
  const emblem = card.querySelector('.activity-fire');
  if (emblem) intersectionObserver?.observe(emblem);
  const profilePanel = root.getElementById('panel-profile');
  if (profilePanel) panelObserver?.observe(profilePanel, { attributes: true, attributeFilter: ['hidden'] });
  const profileContent = root.getElementById('profile-content');
  if (profileContent) panelObserver?.observe(profileContent, { attributes: true, attributeFilter: ['hidden'] });
  if (root.documentElement) panelObserver?.observe(root.documentElement, { attributes: true, attributeFilter: ['data-ui-pending'] });
  motionPreference?.addEventListener?.('change', onMotionChange);
  byId('retry').addEventListener('click', refresh);
  root.addEventListener('visibilitychange', onVisibility);
  hostWindow.addEventListener('pageshow', returnToApp);
  hostWindow.addEventListener('pagehide', onPageHide);
  telegram?.onEvent?.('activated', onActivated);
  telegram?.onEvent?.('deactivated', onDeactivated);
  telegram?.onEvent?.('viewportChanged', onViewportChanged);
  const unsubscribe = onLanguageChange(render);
  void refresh();
  return { refresh, stop };
}
