import { localTranslation, collectSets, lookup, searchText, batches, levels, suggestedSets, matchesSet } from './learning-sets.mjs';
import { exampleParts } from './learning-examples.mjs';
import { clips, collection } from './assets/cs-clips.mjs';
import { getLanguage } from './localization.mjs';
import { learningClient } from './learning-client.mjs';

const audioKey = (text) =>
  text
    .trim()
    .normalize('NFC')
    .toLowerCase()
    .replace(/[.?!…]+$/u, '');
const pronunciation = new Map(
  Object.entries(clips).map(([term, [start, end, stop = end]]) => [audioKey(term), [start, stop]])
);
const l = (ru, uk, en) => ({ ru, uk, en })[getLanguage()];
const cardsTitle = () => l('Карточки', 'Картки', 'Cards');
const addTitle = () => l('Добавить карточку', 'Додати картку', 'Add card');
const retryTitle = () => l('Попробовать ещё раз', 'Спробувати ще раз', 'Try again');
const permissionsTitle = () => l('Данные и конфиденциальность', 'Дані й конфіденційність', 'Privacy and data');
const byId = (id) => document.getElementById(id);
function tag(name, cls, text) {
  const node = document.createElement(name);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', './assets/icons.svg#' + name);
  svg.append(use);
  return svg;
}
function button(label, fn, cls = 'lc-action') {
  const el = tag('button', cls, label);
  el.type = 'button';
  el.addEventListener('click', fn);
  return el;
}
function panel(...nodes) {
  const el = tag('section', 'lc-panel');
  el.append(...nodes);
  return el;
}
function row(title, subtitle, fn, symbol) {
  const el = button('', fn, 'lc-row');
  if (symbol) el.append(icon(symbol));
  const label = tag('span', null, title);
  if (subtitle) label.append(tag('small', null, subtitle));
  el.append(label, icon('chevron-right'));
  return el;
}
function cs(text, cls = 'lc-term') {
  const el = tag('p', cls, text);
  el.lang = 'cs';
  return el;
}
function note(text) {
  return tag('p', 'lc-note', text);
}
function permissionLink() {
  const link = tag('a', 'lc-alt', permissionsTitle());
  link.href = './permissions.html?lang=' + getLanguage();
  return link;
}
function errorText(code) {
  switch (code) {
    case '401':
      return l(
        'Открой приложение заново из чата.',
        'Відкрий застосунок знову з чату.',
        'Reopen the app from chat.'
      );
    case 'privacy_permission_required':
      return l(
        'Проверь разрешения на практику.',
        'Перевір дозволи на практику.',
        'Check your practice permissions.'
      );
    case '403':
      return l(
        'Нет доступа к этому действию.',
        'Немає доступу до цієї дії.',
        'You cannot access this action.'
      );
    case 'no_cards':
      return l(
        'Нет карточек для этого задания.',
        'Немає карток для цього завдання.',
        'No cards for this exercise.'
      );
    case '404':
    case '409':
      return l(
        'Данные изменились. Открой карточки заново.',
        'Дані змінилися. Відкрий картки знову.',
        'Data changed. Reopen your cards.'
      );
    case '422':
      return l(
        'Проверь заполненные поля и выделенный фрагмент.',
        'Перевір поля й виділений уривок.',
        'Check the fields and selected text.'
      );
    case '429':
      return l(
        'Лимит исчерпан. Попробуй позже.',
        'Ліміт вичерпано. Спробуй пізніше.',
        'Limit reached. Try later.'
      );
    case 'trial_limit':
      return l('Тестовый бюджет закончился. Слова можно сохранять и повторять вручную.', 'Тестовий бюджет закінчився. Слова можна зберігати й повторювати вручну.', 'The test budget is used up. You can still save and review words manually.');
    case 'example_daily_limit':
      return l('Новый пример можно создать завтра.', 'Новий приклад можна створити завтра.', 'You can generate another example tomorrow.');
    case 'example_unavailable':
      return l('Не получилось придумать пример. Можно ввести свой.', 'Не вдалося створити приклад. Введи свій.', 'Could not generate an example. You can enter your own.');
    case 'translation_daily_limit':
      return l('На сегодня переводы закончились. Введи вручную.', 'На сьогодні переклади закінчилися. Введи вручну.', 'No translations left today. Enter one manually.');
    case 'translation_budget':
      return l('Перевод временно недоступен. Введи вручную.', 'Переклад тимчасово недоступний. Введи вручну.', 'Translation is temporarily unavailable. Enter one manually.');
    case 'translation_unavailable':
      return l(
        'Перевод недоступен. Введи значение вручную.',
        'Переклад недоступний. Введи значення вручну.',
        'Translation unavailable. Enter the meaning yourself.'
      );
    case 'audio_pending':
      return l('Озвучка готовится. Попробуй ещё раз.', 'Озвучення готується. Спробуй ще раз.', 'Audio is being prepared. Try again.');
    case 'audio_unavailable':
      return l(
        'Звук сейчас недоступен.',
        'Звук зараз недоступний.',
        'Audio is unavailable right now.'
      );
    default:
      return l(
        'Нет подтверждения от сервера. Попробуй ещё раз.',
        'Немає підтвердження від сервера. Спробуй ще раз.',
        'No confirmation from the server. Try again.'
      );
  }
}

