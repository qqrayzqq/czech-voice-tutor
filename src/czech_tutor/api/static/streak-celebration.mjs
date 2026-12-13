// Decorative deduplication lasts only for this open page, without identity or device storage.
export function createStreakCelebration() {
  const seen = new Set();
  return {
    consume(data, { reducedMotion = false } = {}) {
      if (
        data?.state !== 'active' ||
        !(data.streak_days > 0) ||
        !data.days?.some((day) => day.date === data.today && day.replies > 0)
      )
        return false;
      const marker = `${data.timezone}:${data.today}`;
      if (seen.has(marker)) return false;
      seen.add(marker);
      return !reducedMotion;
    },
  };
}

// Гасим скорость в каждой опорной точке, сохраняя исходные условия запуска.
export function streakEffect(node, selector) {
  const ease = 'cubic-bezier(.37,0,.63,1)';
  const wave = (values) =>
    values.map(([offset, transform, opacity = 1]) => ({ offset, transform, opacity, easing: ease }));
  const track = {
    '.activity-emblem': [
      [0, 'scale(1) rotate(0deg)'],
      [0.31, 'scale(1.065,1.09) rotate(-2deg)'],
      [0.54, 'scale(1.035,1.055) rotate(1deg)'],
      [0.75, 'scale(1.055,1.075) rotate(-1deg)'],
      [1, 'scale(1) rotate(0deg)'],
    ],
    '.activity-core': [
      [0, 'scale(1)'],
      [0.28, 'scale(.96,1.17)', 0.86],
      [0.53, 'scale(1.06,1.03)'],
      [0.73, 'scale(.96,1.19)', 0.87],
      [1, 'scale(1)'],
    ],
    '.activity-halo': [
      [0, 'scale(.85)', 0],
      [0.32, 'scale(1.32)', 0.82],
      [0.54, 'scale(1.17)', 0.45],
      [0.75, 'scale(1.26)', 0.68],
      [1, 'scale(1)', 0],
    ],
  }[selector];
  return track
    ? node.animate(wave(track), {
        duration: 2400,
        easing: 'linear',
        delay: selector === '.activity-core' ? 100 : 0,
      })
    : node.animate(
        [1, 1.045, 1].map((scale) => ({ transform: 'scale(' + scale + ')', easing: ease })),
        { duration: 1450, delay: 200 }
      );
}
