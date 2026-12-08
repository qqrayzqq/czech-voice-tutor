import { FeedbackError, loadFeedback, parseReplyId, feedbackPresentation, feedbackHeading } from './feedback-client.mjs';
import { initializeReplyTranslation, demoTranslation } from './feedback-translation.mjs';
import { initializePilotReport } from './pilot-report.mjs';
import { bindExplicitDisclosure, createVisibleEventTracker } from './pilot-client.mjs';
import { renderSourceTranscript } from './feedback-transcript.mjs';
import { initializeLocalization, setLanguage, getLanguage, t } from './localization.mjs';
import { initializeMiniApp, initialFeedbackTab, revealMiniApp, buildMiniAppLink } from './mini-app-ui.mjs';

initializeLocalization();
const byId = id => document.getElementById(id);
const telegram = initializeMiniApp();
const urlParams = new URLSearchParams(window.location.search);
const demo = urlParams.get('demo') === '1';
const trackOpen = createVisibleEventTracker({ initData: telegram?.initData, demo });
const tabs = [byId('corrections-tab'), byId('reply-tab')];
const panels = [byId('corrections-panel'), byId('reply-panel')];
let pending = false;
let currentFeedback = null;
let closeTranslation;
let reportController;

const demoFeedback = {
  reply_id: 1,
  source_type: 'voice',
  source_text: 'Včera jsem šel do obchodě s můj kamarád. Koupil jsem tři jablko.',
  reply_cs: demoTranslation.reply,
  note_ru: 'Предлог do отвечает на вопрос «куда?» и требует родительного падежа. После s в значении «вместе с» нужен творительный.',
  corrections: [
    { kind: 'error', original: 'do obchodě', corrected: 'do obchodu', explanation_ru: 'После предлога do нужен родительный падеж: do obchodu. Форма obchodě — местный падеж: v obchodě («в магазине»).' },
    { kind: 'error', original: 's můj kamarád', corrected: 's mým kamarádem', explanation_ru: '«С кем?» — творительный падеж. Меняются оба слова: můj → mým, kamarád → kamarádem.' },
    { kind: 'error', original: 'tři jablko', corrected: 'tři jablka', explanation_ru: 'После tři здесь нужна форма множественного числа: jablka. В сочетании koupil jsem tři jablka это винительный падеж, совпадающий по форме с именительным.' },
  ],
};

function updateNavigation(index = initialFeedbackTab(window.location.search, currentFeedback)) {
  const params = new URLSearchParams(window.location.search);
  params.set('lang', getLanguage());
  params.set('tab', index === 1 ? 'reply' : 'corrections');
  params.set('return_to', 'reply');
  const profileLink = buildMiniAppLink('profile.html', params.toString());
  byId('feedback-profile-link').href = `${profileLink}#profile`;
  byId('feedback-help-link').href = `${profileLink}#help`;
  const demoParams = new URLSearchParams({ demo: '1', lang: getLanguage() });
  byId('demo-link').href = `?${demoParams}`;
}

function syncTabHistory(index) {
  const source = new URLSearchParams(window.location.search);
  source.set('lang', getLanguage());
  source.set('tab', index === 1 ? 'reply' : 'corrections');
  const safe = new URLSearchParams(buildMiniAppLink('', source).split('?')[1]);
  const demoStates = ['clean', 'advice', 'clarification', 'not_evaluated', 'superseded'];
  if (safe.get('demo') === '1' && source.getAll('state').length === 1
    && demoStates.includes(source.get('state'))) safe.set('state', source.get('state'));
  try {
    // Replace this entry without adding tab clicks to Back or changing native scroll restoration.
    window.history?.replaceState(window.history.state, '', `?${safe}`);
  } catch {
    // A restricted WebView may deny history updates; the selected tab remains usable.
  }
}

function activateTab(index, focus = false) {
  closeTranslation?.();
  reportController?.setView(index === 0 ? 'corrections' : 'reply');
  tabs.forEach((tab, position) => {
    const selected = index === position;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    panels[position].hidden = !selected;
  });
  if (currentFeedback) {
    const heading = feedbackHeading(currentFeedback, index);
    byId('page-title').firstChild.textContent = t(heading.title);
    byId('page-description').textContent = t(heading.description);
    document.title = `${t(heading.title)} · Czech Voice Tutor`;
  }
  syncTabHistory(index);
  updateNavigation(index);
  if (focus) tabs[index].focus();
  recordVisibleTab();
}