// A view in the existing page. History contains no text, server ids or credentials.
export function initializeLearning(telegram, profile = false, getLevel = () => null) {
  const request = learningClient(telegram?.initData);
  async function api(...args) {
    const active = epoch;
    const write = profile && Boolean(args[1]);
    if (write) invalidate();
    try {
      const response = await request(...args);
      if (active !== epoch) throw Error('cancelled');
      return response;
    } finally {
      if (write) invalidate();
    }
  }
  const main = byId('main-content');
  const root = document.querySelector?.('[data-learning]');
  if (!root) return null;
  let state,
    epoch = 0,
    pending = false,
    previousFocus,
    position,
    origin,
    audio,
    audioContext,
    audioSource,
    sequence = 0;
  const notice = tag('div', 'lc-status');
  notice.setAttribute('role', 'status');
  const content = tag('div', 'lc-stack');
  const heading = tag('h1');
  heading.tabIndex = -1;
  let goBack = () => history.back();
  function backAction() {
    if (!pending) goBack();
  }
  const back = button('', backAction, 'lc-back');
  back.append(icon('arrow-left'));
  const toolbar = tag('div', 'lc-toolbar');
  const add = button(
    '',
    () => {
      if (!pending) edit({});
    },
    'lc-add'
  );
  root.append(toolbar, notice, content);
  root.addEventListener('learning-back', backAction);
  function stop() {
    sequence++;
    if (audioSource) {
      audioSource.onended = null;
      audioSource.stop();
      audioSource.disconnect();
      audioSource = null;
    }
    if (audioContext) {
      void audioContext.close().catch(() => {});
      audioContext = null;
    }
    if (audio) {
      audio.onended = null;
      audio.onerror = null;
      audio.pause();
      URL.revokeObjectURL(audio.src);
      audio.removeAttribute('src');
      audio.load();
      audio = null;
    }
    document
      .querySelectorAll('.lc-speaker[aria-pressed=true]')
      .forEach((x) => x.setAttribute('aria-pressed', 'false'));
  }
  // Unfinished manual cards live only in this open Mini App, never in storage or URLs.
  let manualDraft;
  let exampleResetTimer;
  function close() {
    if (root.hidden) return;
    clearTimeout(exampleResetTimer);
    stop();
    epoch++;
    pending = false;
    toolbar.inert = false;
    content.inert = false;
    content.removeAttribute('aria-busy');
    root.hidden = true;
    root.removeAttribute('data-learning-open');
    main.hidden = false;
    content.replaceChildren();
    notice.replaceChildren();
    if (!profile) {
      telegram?.BackButton?.hide();
      window.scrollTo(0, position);
      previousFocus?.focus({ preventScroll: true });
      root.dispatchEvent(new Event('learning-closed', { bubbles: true }));
    }
  }
  function open() {
    if (!root.hidden) return;
    stop();
    previousFocus = document.activeElement;
    position = scrollY;
    if (!profile) history.pushState({ ...history.state, learning: true }, '');
    main.hidden = true;
    root.hidden = false;
    root.dataset.learningOpen = '';
    telegram?.BackButton?.show();
  }
  function page(title, parent = () => history.back()) {
    clearTimeout(exampleResetTimer);
    stop();
    goBack = parent;
    heading.textContent = title;
    root.dataset.view = '';
    back.hidden = false;
    root.removeAttribute('data-cards-home');
    toolbar.replaceChildren(back, heading, add);
    add.hidden = true;
    add.textContent = l('+ Слово', '+ Слово', '+ Word');
    back.setAttribute('aria-label', l('Назад', 'Назад', 'Back'));
    notice.replaceChildren();
    content.replaceChildren();
    window.scrollTo(0, 0);
    if (pending) focusAfterLoad = heading;
    else heading.focus({ preventScroll: true });
  }
  window.addEventListener('pagehide', stop);
  if (!profile) window.addEventListener('popstate', close);
  if (!profile)
    telegram?.BackButton?.onClick?.(() => {
      if (!root.hidden) backAction();
    });
  document.addEventListener('keydown', (e) => {
    if (!e.defaultPrevented && e.key === 'Escape' && !root.hidden) {
      e.preventDefault();
      backAction();
    }
  });
  let generation = 0, focusAfterLoad;
  async function load() {
    const mark = ++generation;
    const snapshot = await api('state');
    if (mark !== generation) return;
    if (!Array.isArray(snapshot.cards) || !snapshot.progress)
      throw Error('invalid-response');
    state = snapshot;
  }
  // One open Mini App only. Never reuse commands, feedback selections or drafts.
  let home, catalog;
  function invalidate() {
    window.dispatchEvent(new Event('cvt-learning-change'));
  }
  if (profile) {
    const forget = () => { home = undefined; };
    window.addEventListener('cvt-learning-change', forget);
    window.addEventListener('pagehide', forget);
    document.addEventListener('visibilitychange', () => { if (document.hidden) forget(); });
    telegram?.onEvent?.('deactivated', forget);
  }
  function homeKey() {
    return JSON.stringify([getLanguage(), getLevel()]);
  }
  function readHome() {
    const key = homeKey();
    if (home?.key === key && home.pending) return home;
    const language = getLanguage();
    if (catalog?.language !== language) {
      // The catalog contains editorial material only. Both GETs enforce access server-side.
      const entry = { language };
      entry.promise = request('catalog').then(data => {
        if (!Array.isArray(data.topics)) throw Error('invalid-response');
        return collectSets(data.topics, language);
      }).catch(error => {
        if (catalog === entry) catalog = undefined;
        throw error;
      });
      catalog = entry;
    }
    const next = { key };
    home = next;
    next.pending = Promise.all([request('state'), catalog.promise]).then(([snapshot, sets]) => {
      if (!Array.isArray(snapshot.cards) || !snapshot.progress) throw Error('invalid-response');
      if (!snapshot.permission || snapshot.text_permission === false) throw Error('privacy_permission_required');
      Object.assign(next, { snapshot, sets, at: Date.now(), pending: null });
    }).catch(error => {
      if (home === next) home = undefined;
      throw error;
    });
    return next;
  }
  function showHome(entry) {
    state = entry.snapshot;
    groups = entry.sets;
    showSets();
  }
  async function run(task, delay = 400) {
    if (pending) return;
    const token = epoch;
    pending = true;
    focusAfterLoad = document.activeElement;
    content.inert = true;
    toolbar.inert = true;
    content.setAttribute('aria-busy', 'true');
    notice.replaceChildren();
    const waiting = setTimeout(() => {
      if (token === epoch) notice.textContent = l('Загрузка…', 'Завантаження…', 'Loading…');
    }, delay);
    try {
      await task();
      if (token === epoch && notice.textContent === l('Загрузка…', 'Завантаження…', 'Loading…'))
        notice.replaceChildren();
    } catch (error) {
      if (token !== epoch) return;
      if (profile && ['401', '403', 'privacy_permission_required'].includes(error.message)) {
        invalidate();
        page(cardsTitle());
        if (error.message === 'privacy_permission_required') return requestPermission();
      }
      notice.textContent = errorText(error.message);
      if (error.message === 'privacy_permission_required') notice.append(permissionLink());
      else if (['409', '404', 'no_cards'].includes(error.message))
        notice.append(button(cardsTitle(), () => launch('cards'), 'lc-alt'));
      else if (!['401', '403', '422', 'trial_limit', 'example_daily_limit'].includes(error.message))
        notice.append(button(retryTitle(), () => run(task), 'lc-alt'));
      notice.scrollIntoView({ block: 'nearest' });
    } finally {
      clearTimeout(waiting);
      if (token === epoch) {
        pending = false;
        toolbar.inert = false;
        content.inert = false;
        content.removeAttribute('aria-busy');
        if (root.contains(focusAfterLoad)) focusAfterLoad.focus({ preventScroll: true });
        focusAfterLoad = null;
      }
    }
  }
  function launch(key, draft) {
    open();
    origin = { key, draft };
    const token = epoch;
    if (profile && !draft) {
      const age = home?.key === homeKey() ? Date.now() - home.at : Infinity;
      const preview = age >= 0 && age < 120000;
      if (preview) {
        showHome(home);
        const due = Date.parse(state.next_due_at);
        if (age < 30000 && !(due > home.at && due <= Date.now())) return;
      } else page(cardsTitle());
      // A late response can satisfy a second visit, but cannot paint a closed view.
      return run(async () => {
        try {
          while (token === epoch) {
            const entry = readHome();
            await entry.pending;
            if (token !== epoch) return;
            if (entry === home && entry.key === homeKey()) return showHome(entry);
            if (document.hidden) throw Error('cancelled');
          }
        } catch (error) {
          // A failed refresh must not re-enable a stale review or import.
          if (token === epoch && preview) page(cardsTitle());
          throw error;
        }
      }, preview ? 1200 : 400);
    }
    page(draft ? addTitle() : cardsTitle());
    run(async () => {
      await load();
      if (token !== epoch) return;
      if (!state.permission || state.text_permission === false) return requestPermission();
      if (draft) {
        if (!draft.range) return edit(draft);
        // Share the in-flight selection lookup with a fast tap on Add.
        const resolved = (await draft.lookup) || (await api('drafts/resolve', draft.range));
        if (token === epoch)
          return edit({
            ...resolved,
            translation: resolved.translation || draft.translation,
            edited: resolved.edited === true || (!resolved.translation && Boolean(draft.translation)),
            range: draft.range,
          });
      }
      groups = collectSets((await api('catalog')).topics, getLanguage());
      showSets();
    });
  }
  function showSets() {
    const level = (getLevel() || state.level || 'A1').toUpperCase();
    if (profileLevel !== level || !selectedLevel) {
      profileLevel = level;
      selectedLevel = groups.some((group) => group.level === level) ? level : level === 'C2' ? 'C1' : 'A1';
    }
    deck();
  }
  function requestPermission() {
    page(cardsTitle());
    const backToChat = button(l('В чат', 'До чату', 'Back to chat'), () => telegram?.close());
    content.append(panel(note(l(
      'Начни занятия в чате, затем возвращайся к своим словам.',
      'Почни заняття в чаті, потім повертайся до своїх слів.',
      'Start practising in chat, then come back to your words.'
    )), backToChat));
  }
  let collectionBlob;
  const recordings = new Map();
  function personalAudio(item) {
    const key = JSON.stringify([item.id, item.target_cs]);
    if (!recordings.has(key)) {
      // The server owns the audio cache and rechecks ownership/permissions on each play.
      const job = request('pronunciation', { card_id: item.id }).finally(() => recordings.delete(key));
      recordings.set(key, job);
    }
    return recordings.get(key);
  }

  function speaker(item, target) {
    const localStatus = !target;
    target ||= tag('div', 'lc-audio-status');
    target.setAttribute('role', 'status');
    function showFailure(message) {
      if (localStatus && !target.isConnected) {
        const line = el.closest('.lc-word, .lc-line');
        if (line) line.after(target);
        else el.parentElement?.append(target);
      }
      target.replaceChildren(tag('span', null, message), button(retryTitle(), () => el.click(), 'lc-link'));
      target.scrollIntoView({ block: 'nearest' });
    }
    const clip = pronunciation.get(audioKey(item.target_cs));
    if (!clip && (!state?.card_speech || !item.id)) return document.createDocumentFragment();
    const el = button(
      '',
      async () => {
        const playing = el.getAttribute('aria-pressed') === 'true';
        stop();
        target.replaceChildren();
        if (playing) return;
        const token = sequence;
        el.setAttribute('aria-pressed', 'true');
        const finish = () => {
          if (token === sequence) stop();
        };
        const fail = () => {
          if (token !== sequence) return;
          stop();
          showFailure(l(
            'Не удалось воспроизвести. Попробуй ещё раз.',
            'Не вдалося відтворити. Спробуй ще раз.',
            'Could not play audio. Try again.'
          ));
        };
        try {
          let blob;
          if (!clip) {
            el.setAttribute('aria-busy', 'true');
            try {
              blob = await personalAudio(item);
            } finally {
              el.removeAttribute('aria-busy');
            }
          } else {
            collectionBlob ??= fetch(collection, { credentials: 'omit', redirect: 'error' })
              .then((r) => {
                if (!r.ok) throw Error('audio');
                return r.blob();
              })
              .catch((error) => {
                collectionBlob = null;
                throw error;
              });
            blob = (await collectionBlob).slice(...clip, 'audio/mpeg');
          }

          if (token !== sequence) return;
          audio = new Audio(URL.createObjectURL(blob));
          audio.onended = finish;
          try {
            await audio.play();
          } catch (error) {
            if (token !== sequence) return;
            // WebKit can reject a valid MP3 Blob URL. Decode the same bytes
            // locally; keep CSP intact and never request another recording.
            const Context = window.AudioContext || window.webkitAudioContext;
            if (error.name !== 'NotSupportedError' || !Context) throw error;
            URL.revokeObjectURL(audio.src);
            audio.removeAttribute('src');
            audio.load();
            audio = null;
            const context = audioContext = new Context();
            await context.resume();
            const buffer = await context.decodeAudioData(await blob.arrayBuffer());
            if (token !== sequence) return;
            audioSource = context.createBufferSource();
            audioSource.buffer = buffer;
            audioSource.connect(context.destination);
            audioSource.onended = finish;
            audioSource.start();
          }
          if (token === sequence && audio) audio.onerror = fail;
        } catch (error) {
          if (token !== sequence) return;
          fail();
          if (!clip) showFailure(errorText(error.message === '429' ? 'audio_unavailable' : error.message));
        }
      },
      'lc-speaker'
    );
    el.append(icon('volume-2'));
    el.setAttribute('aria-pressed', 'false');
    el.setAttribute('aria-label', l('Послушать', 'Послухати', 'Listen') + ' · ' + item.target_cs);
    return el;
  }

  function summary(card) {
    const line = tag('div', 'lc-line');
    line.append(cs(card.target_cs), speaker(card));
    const translation = tag('p', null, card.translation);
    translation.lang = card.language;
    const box = panel(line, translation);
    box.append(example(card));
    if (card.grammar && getLanguage() === 'ru') box.append(note(card.grammar));
    return box;
  }
  let selectedLevel, profileLevel;
  let groups = [],
    selectedTab = 0,
    query = '';
  const active = () => state.cards.filter((c) => c.status === 'active');
  const wordsTitle = () => l('Мои слова', 'Мої слова', 'My words');
  const setsTitle = () => l('Наборы', 'Набори', 'Sets');
  const dueTitle = () => l('К повторению', 'До повторення', 'Due now');
  const tabs = () => [
    l('Все', 'Усі', 'All'),
    l('Учу', 'Вчу', 'Learning'),
    l('Выучено', 'Вивчено', 'Learned'),
  ];
  const matchesTab = (card, index) => index === 0 || Boolean(card.known) === (index === 2);
  const fraction = (value, total) => value + l(' из ', ' з ', ' of ') + total;
  function art(name) {
    const svg = icon(name);
    svg.setAttribute('class', 'lc-art');
    svg.querySelector('use').setAttribute('href', './assets/learning.svg#' + name);
    return svg;
  }
  function meter(value, max) {
    const bar = tag('progress', 'lc-meter');
    bar.max = max;
    bar.value = value;
    bar.setAttribute('aria-label', fraction(value, max));
    return bar;
  }
  function segment(cards, selected) {
    const group = tag('div', 'lc-tabs');
    tabs().forEach((label, i) => {
      const tab = button(
        '',
        () => {
          if (selected == null) {
            query = '';
          }
          selectedTab = i;
          words();
        },
        'lc-tab'
      );
      if (selected != null) tab.setAttribute('aria-pressed', String(selected === i));
      tab.append(tag('strong', null, cards.filter((c) => matchesTab(c, i)).length), tag('span', null, label));
      group.append(tab);
    });
    return group;
  }
  function deck() {
    if (!profile && !groups.length) {
      launch('cards');
      return;
    }
    page(cardsTitle());
    back.hidden = profile;
    root.dataset.cardsHome = '';
    add.hidden = false;
    const cards = active();
    const due = cards
      .filter((c) => c.due)
      .sort(
        (a, b) => Number(a.phase === 'new') - Number(b.phase === 'new') || a.due_at.localeCompare(b.due_at)
      );
    const top = tag('div', 'lc-hero' + (due.length ? '' : ' lc-hero-upcoming'));
    const copy = tag('div');
    copy.append(
      tag(
        'span',
        null,
        due.length
          ? dueTitle()
          : cards.length
            ? l('Сейчас повторений нет', 'Зараз повторень немає', 'No cards due right now')
            : l('Начни с набора', 'Почни з набору', 'Start with a set')
      )
    );
    if (due.length) copy.prepend(tag('strong', null, due.length));
    if (!due.length && state.next_due_at && Number.isFinite(Date.parse(state.next_due_at))) {
      copy.append(note(l('Следующий повтор карточек: ', 'Наступне повторення карток: ', 'Next card review: ') + new Date(state.next_due_at).toLocaleString(getLanguage(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Prague' }) + l(' · Прага', ' · Прага', ' · Prague')));
    }
    const cta = button(
      due.length
        ? l('Повторить сейчас', 'Повторити зараз', 'Review now')
        : cards.length
          ? l('Повторить ещё', 'Повторити ще', 'Practise again')
          : l('Выбрать набор', 'Обрати набір', 'Choose a set'),
      () => {
        if (cards.length) start(due.length ? due : cards, deck, due.length ? 'scheduled' : 'free');
        else allSets();
      }
    );
    top.append(copy, art('cards'), cta);
    content.append(top);
    if (cards.length) content.append(button(
      l('Написать по-чешски', 'Написати чеською', 'Write in Czech'),
      () => quiz(false),
      'lc-alt lc-quiz-start'
    ));
    content.append(tag('h2', null, wordsTitle()), segment(cards));
    const suggestions = suggestedSets(groups, cards, profileLevel || selectedLevel);
    if (suggestions.length) {
      content.append(tag('h2', null, l('Подходящие тебе', 'Для тебе', 'For you')));
      const reasons = {
        continue: l('Продолжить', 'Продовжити', 'Continue'),
        related: l('По твоим темам', 'За твоїми темами', 'Related topic'),
        level: l('Твой уровень', 'Твій рівень', 'Your level'),
      };
      for (const {group, reason} of suggestions)
        content.append(cover(group, deck, group.level !== profileLevel && reason === 'level'
          ? l('Соседний уровень', 'Сусідній рівень', 'Nearby level') : reasons[reason]));
    }
    const title = tag('div', 'lc-line');
    title.append(
      tag('h2', null, setsTitle()),
      button(l('Все наборы', 'Усі набори', 'All sets') + ' · ' + groups.length, allSets, 'lc-link')
    );
    content.append(title);
    browse(false);
  }

  function browse(all) {
    const categories = {
      start: l('Первые шаги', 'Перші кроки', 'First steps'),
      life: l('Повседневная жизнь', 'Повсякденне життя', 'Daily life'),
      services: l('Документы и услуги', 'Документи й послуги', 'Documents and services'),
      work: l('Работа и учёба', 'Робота й навчання', 'Work and study'),
      talk: l('Общение', 'Спілкування', 'Conversation'),
      nuance: l('Смысл и стиль', 'Зміст і стиль', 'Meaning and style'),
    };
    const tabs = tag('div', 'lc-tabs lc-levels');
    tabs.setAttribute('role', 'group');
    tabs.setAttribute('aria-label', l('Уровень набора', 'Рівень набору', 'Set level'));
    const list = tag('div', 'lc-stack lc-catalog');
    const input = tag('input', 'lc-search');
    input.type = 'search';
    input.placeholder = l('Тема, слово или перевод', 'Тема, слово або переклад', 'Topic, word or translation');
    input.setAttribute('aria-label', input.placeholder);
    input.value = setQuery;
    function draw() {
      const current = all ? filterLevel : selectedLevel;
      for (const tab of tabs.children) tab.setAttribute('aria-pressed', String(tab.value === current));
      const matches = groups.filter(group => (!current || group.level === current) &&
        (!all || matchesSet(group, setQuery)));
      list.replaceChildren();
      for (const [category, label] of Object.entries(categories)) {
        const sets = matches.filter(group => group.category === category)
          .sort((a,b) => levels.indexOf(a.level) - levels.indexOf(b.level));
        if (!sets.length) continue;
        list.append(tag('h3', null, label), ...sets.map(group => cover(group, all ? allSets : deck)));
      }
      if (!matches.length) list.append(note(l('Наборов не найдено', 'Наборів не знайдено', 'No sets found')));
    }
    if (all) {
      input.addEventListener('input', () => { setQuery = input.value; draw(); });
      content.append(input);
    }
    const options = levels.filter(level => groups.some(group => group.level === level));
    if (all) options.unshift('');
    for (const level of options) {
      const tab = button(level || l('Все', 'Усі', 'All'), () => {
        if (all) filterLevel = level;
        else selectedLevel = level;
        draw();
      }, 'lc-level');
      tab.value = level;
      tabs.append(tab);
    }
    draw();
    content.append(tabs, list);
  }
  function returnToList(render, row) {
    const y = window.scrollY;
    return () => {
      render();
      const item = content.querySelectorAll('.lc-word-copy')[row];
      if (item) {
        if (pending) focusAfterLoad = item;
        else item.focus({ preventScroll: true });
      }
      window.scrollTo(0, y);
    };
  }
  function words() {
    page(wordsTitle(), deck);
    add.hidden = false;
    const cards = active();
    const input = tag('input', 'lc-search');
    input.type = 'search';
    input.value = query;
    input.placeholder = l(
      'Поиск по словам и переводам',
      'Пошук за словами й перекладами',
      'Search words and translations'
    );
    input.setAttribute('aria-label', input.placeholder);
    content.append(segment(cards, selectedTab), input);
    const list = tag('div', 'lc-list lc-words');
    function show() {
      const term = searchText(query);
      list.replaceChildren();
      for (const card of cards) {
        if (
          !matchesTab(card, selectedTab) ||
          !searchText(card.target_cs + ' ' + card.translation).includes(term)
        )
          continue;
        const row = list.children.length;
        const line = wordLine(card, () => detail(card, false, returnToList(words, row)));
        const remove = button(
          l('Удалить', 'Видалити', 'Delete'),
          () => confirmDelete(card, returnToList(words, row)),
          'lc-remove'
        );
        remove.setAttribute('aria-label', remove.textContent + ' · ' + card.target_cs);
        line.append(remove);
        list.append(line);
      }
      if (!list.children.length)
        list.append(
          note(
            query
              ? l('Ничего не найдено', 'Нічого не знайдено', 'No matches')
              : selectedTab === 2
                ? l(
                    'Отметь слово как выученное в его карточке.',
                    'Познач слово як вивчене в його картці.',
                    'Mark a word as learned on its card.'
                  )
                : l(
                    'Добавь слово или выбери набор.',
                    'Додай слово або обери набір.',
                    'Add a word or choose a set.'
                  )
          )
        );
    }
    input.oninput = () => {
      query = input.value;
      show();
    };
    show();
    content.append(list);
  }
  function wordLine(card, fn) {
    const line = tag('div', 'lc-word');
    const text = fn ? button('', fn, 'lc-word-copy') : tag('div', 'lc-word-copy');
    const term = tag('strong', null, card.target_cs);
    term.lang = 'cs';
    const translation = tag('small', null, card.translation);
    translation.lang = card.language;
    text.append(term, translation);
    line.append(text, speaker(card));
    return line;
  }
  let filterLevel = '', setQuery = '';
  function allSets() {
    page(l('Все наборы', 'Усі набори', 'All sets'), deck);
    browse(true);
  }
  function cover(group, parent, reason) {
    const find = lookup(active());
    const count = group.entries.filter(find).length;
    const total = group.entries.length;
    const box = parent
      ? button(
          '',
          () => {
            const y = scrollY;
            setView(group, () => {
              parent();
              window.scrollTo(0, y);
            });
          },
          'lc-cover'
        )
      : tag('section', 'lc-cover');
    const info = tag('span', 'lc-group');
    const meta = tag('span', 'lc-meta');
    meta.append(tag('b', null, reason ? group.level + ' · ' + reason : group.level), tag('span', null, fraction(count, total)));
    info.append(
      tag('strong', null, group.title),
      Object.assign(tag('small', null, group.description), { lang: 'cs' }),
      meta,
      meter(count, total)
    );
    box.append(art(group.art), info);
    return box;
  }
  function setView(group, parent) {
    page(setsTitle(), parent);
    const here = () => {
      const retained = content.querySelector('.lc-cover');
      const artwork = retained?.firstElementChild;
      setView(group, parent);
      const replacement = content.querySelector('.lc-cover');
      if (artwork && replacement) replacement.firstElementChild.replaceWith(artwork);
    };
    const find = lookup(active());
    const saved = group.entries.map(find).filter(Boolean);
    const missing = group.entries.filter((e) => !find(e));
    function save(entries) {
      function refreshSaved() {
        // Read the viewport after the request: the learner may have scrolled while waiting.
        const y = scrollY;
        const anchor = [...content.querySelectorAll('.lc-word')].find(line => line.getBoundingClientRect().bottom > 0);
        const anchorId = anchor?.dataset.entryId;
        const anchorTop = anchor?.getBoundingClientRect().top;
        here();
        const lines = [...content.querySelectorAll('.lc-word')];
        const updatedAnchor = lines.find(line => line.dataset.entryId === anchorId);
        // The first import inserts Review saved words above the list. Keep the same word
        // at the same viewport offset rather than restoring a stale absolute scrollY.
        window.scrollTo(0, updatedAnchor ? scrollY + updatedAnchor.getBoundingClientRect().top - anchorTop : y);
        const updatedFocus = lines.find(line => line.dataset.entryId === String(entries[0]?.id));
        focusAfterLoad = updatedFocus?.querySelector('button') || updatedAnchor?.querySelector('button');
      }
      run(async () => {
        try {
          const find = lookup(active());
          for (const entry_ids of batches(entries.filter(entry => !find(entry))))
            await api('imports', { entry_ids, language: getLanguage() });
        } catch (error) {
          if (error.message !== 'cancelled') {
            await load();
            refreshSaved();
          }
          throw error;
        }
        await load();
        refreshSaved();
      });
    }
    content.append(cover(group));
    if (missing.length)
      content.append(
        button(l('Добавить весь набор', 'Додати весь набір', 'Add entire set'), () => save(missing))
      );
    if (saved.length)
      content.append(
        button(
          missing.length
            ? l('Повторить добавленные', 'Повторити додані', 'Review saved words')
            : l('Повторить набор', 'Повторити набір', 'Review set'),
          () => start(saved, here),
          missing.length ? 'lc-link' : 'lc-action'
        )
      );
    const list = tag('div', 'lc-list lc-words');
    for (const entry of group.entries) {
      const card = find(entry);
      const line = wordLine(
        { ...entry, entry_id: entry.id, id: null },
        card ? () => detail(card, false, returnToList(here, group.entries.indexOf(entry))) : null
      );
      line.dataset.entryId = String(entry.id);
      if (!card) {
        const copy = line.querySelector('.lc-word-copy');
        const preview = example({ ...entry, entry_id: entry.id });
        if (!preview.hidden) {
          const toggle = button('', () => {
            preview.hidden = !preview.hidden;
            toggle.setAttribute('aria-expanded', String(!preview.hidden));
          }, 'lc-word-copy');
          toggle.append(...copy.childNodes);
          preview.hidden = true;
          toggle.setAttribute('aria-expanded', 'false');
          toggle.append(preview);
          copy.replaceWith(toggle);
        }
      }
      if (card) {
        const check = tag('span', 'lc-added');
        check.append(icon('check'));
        check.setAttribute('role', 'img');
        check.setAttribute('aria-label', l('Добавлено', 'Додано', 'Saved'));
        line.append(check);
      } else {
        const plus = button('+', () => save([entry]), 'lc-plus');
        plus.setAttribute('aria-label', addTitle() + ' · ' + entry.target_cs);
        line.append(plus);
      }
      list.append(line);
    }
    content.append(list);
  }
  function confirmDelete(card, parent) {
    const matches = lookup([card]);
    const inSet = groups.some(set => set.entries.some(matches));
    page(l('Удалить карточку?', 'Видалити картку?', 'Delete card?'), parent);
    content.append(
      summary(card),
      note(
        l(
          'Карточка и история её повторений удалятся из «Моих слов».',
          'Картку та історію повторень буде видалено з «Моїх слів».',
          'This deletes the card and its review history from My words.'
        ) + (inSet ? l(' В наборе слово останется.', ' У наборі слово залишиться.', ' The word stays in the set.') : '')
      ),
      button(l('Отмена', 'Скасувати', 'Cancel'), parent),
      button(
        l('Удалить', 'Видалити', 'Delete'),
        () =>
          run(async () => {
            await api('cards/' + card.id, { expected_revision: card.revision }, 'DELETE');
            await load();
            parent();
          }),
        'lc-danger'
      )
    );
  }
  function detail(card, saved = false, parent = deck) {
    page(
      saved
        ? card.duplicate
          ? l('Уже в карточках', 'Вже в картках', 'Already saved')
          : l('Карточка сохранена', 'Картку збережено', 'Card saved')
        : l('Карточка', 'Картка', 'Card'),
      parent
    );
    content.append(summary(card));
    if (card.status === 'active')
      content.append(
        button(l('Повторить карточку', 'Повторити картку', 'Review card'), () => start([card], parent))
      );
    const list = tag('div', 'lc-list');
    list.append(
      row(
        card.known
          ? l('Вернуть в изучение', 'Повернути до вивчення', 'Return to learning')
          : l('Отметить как выученное', 'Позначити як вивчене', 'Mark as learned'),
        '',
        () =>
          run(async () => {
            await api('cards/' + card.id, { expected_revision: card.revision, known: !card.known }, 'PATCH');
            await load();
            parent();
          }),
        'check'
      ),
      row(l('Изменить карточку', 'Змінити картку', 'Edit card'), '', () => edit(card, parent), 'sliders-horizontal')
    );
    content.append(
      list,
      button(
        l('Удалить карточку', 'Видалити картку', 'Delete card'),
        () => confirmDelete(card, parent),
        'lc-danger'
      )
    );
  }

  function field(parent, name, label, value = '', max = 160, required = true) {
    const wrapper = tag('label', 'lc-field', label);
    const el = tag(name === 'example_cs' ? 'textarea' : 'input');
    if (name === 'example_cs') el.rows = 3;
    el.name = name;
    el.value = value || '';
    el.required = required;
    el.maxLength = max;
    el.autocomplete = 'off';
    if (['target_cs', 'example_cs', 'answer'].includes(name)) el.lang = 'cs';
    wrapper.append(el);
    parent.append(wrapper);
    return el;
  }
  function addTranslation(form, target, meaning, language) {
    const status = note('');
    status.setAttribute('role', 'status');
    form.append(status);
    const controls = [];
    let revision = 0,
      busy = false;
    function refresh() {
      for (const { control, source } of controls) {
        control.disabled = busy || !source.value.trim();
      }
    }
    function changed() {
      revision++;
      status.replaceChildren();
      refresh();
    }
    function attach(source, destination, reverse) {
      const languages = {
        ru: l('русский', 'російською', 'Russian'),
        uk: l('украинский', 'українською', 'Ukrainian'),
        en: l('английский', 'англійською', 'English'),
        cs: l('чешский', 'чеською', 'Czech'),
      };
      const label = l('Перевести на ', 'Перекласти ', 'Translate to ') + languages[reverse ? 'cs' : language];
      const control = button(
        label,
        async () => {
          const text = source.value.trim();
          if (busy || pending || !text) return;
          const before = revision;
          busy = true;
          refresh();
          status.textContent = l('Перевожу…', 'Перекладаю…', 'Translating…');
          try {
            const value =
              localTranslation(text, language, reverse) ||
              (await api('translate', { direction: reverse ? 'to_cs' : 'from_cs', language, text }))
                .translation;
            if (!form.isConnected || revision !== before || pending) return;
            const apply = () => {
              destination.value = value;
              destination.dispatchEvent(new Event('input', { bubbles: true }));
            };
            if (destination.value.trim() && destination.value !== value) {
              status.replaceChildren(
                tag('span', null, value),
                button(l('Заменить', 'Замінити', 'Replace'), apply, 'lc-translate')
              );
            } else apply();
          } catch (error) {
            if (revision === before) status.textContent = errorText(error.message);
          } finally {
            busy = false;
            refresh();
          }
        },
        'lc-translate'
      );
      control.dataset.direction = reverse ? 'to_cs' : 'from_cs';
      controls.push({ control, source });
      const wrapper = source.parentElement;
      const row = tag('div', 'lc-translate-row');
      row.append(wrapper, control);
      form.insertBefore(row, status);
      source.addEventListener('input', changed);
    }
    attach(target, meaning, false);
    attach(meaning, target, true);
    refresh();
  }

  function exampleEditor(form, c, target, meaning) {
    const box = tag('div', 'lc-example-editor');
    form.append(box);
    const displayed = c.range ? '' : exampleParts(c).join('') || c.example_cs || '';
    const input = field(box, 'example_cs', l('Пример', 'Приклад', 'Example'), displayed, 500, false);
    input.rows = 2;
    input.placeholder = l('По-чешски, необязательно', 'Чеською, необов’язково', 'In Czech, optional');
    const actions = tag('div', 'lc-example-actions');
    const status = note('');
    status.setAttribute('role', 'status');
    const preview = tag('div', 'lc-example-preview');
    box.append(actions, status, preview);
    let revision = 0, busy = false, another = Boolean(displayed), lastGenerated = null;
    const nextVariant = () => crypto.getRandomValues(new Uint32Array(1))[0] >>> 1;
    let variant = another ? nextVariant() : 0;
    function apply(value, generated = false) {
      input.value = value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      lastGenerated = generated ? value : null;
      input.focus();
    }
    function offer(value, generated = false) {
      if (!input.value.trim() || (generated && input.value.trim() === lastGenerated)) {
        return apply(value, generated);
      }
      if (value === input.value.trim()) {
        status.textContent = l('Этот пример уже в поле.', 'Цей приклад уже в полі.', 'This example is already in the field.');
        return;
      }
      preview.replaceChildren(
        cs(value, 'lc-example'),
        button(l('Заменить', 'Замінити', 'Replace'), () => apply(value, generated), 'lc-translate'),
        button(l('Отмена', 'Скасувати', 'Cancel'), () => preview.replaceChildren(), 'lc-translate')
      );
    }
    if (c.range && c.example_cs) {
      actions.append(button(
        l('Взять исходную фразу', 'Взяти початкову фразу', 'Use original sentence'),
        () => offer(c.example_cs), 'lc-translate lc-original'
      ));
    }
    const label = tag('span');
    const generate = button('', async () => {
      if (busy || pending || generate.disabled) return;
      const before = revision;
      busy = true;
      status.textContent = '';
      preview.replaceChildren();
      refresh();
      try {
        const data = await api('examples', {
          target_cs: target.value.trim(),
          translation: meaning.value.trim(),
          language: c.language || getLanguage(),
          variant,
          exclude_example: input.value.trim().replace(/[\r\n\t]+/g, ' '),
        });
        if (!form.isConnected) return;
        state.example_blocked_until = data.example_blocked_until;
        if (before !== revision || pending) return;
        another = true;
        variant = nextVariant();
        offer(data.example_cs, true);
      } catch (error) {
        if (!form.isConnected || pending) return;
        if (error.message === 'example_daily_limit') {
          const latest = await api('state').catch(() => null);
          if (form.isConnected && latest) state.example_blocked_until = latest.example_blocked_until;
        }
        if (before === revision) status.textContent = errorText(error.message);
      } finally {
        busy = false;
        if (form.isConnected) refresh();
      }
    }, 'lc-translate lc-generate');
    generate.append(icon('star'), label);
    if (state.card_examples) actions.append(generate);
    function refresh() {
      const remaining = Date.parse(state.example_blocked_until) - Date.now();
      const blocked = remaining > 0;
      generate.disabled = busy || blocked || !target.value.trim() || !meaning.value.trim();
      generate.setAttribute('aria-busy', String(busy));
      label.textContent = busy
        ? l('Придумываю…', 'Придумую…', 'Writing…')
        : another
          ? l('Другой пример', 'Інший приклад', 'Another example')
          : l('Придумать пример', 'Придумати приклад', 'Generate example');
      clearTimeout(exampleResetTimer);
      if (blocked) {
        status.textContent = errorText('example_daily_limit');
        exampleResetTimer = setTimeout(() => {
          if (!form.isConnected) return;
          status.textContent = '';
          refresh();
        }, remaining + 100);
      }
    }
    for (const control of [target, meaning, input]) control.addEventListener('input', () => {
      revision++;
      lastGenerated = null;
      if (control !== input) {
        another = false;
        variant = 0;
      }
      status.textContent = '';
      preview.replaceChildren();
      refresh();
    });
    refresh();
    return () => {
      const value = input.value.trim().replace(/[\r\n\t]+/g, ' ');
      return !c.range && value === displayed ? c.example_cs || '' : value;
    };
  }

  function edit(c, parentView = deck) {
    const manual = !c.id && !c.range;
    if (manual && manualDraft) c = { ...c, ...manualDraft };
    page(
      c.id ? l('Изменить карточку', 'Змінити картку', 'Edit card') : addTitle(),
      c.id ? () => detail(c, false, parentView) : c.range ? () => history.back() : deck
    );
    const form = tag('form', 'lc-panel');
    const target = field(form, 'target_cs', l('По-чешски', 'Чеською', 'In Czech'), c.target_cs);
    const translation = field(
      form,
      'translation',
      l('Значение', 'Значення', 'Meaning') + ' · ' + (c.language || getLanguage()).toUpperCase(),
      c.translation,
      300
    );
    addTranslation(form, target, translation, c.language || getLanguage());
    const readExample = exampleEditor(form, c, target, translation);
    if (manual) {
      const remember = () => {
        manualDraft = {
          target_cs: target.value, translation: translation.value,
          example_cs: form.elements.example_cs.value, language: c.language || getLanguage(),
        };
      };
      form.addEventListener('input', remember);
    }
    const related = note('');
    form.append(related);
    function duplicates() {
      const normal = (s) => s.trim().normalize('NFC').toLocaleLowerCase('cs');
      const matches = state.cards.filter(
        (x) => x.id !== c.id && normal(x.target_cs) === normal(target.value)
      );
      related.hidden = !matches.length;
      related.textContent =
        l('Уже есть', 'Уже є', 'Already saved') + ' · ' + matches.map((x) => x.translation).join(', ');
    }
    target.addEventListener('input', duplicates);
    duplicates();
    const submit = tag('button', 'lc-action', l('Сохранить', 'Зберегти', 'Save'));
    submit.type = 'submit';
    form.append(submit);
    if (manual) form.append(button(l('Отмена', 'Скасувати', 'Cancel'), () => {
      manualDraft = undefined;
      deck();
    }, 'lc-alt lc-cancel-add'));
    content.append(form);
    form.onsubmit = (e) => {
      e.preventDefault();
      for (const input of [target, translation])
        if (input && !input.value.trim()) {
          input.value = '';
          input.reportValidity();
          return;
        }
      run(async () => {
        const data = {
          target_cs: target.value.trim(),
          translation: translation.value.trim(),
          example_cs: readExample(),
        };
        let result;
        if (c.id) result = await api('cards/' + c.id, { ...data, expected_revision: c.revision }, 'PATCH');
        else {
          const source = c.range
            ? {
                ...c.range,
                origin: 'reply',
                fragment: c.fragment,
                edited:
                  c.edited ||
                  data.target_cs !== c.target_cs ||
                  data.translation !== c.translation ||
                  data.example_cs !== (c.example_cs || ''),
              }
            : { origin: 'manual' };
          result = await api('cards', { ...data, ...source, language: c.language || getLanguage() });
        }
        if (manual) manualDraft = undefined;
        await load();
        detail(result, true, profile ? parentView : () => history.back());
      });
    };
  }
  function example(card) {
    const text = cs('', 'lc-example');
    exampleParts(card).forEach((part, i) => text.append(i % 2 ? tag('mark', null, part) : part));
    text.hidden = !text.textContent;
    if (text.textContent.startsWith('– ')) text.classList.add('lc-prompt');
    return text;
  }
  function quiz(errorsOnly = false, retryQuizId = null) {
    const answers = [];
    run(async () => showQuestion(await api('quizzes', {
      errors_only: errorsOnly, ...(retryQuizId ? { retry_quiz_id: retryQuizId } : {})
    })));

    function outcomeTitle(outcome) {
      return outcome === 'correct' ? l('✓ Верно!', '✓ Правильно!', '✓ Correct!')
        : outcome === 'diacritics' ? l('Проверь диакритику', 'Перевір діакритику', 'Check the diacritics')
          : l('Ещё потренируем', 'Ще потренуємо', 'Keep practising');
    }

    function answerCard(item, compact = false) {
      const row = tag('article', 'lc-quiz-answer lc-quiz-' + item.outcome);
      if (compact) row.classList.add('lc-quiz-compact');
      if (!compact || item.outcome !== 'correct') row.append(tag('strong', 'lc-quiz-verdict', outcomeTitle(item.outcome)));
      const prompt = tag('p', 'lc-quiz-prompt', item.prompt);
      prompt.lang = getLanguage();
      row.append(prompt);
      const own = tag('div', 'lc-quiz-comparison');
      own.append(tag('span', 'lc-quiz-label', l('Твой ответ', 'Твоя відповідь', 'Your answer')));
      own.append(cs(item.answer, 'lc-quiz-written'));
      const expected = tag('div', 'lc-quiz-comparison');
      if (item.outcome !== 'correct') expected.append(tag('span', 'lc-quiz-label', l('Верный ответ', 'Правильна відповідь', 'Correct answer')));
      expected.append(cs(item.expected, 'lc-quiz-expected'));
      if (item.outcome !== 'correct') row.append(own);
      row.append(expected);
      return row;
    }

    function showQuestion(question) {
      page(l('Написать по-чешски', 'Написати чеською', 'Write in Czech'), deck);
      root.dataset.view = 'quiz';
      const box = panel(meter(question.index, question.total));
      box.append(note(l('Как написать по-чешски?', 'Як написати чеською?', 'How would you write this in Czech?')));
      const cue = tag('p', 'lc-question', question.prompt);
      cue.lang = question.language;
      box.append(cue);
      const form = tag('form', 'lc-quiz-form');
      const answer = field(form, 'quiz_answer', l('Твой ответ', 'Твоя відповідь', 'Your answer'), '', 500);
      answer.lang = 'cs';
      answer.autocomplete = 'off';
      answer.spellcheck = false;
      answer.required = true;
      const submit = tag('button', 'lc-action', l('Проверить', 'Перевірити', 'Check'));
      submit.type = 'submit';
      form.append(submit);
      box.append(form);
      content.append(box);
      form.onsubmit = event => {
        event.preventDefault();
        if (!answer.value.trim() || pending) return;
        const submitted = answer.value.trim();
        run(async () => {
          const result = await api('quizzes/' + question.id + '/answers', {
            item_id: question.item_id, answer: submitted
          });
          const item = result.item || {
            card_id: null, prompt: question.prompt, answer: submitted,
            expected: result.expected, outcome: result.outcome
          };
          answers.push(item);
          // The correction already repeats the prompt; remove the question wrapper.
          box.replaceChildren(answerCard(item));
          box.classList.add('lc-quiz-correction');
          const next = button(
            result.next ? l('Следующее слово', 'Наступне слово', 'Next word') : l('Результат', 'Результат', 'Results'),
            () => result.next ? showQuestion(result.next) : finish(result, question.id),
            'lc-action'
          );
          content.append(next);
          const verdict = box.querySelector('.lc-quiz-verdict');
          verdict.tabIndex = -1;
          focusAfterLoad = verdict;
          verdict.scrollIntoView({ block: 'nearest' });
        });
      };
      if (pending) focusAfterLoad = answer;
      else answer.focus({ preventScroll: true });
    }

    function finish(result, quizId) {
      run(async () => {
        await load();
        page(l('Результат', 'Результат', 'Results'), deck);
        const box = panel(tag('h2', null,
          l('Верно', 'Правильно', 'Correct') + ' · ' + result.score + ' / ' + result.total));
        box.classList.add('lc-quiz-summary');
        if (result.score === result.total) {
          box.classList.add('lc-quiz-all-correct');
          box.prepend(tag('p', 'lc-quiz-celebration', errorsOnly ? l('✓ Теперь всё верно!', '✓ Тепер усе правильно!', '✓ All correct now!') : l('✓ Всё верно!', '✓ Усе правильно!', '✓ All correct!')));
        }
        box.querySelector('h2').classList.add('lc-quiz-score');
        const diacritics = answers.filter(item => item.outcome === 'diacritics').length;
        if (diacritics) box.append(note(l('Диакритика', 'Діакритика', 'Diacritics') + ' · ' + diacritics));
        content.append(box);
        const history = tag('div', 'lc-quiz-history');
        for (const item of answers) history.append(answerCard(item, true));
        content.append(history);
        if (result.score < result.total) content.append(button(
          l('Повторить ошибки', 'Повторити помилки', 'Retry mistakes'),
          () => quiz(true, quizId),
          'lc-action'
        ));
        content.append(button(cardsTitle(), deck, 'lc-alt'));
      });
    }
  }
  function start(cards, parent, requestedMode = null) {
    let ids = cards.map((c) => c.id);
    // A due queue is scheduled; sets may mix modes; a retry round is always free.
    let cursor = 0;
    const missed = [];
    async function next() {
      if (cursor >= ids.length) {
        await load();
        page(l('Готово', 'Готово', 'Done'), parent);
        const box = panel(
          art('cards'),
          tag('h2', null, l('Повторено', 'Повторено', 'Reviewed') + ' · ' + ids.length)
        );
        box.classList.add('lc-finish');
        content.append(box);
        if (missed.length)
          content.append(
            button(l('Ещё раз', 'Ще раз', 'Try again') + ' · ' + missed.length, () =>
              start(
                active().filter((c) => missed.includes(c.id)),
                parent, 'free'
              )
            )
          );
        content.append(button(cardsTitle(), deck, missed.length ? 'lc-alt' : 'lc-action'));
        return;
      }
      await load();
      let c = active().find((c) => c.id === ids[cursor]);
      if (!c || (requestedMode === 'scheduled' && !c.due)) {
        deck();
        notice.textContent = l('Расписание обновилось. Прогресс сохранён. Показаны актуальные сроки.', 'Розклад оновився. Прогрес збережено. Показано актуальні строки.', 'The schedule changed. Your progress is saved. Current dates are shown.');
        return;
      }
      const mode = requestedMode || (c.due ? 'scheduled' : 'free');
      const attempt = await api('reviews/next', { mode, card_id: c.id });
      if (!attempt.attempt_id || !attempt.card_id) {
        await load(); deck();
        notice.textContent = l('Сейчас повторений нет. Прогресс сохранён.', 'Зараз повторень немає. Прогрес збережено.', 'No cards due right now. Your progress is saved.');
        return;
      }
      if (attempt.card_id !== c.id) {
        // Resume the actual active card returned by the server, preserving its reveal state.
        c = active().find(card => card.id === attempt.card_id);
        if (!c) throw Error('409');
        ids = [...ids.slice(0, cursor), c.id, ...ids.slice(cursor).filter(id => id !== c.id)];
      }
      const path = 'reviews/' + attempt.attempt_id;
      page(l('Повторение', 'Повторення', 'Review'), parent);
      root.dataset.view = 'review';
      const count = tag('span', 'lc-count', cursor + 1 + ' / ' + ids.length);
      toolbar.append(count);
      const face = tag('section', 'lc-face');
      const term = cs(c.target_cs, 'lc-question');
      if (c.target_cs.length > 26) term.classList.add('lc-long');
      const actions = tag('div', 'lc-stack');
      face.append(speaker(c), term, example(c));
      content.append(meter(cursor + 1, ids.length), face, actions);
      function reveal(answer) {
        const translation = tag('strong', 'lc-answer', answer.card.translation);
        translation.lang = answer.card.language;
        face.classList.add('lc-revealed');
        face.append(translation);
        let graded = false;
        actions.replaceChildren(note(l('Как вспомнилось слово?', 'Як згадалося слово?', 'How did you recall the word?')));
        const grades = tag('div', 'lc-grades');
        for (const [grade, label] of [
          ['again', l('Не помню', 'Не пам’ятаю', 'Forgot')],
          ['hard', l('С трудом', 'Насилу', 'With effort')],
          ['good', l('Помню', 'Пам’ятаю', 'Got it')],
        ]) {
          const submit = button(
            label,
            () =>
              run(async () => {
                // A failed request for the next word must not submit this rating twice.
                if (graded) return next();
                const result = await api(path + '/grade', { grade });
                graded = true;
                state.cards = state.cards.map((card) => (card.id === c.id ? result.card : card));
                state.progress.due = active().filter((c) => c.due).length;
                if (grade === 'again') missed.push(c.id);
                cursor++;
                grades.replaceChildren();
                await next();
              }),
            'lc-grade lc-' + grade
          );
          grades.append(submit);
        }
        actions.append(grades, note(mode === 'free'
          ? l('Свободное повторение не меняет сроки. Слова с отметкой «Не помню» можно повторить в конце занятия.', 'Вільне повторення не змінює строків. Слова з позначкою «Не пам’ятаю» можна повторити наприкінці заняття.', 'Free practice keeps review dates. Words marked Forgot can be reviewed at the end of the session.')
          : l('Слова с отметкой «Не помню» можно повторить в конце занятия.', 'Слова з позначкою «Не пам’ятаю» можна повторити наприкінці заняття.', 'Words marked Forgot can be reviewed at the end of the session.')));
        if (pending) focusAfterLoad = grades.firstElementChild;
      }
      if (attempt.revealed) reveal(attempt);
      else
        actions.append(
          button(l('Показать перевод', 'Показати переклад', 'Show translation'), () =>
            run(async () => reveal(await api(path + '/reveal', {})))
          )
        );
    }
    run(next);
  }
  if (profile) {
    function show(key, reset = false) {
      if (key !== 'cards') return close();
      if (root.hidden) launch('cards');
      else if (reset && !pending && state?.permission && state.text_permission && groups.length) deck();
    }
    return { close, show };
  }

  const area = tag('div', 'lc-translation');
  byId('translation-result').after(area);
  function clearSelection() {
    stop();
    area.replaceChildren();
    area.hidden = true;
  }
  function selection(range, fragment, translated) {
    clearSelection();
    area.hidden = false;
    const source = {
      translation: translated.translation,
      language: translated.language,
      target_cs: translated.draft?.target_cs || fragment,
    };
    const supported = range.source === 'reply' || /^correction\.\d+\.(?:original|corrected)$/.test(range.source);
    const line = tag('div', 'lc-line');
    const soundStatus = note('');
    soundStatus.setAttribute('role', 'status');
    const save = button(addTitle(), () => launch('cards', source));
    save.prepend(icon('layers'));
    area.append(line, save, soundStatus);
    if (!supported) return;
    const token = sequence;
    source.range = range;
    source.lookup = (translated.draft ? Promise.resolve(translated.draft) : api('drafts/resolve', range))
      .then((draft) => {
        if (token === sequence && area.isConnected) {
          if (draft.target_cs !== fragment) line.append(cs(draft.target_cs));
          line.append(speaker(draft, soundStatus));
        }
        return draft;
      })
      .catch((error) => {
        if (token !== sequence) return;
        if (error.message === 'privacy_permission_required') {
          soundStatus.textContent = errorText(error.message);
          soundStatus.append(permissionLink());
        }
      });
  }
  return { clearSelection, selection };
}
