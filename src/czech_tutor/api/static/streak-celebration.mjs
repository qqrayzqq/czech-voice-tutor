// This identity scopes a cosmetic device cache only. API authentication remains initData.
export function createStreakCelebration({ telegram, storage } = {}) {
  let key;
  try {
    const user = JSON.parse(new URLSearchParams(telegram?.initData).get('user'));
    if (Number.isSafeInteger(user?.id) && user.id > 0) key = `cvt:practice-fire:v1:${user.id}`;
  } catch {}
  const seen = new Set();
  return {
    consume(data, { reducedMotion = false } = {}) {
      if (data?.state !== 'active' || !(data.streak_days > 0)
        || !data.days?.some(day => day.date === data.today && day.replies > 0)) return false;
      const marker = `${data.timezone}:${data.today}`;
      if (seen.has(marker)) return false;
      seen.add(marker);
      if (key) {
        try {
          if (storage?.getItem(key) === marker) return false;
          storage?.setItem(key, marker);
        } catch { /* A blocked device cache must not break the profile. */ }
      }
      return !reducedMotion;
    },
  };
}