function recordVisibleTab() {
  if (!currentFeedback || byId('feedback').hidden) return;
  const index = tabs.findIndex(tab => tab.getAttribute('aria-selected') === 'true');
  if (index < 0 || panels[index].hidden) return;
  const context = { reply_id: currentFeedback.reply_id };
  void trackOpen('feedback_opened', context);
  void trackOpen(index === 0 ? 'feedback_tab_opened' : 'answer_tab_opened', context);
}

function explanationDisclosure(element, label, source) {
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = label;
  summary.className = 'explanation-label';
  element.replaceWith(details);
  details.append(summary, element);
  bindExplicitDisclosure(details, () => {
    if (!panels[0].hidden) {
      void trackOpen('hint_opened', { reply_id: currentFeedback.reply_id, source });
    }
  });
  return details;
}

function renderFeedback(feedback) {
  currentFeedback = feedback;
  reportController = initializePilotReport({ replyId: feedback.reply_id, initData: telegram?.initData, demo });
  renderSourceTranscript(byId('source-transcript'), feedback);
  const { status, errors, advice, showNote } = feedbackPresentation(feedback);
  const translationElements = [];
  function renderCards(items, id, isAdvice) {
    const list = byId(id);
    list.replaceChildren();
    items.forEach(correction => {
      const card = byId('correction-template').content.cloneNode(true);
      card.querySelector('.correction-card').classList.toggle('advice-card', isAdvice);
      card.querySelector('.correction-heading').hidden = !isAdvice;
      card.querySelector('.correction-heading').textContent = t('Совет · не ошибка');
      card.querySelector('.original .phrase-label').textContent = t('БЫЛО');
      card.querySelector('.corrected .phrase-label').textContent = t('ЛУЧШЕ');
      card.querySelector('.explanation-label').textContent = t('Почему так');
      const index = feedback.corrections.indexOf(correction);
      for (const [field, text] of [
        ['original', correction.original], ['corrected', correction.corrected],
        ['explanation', correction.explanation_ru],
      ]) {
        const element = card.querySelector(`.${field} p`);
        element.textContent = text;
        translationElements.push({ element, text, source: `correction.${index}.${field}`,
          latinOnly: field === 'explanation' });
      }
      const explanation = card.querySelector('.explanation');
      const paragraph = explanation.querySelector('p');
      paragraph.lang = feedback.feedback_language || 'ru';
      const details = explanationDisclosure(paragraph, t('Почему так'), `correction.${index}.explanation`);
      explanation.querySelector('.explanation-label').remove();
      // Keep the existing spacing while making reading the explanation explicit.
      details.querySelector('summary').className = 'explanation-label';
      list.append(card);
    });
  }
  renderCards(errors, 'correction-list', false);
  renderCards(advice, 'advice-list', true);
  byId('advice-section').hidden = !advice.length;
  byId('corrections-count').textContent = errors.length;
  byId('corrections-count').hidden = status !== 'evaluated';
  byId('correction-summary').hidden = !errors.length;
  const emptyStates = {
    not_evaluated: ['Не оценивалось', 'В этом ответе нет оценки правильности твоей фразы.'],
    clarification: ['Нужно уточнение', 'Бот уточняет смысл. Эта фраза пока не оценивалась.'],
    superseded: ['Оценка отозвана', 'Прежние исправления скрыты: распознавание или смысл фразы были уточнены.'],
  };
  byId('empty-state').hidden = status === 'evaluated';
  if (emptyStates[status]) {
    const [title, description] = emptyStates[status];
    byId('empty-title').textContent = t(title);
    byId('empty-description').textContent = t(description);
  }
  byId('reply-text').textContent = feedback.reply_cs;
  byId('reply-empty').hidden = Boolean(feedback.reply_cs.trim());
  byId('note-text').textContent = feedback.note_ru;
  byId('note-text').lang = feedback.feedback_language || 'ru';
  byId('note-card').hidden = !showNote;
  if (showNote) {
    translationElements.push({ element: byId('note-text'), text: feedback.note_ru,
      source: 'note', latinOnly: true });
    if (byId('note-text').parentElement.tagName !== 'DETAILS') {
      const label = byId('note-card').querySelector('h2');
      explanationDisclosure(byId('note-text'), label.textContent, 'note');
      label.hidden = true;
    }
  }
  if (demo || feedback.translation_available) {
    closeTranslation = initializeReplyTranslation({ feedback, initData: telegram?.initData, demo,
      elements: translationElements });
  }
  const explanationLanguage = feedback.feedback_language || 'ru';
  byId('explanation-language').textContent = t(explanationLanguage === 'uk'
    ? 'Язык сохранённого объяснения: украинский' : 'Язык сохранённого объяснения: русский');
  byId('explanation-language').hidden = explanationLanguage === getLanguage()
    || !(errors.length || advice.length || showNote);
  byId('feedback').hidden = false;
  activateTab(initialFeedbackTab(window.location.search, feedback));
}

