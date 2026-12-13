import { getLanguage, t } from './localization.mjs';

const local = (ru, uk, en) => ({ ru, uk, en })[getLanguage()] || ru;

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

export function buildTranscriptUncertainty(feedback) {
  const empty = { status: null, ranges: [], listTruncated: null };
  const metadata = feedback?.speech_uncertainty;
  if (feedback?.source_type !== 'voice' || feedback.feedback_status === 'superseded'
    || typeof feedback.source_text !== 'string' || !feedback.source_text
    || !metadata || !['uncertain', 'unmapped'].includes(metadata.status)
    || !Array.isArray(metadata.words)
    || (metadata.list_truncated !== null && typeof metadata.list_truncated !== 'boolean')) return empty;

  if (metadata.status === 'unmapped') {
    return metadata.words.length ? empty : { ...empty, status: 'unmapped', listTruncated: metadata.list_truncated };
  }
  if (!metadata.words.length) return empty;
  // Match Python's Unicode whitespace used by the server's word positions.
  const sourceWords = [...feedback.source_text.matchAll(/[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/gu)];
  const positions = new Set();
  const ranges = [];
  for (const word of metadata.words) {
    if (!word || !Number.isSafeInteger(word.position) || word.position <= 0
      || typeof word.text !== 'string' || !word.text || positions.has(word.position)) return empty;
    const sourceWord = sourceWords[word.position - 1];
    if (!sourceWord || sourceWord[0] !== word.text) return empty;
    positions.add(word.position);
    ranges.push({ start: sourceWord.index, end: sourceWord.index + word.text.length, text: word.text });
  }
  return { status: 'uncertain', ranges: ranges.sort((left, right) => left.start - right.start),
    listTruncated: metadata.list_truncated };
}

export function renderSourceTranscript(element, feedback) {
  if (!element) return;
  const source = buildTranscriptChanges(feedback);
  const { sourceText } = source;
  const uncertainty = buildTranscriptUncertainty(feedback);
  const changes = source.changes.filter(change => !uncertainty.ranges.some(word =>
    change.start < word.end && word.start < change.end));
  const unplacedCount = source.unplacedCount + source.changes.length - changes.length;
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

  let explanation;
  let uncertaintyDetails;
  if (uncertainty.status) {
    uncertaintyDetails = node('details', 'source-transcript__uncertainty');
    const summary = node('summary', 'source-transcript__uncertainty-summary', local(
      'Проверь распознанный текст', 'Перевір розпізнаний текст', 'Check the transcript'));
    explanation = node('p', 'source-transcript__uncertainty-explanation', uncertainty.ranges.length
      ? local('Подчёркнутые слова могли распознаться неточно. Это не ошибка в твоём чешском.',
        'Підкреслені слова могли розпізнатися неточно. Це не помилка у твоїй чеській.',
        'Underlined words may have been misheard. This is not a Czech mistake.')
      : local('Некоторые слова могли распознаться неточно. Проверь текст своей записи.',
        'Деякі слова могли розпізнатися неточно. Перевір текст свого запису.',
        'Some words may have been misheard. Check the text of your recording.'));
    explanation.id = `${element.id || 'source-transcript'}-uncertainty-explanation`;
    uncertaintyDetails.append(summary, explanation);
    element.append(uncertaintyDetails);
  }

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
  const annotations = [...changes, ...uncertainty.ranges].sort((left, right) => left.start - right.start);
  for (const change of annotations) {
    text.append(sourceText.slice(cursor, change.start));
    if (change.text !== undefined) {
      const word = node('button', 'source-transcript__uncertain-word');
      word.append(node('span', 'source-transcript__uncertain-label', change.text));
      word.setAttribute('type', 'button');
      word.setAttribute('aria-describedby', explanation.id);
      word.setAttribute('aria-label', `${change.text} — ${t('Возможно, расслышано неточно')}`);
      const explain = () => { uncertaintyDetails.open = true; };
      word.addEventListener('focus', explain);
      word.addEventListener('click', explain);
      text.append(word);
      cursor = change.end;
      continue;
    }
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
