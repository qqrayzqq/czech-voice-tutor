import { t } from './localization.mjs';

export function buildTranscriptChanges(feedback) {
  const sourceText = typeof feedback?.source_text === 'string' ? feedback.source_text : '';
  const result = { sourceText, changes: [], unplacedCount: 0 };
  if (!sourceText || feedback?.feedback_status !== 'evaluated') return result;

  const candidates = [];
  for (const correction of Array.isArray(feedback.corrections) ? feedback.corrections : []) {
    if (correction?.kind !== 'error') continue;
    const { original, corrected } = correction;
    if (original === corrected) continue;
    if (typeof original !== 'string' || !original || typeof corrected !== 'string' || !corrected) {
      result.unplacedCount++;
      continue;
    }
    const start = sourceText.indexOf(original);
    if (start < 0 || sourceText.indexOf(original, start + 1) >= 0) {
      result.unplacedCount++;
      continue;
    }
    candidates.push({ start, end: start + original.length, original, corrected });
  }

  result.changes = candidates.filter((candidate, index) => {
    const overlaps = candidates.some((other, otherIndex) => index !== otherIndex
      && candidate.start < other.end && other.start < candidate.end);
    if (overlaps) result.unplacedCount++;
    return !overlaps;
  }).sort((left, right) => left.start - right.start);
  return result;
}

export function renderSourceTranscript(element, feedback) {
  if (!element) return;
  const { sourceText, changes, unplacedCount } = buildTranscriptChanges(feedback);
  element.replaceChildren();
  element.hidden = !sourceText;
  if (!sourceText) return;

  const document = element.ownerDocument;
  const node = (tag, className, text) => {
    const child = document.createElement(tag);
    child.className = className;
    if (text !== undefined) child.textContent = text;
    return child;
  };
  element.classList.add('source-transcript');
  const heading = node('h2', 'source-transcript__heading',
    t(feedback.source_type === 'voice' ? 'Расшифровка голосового' : 'Твоя реплика'));
  heading.id = `${element.id || 'source-transcript'}-heading`;
  element.setAttribute('aria-labelledby', heading.id);
  element.append(heading);

  if (changes.length) {
    const legend = node('p', 'source-transcript__legend');
    legend.setAttribute('aria-hidden', 'true');
    legend.append(node('span', 'source-transcript__old', t('Было')), ' → ',
      node('span', 'source-transcript__new', t('Исправление')));
    element.append(legend);
  }

  const text = node('p', 'source-transcript__text');
  text.setAttribute('translate', 'no');
  text.setAttribute('dir', 'auto');
  let cursor = 0;
  for (const change of changes) {
    text.append(sourceText.slice(cursor, change.start));
    const pair = node('span', 'source-transcript__change');
    pair.append(node('span', 'source-transcript__sr', `${t('Было:')} `),
      node('del', 'source-transcript__old', change.original),
      node('span', 'source-transcript__sr', ` ${t('Исправление:')} `),
      node('ins', 'source-transcript__new', change.corrected));
    text.append(pair);
    cursor = change.end;
  }
  text.append(sourceText.slice(cursor));
  element.append(text);

  if (unplacedCount) {
    element.append(node('p', 'source-transcript__note', t(changes.length
      ? 'Остальные исправления — в карточках ниже.' : 'Исправления — в карточках ниже.')));
  }
}