const errors = {
  'missing-auth': ['Открой разбор из Telegram', 'Нажми кнопку разбора под ответом бота. Так мы сможем показать именно твои исправления.'],
  unauthorized: ['Нужно открыть разбор заново', 'Доступ не подтверждён или время сессии истекло. Закрой это окно и открой разбор ещё раз из чата с ботом.'],
  'invalid-id': ['В ссылке не хватает ответа', 'Открой разбор по кнопке под нужным сообщением бота.'],
  'not-found': ['Этот разбор недоступен', 'Ответ не найден или принадлежит другому пользователю. Вернись в чат и выбери своё сообщение.'],
  unavailable: ['Разбор пока недоступен', 'Не удалось загрузить исправления. Попробуй ещё раз немного позже.'],
  network: ['Не удалось подключиться', 'Проверь интернет и попробуй загрузить разбор ещё раз.'],
  timeout: ['Загрузка заняла больше времени', 'Сервер не успел ответить. Попробуй ещё раз через несколько секунд.'],
  'invalid-response': ['Не удалось прочитать разбор', 'Ответ сервера пришёл в неожиданном формате. Попробуй загрузить его ещё раз.'],
};

function renderError(error) {
  const code = error instanceof FeedbackError ? error.code : 'unavailable';
  const [title, description] = errors[code] || errors.unavailable;
  byId('error-title').textContent = t(title);
  byId('error-description').textContent = t(description);
  byId('retry-button').hidden = !['unavailable', 'network', 'timeout', 'invalid-response'].includes(code);
  byId('demo-link').hidden = code !== 'missing-auth' || Boolean(telegram?.initData);
  byId('error-state').hidden = false;
}

async function start() {
  if (pending) return;
  pending = true;
  byId('feedback').hidden = true;
  byId('error-state').hidden = true;
  byId('loading-state').hidden = false;
  byId('main-content').setAttribute('aria-busy', 'true');
  try {
    if (demo) {
      const state = new URLSearchParams(window.location.search).get('state');
      const data = structuredClone(demoFeedback);
      data.feedback_language = 'ru';
      data.translation_sentences = demoTranslation.sentences;
      data.feedback_status = ['clarification', 'not_evaluated', 'superseded'].includes(state) ? state : 'evaluated';
      if (state === 'clean') { data.corrections = []; data.note_ru = ''; }
      if (state === 'advice') {
        data.corrections = [{ original: 'To je moc dobré.', corrected: 'To je výborné.',
          explanation_ru: 'Оба варианта правильные; výborné — более выразительный вариант.', kind: 'advice' }];
        data.note_ru = '';
      }
      renderFeedback(data);
    } else {
      if (!telegram?.initData) throw new FeedbackError('missing-auth');
      const replyId = parseReplyId(window.location.search);
      const feedback = await loadFeedback(replyId, telegram.initData);
      // Apply locale and final tab in one turn, before revealing any UI.
      setLanguage(feedback.interface_language);
      renderFeedback(feedback);
    }
  } catch (error) {
    renderError(error);
  } finally {
    pending = false;
    byId('loading-state').hidden = true;
    byId('main-content').setAttribute('aria-busy', 'false');
    updateNavigation();
    revealMiniApp();
    recordVisibleTab();
  }
}

tabs.forEach((tab, index) => {
  tab.addEventListener('click', () => activateTab(index));
  tab.addEventListener('keydown', event => {
    const keys = ['ArrowRight', 'ArrowLeft', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    const target = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
      : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    activateTab(target, true);
  });
});
document.addEventListener('visibilitychange', recordVisibleTab);
byId('retry-button').addEventListener('click', start);
byId('demo-badge').hidden = !demo;
start();
