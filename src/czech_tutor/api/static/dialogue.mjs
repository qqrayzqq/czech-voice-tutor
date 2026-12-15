import { learningClient } from './learning-client.mjs';
import { getLanguage, onLanguageChange } from './localization.mjs';

const l = (ru, uk, en) => ({ ru, uk, en })[getLanguage()] || ru;
function el(tag, cls, text) {
  const node = document.createElement(tag);
  node.className = cls;
  if (text) node.textContent = text;
  return node;
}
function button(text, fn, primary = false) {
  const b = el('button', primary ? 'primary-button' : 'talk-action', text);
  b.type = 'button';
  b.addEventListener('click', fn);
  return b;
}
const outcome = (key) =>
  ({
    independent: l('Без подсказки', 'Без підказки', 'Without help'),
    assisted: l('С помощью', 'З допомогою', 'With help'),
    alternative: l(
      'Ситуация решена другими словами',
      'Ситуацію розв’язано іншими словами',
      'Situation solved with other words',
    ),
    miss: l('Ещё потренируем', 'Ще потренуємо', 'Keep practising'),
    unclear: l('Сверь с выражением', 'Звір із виразом', 'Compare your answer'),
  })[key];

export function practiceTimeLeft(started, now = Date.now()) {
  const at = Date.parse(started);
  return Number.isFinite(at) ? Math.max(0, Math.min(300, 300 - Math.floor((now - at) / 1000))) : 0;
}

async function pcm(blob) {
  const ctx = new AudioContext();
  try {
    const source = await ctx.decodeAudioData(await blob.arrayBuffer());
    const frames = Math.min(240000, Math.floor(source.duration * 16000));
    if (frames < 3200) throw new Error('voice');
    const renderer = new OfflineAudioContext(1, frames, 16000);
    const input = renderer.createBufferSource();
    input.buffer = source;
    input.connect(renderer.destination);
    input.start();
    const samples = (await renderer.startRendering()).getChannelData(0);
    return Int16Array.from(samples, (v) => Math.round(Math.max(-1, Math.min(1, v)) * 32767));
  } finally {
    await ctx.close();
  }
}

export function mountDialogue(telegram) {
  const link = el('link', '');
  link.rel = 'stylesheet';
  link.href = './dialogue.css';
  document.head.append(link);
  const api = learningClient(telegram.initData);
  const panel = document.getElementById('panel-practice');
  const topics = document.getElementById('conversation-disclosure');
  const root = el('section', 'talk');
  const body = el('div', 'talk-body');
  const status = el('p', 'talk-status');
  status.setAttribute('role', 'status');
  root.append(body, status);
  const slot = panel.querySelector('[data-quick-practice]');
  if (slot) slot.append(root);
  else panel.prepend(root);
  let state,
    busy = false,
    draft = '',
    cancelAudio,
    clock,
    ask = false,
    generation = 0,
    focusAfterRender,
    focusSelection;
  const msg = (s) => {
    status.textContent = s;
  };
  const privacy = () => {
    const a = el('a', 'talk-action', l('В чат', 'До чату', 'Back to chat'));
    a.href = '#';
    a.onclick = (e) => {
      e.preventDefault();
      telegram?.close();
    };
    return a;
  };
  const displayError = (err) => {
    const input = body.querySelector('.talk-input');
    if (input) input.after(status);
    if (err.message === 'privacy_permission_required' || err.message === '403') {
      root.append(status);
      body.replaceChildren(privacy());
      msg(
        l(
          'Начни занятия в чате, затем возвращайся к практике.',
          'Почни заняття в чаті, потім повертайся до практики.',
          'Start practising in chat, then come back here.',
        ),
      );
    } else if (err.message === 'trial_limit')
      msg(
        l(
          'Тестовый бюджет закончился. Слова можно повторять в карточках.',
          'Тестовий бюджет закінчився. Слова можна повторювати в картках.',
          'The test budget is used up. Review your words in Cards.',
        ),
      );
    else if (err.message === '429')
      msg(
        l(
          'Достигнут лимит. Карточки доступны.',
          'Досягнуто ліміту. Картки доступні.',
          'Limit reached. Cards are still available.',
        ),
      );
    else if (err.message === 'conversation_unavailable')
      msg(
        l(
          'Не удалось подготовить задание к твоему слову. Попробуй начать ещё раз. Прогресс сохранён.',
          'Не вдалося підготувати завдання до твого слова. Спробуй почати ще раз. Прогрес збережено.',
          'Could not prepare an exercise for your word. Try starting again. Your progress is saved.',
        ),
      );
    else if (err.message === 'voice')
      msg(
        l(
          'Не удалось распознать речь. Проверь микрофон или напиши ответ.',
          'Не вдалося розпізнати мовлення. Перевір мікрофон або напиши відповідь.',
          'Check your microphone or type your answer.',
        ),
      );
    else
      msg(
        l(
          'Не получилось. Попробуй ещё раз.',
          'Не вдалося. Спробуй ще раз.',
          'Could not process that. Try again.',
        ),
      );
    if (status.textContent) status.scrollIntoView({ block: 'nearest' });
  };
  async function run(task, label = '') {
    if (busy || cancelAudio) return;
    generation++;
    busy = true;
    body.inert = true;
    topics.inert = true;
    msg(label);
    try {
      await task();
      msg('');
      render();
    } catch (e) {
      if (e.message === '409' || e.message === 'no_cards') {
        try {
          state = await api('dialogue');
          draft = '';
          ask = false;
          render();
          msg(l('Данные обновились.', 'Дані оновлено.', 'Updated.'));
        } catch (err) {
          displayError(err);
        }
      } else displayError(e);
    } finally {
      busy = false;
      body.inert = false;
      topics.inert = false;
      if (focusAfterRender) {
        const target = body.querySelector(focusAfterRender);
        target?.focus({ preventScroll: true });
        if (target?.matches('textarea') && focusSelection) target.setSelectionRange(...focusSelection);
        focusSelection = null;
        target?.scrollIntoView({ block: target?.matches('textarea') ? 'nearest' : 'start' });
        focusAfterRender = null;
      }
    }
  }
  async function refresh() {
    if (panel.hidden || busy || cancelAudio) return;
    const token = ++generation;
    try {
      const current = await api('dialogue');
      if (token !== generation) return;
      if (state && current.revision !== state.revision) {
        draft = '';
        ask = false;
      }
      state = current;
      msg('');
      render();
    } catch (e) {
      if (token === generation) displayError(e);
    }
  }
  function turn(action, opts = {}) {
    const input = body.querySelector('.talk-input');
    const selection = action === 'hint' && input
      ? [input.selectionStart, input.selectionEnd, input.selectionDirection] : null;
    return run(
      async () => {
        state = await api('dialogue', { action, expected_revision: state.revision, ...opts });
        if (action !== 'hint') draft = '';
        if (action === 'hint') { focusAfterRender = '.talk-input'; focusSelection = selection; }
        if (state.phase === 'done') focusAfterRender = '.talk-complete';
        ask = false;
        if (action === 'start' || action === 'next') focusAfterRender = '.talk-title h2';
      },
      l('Секунду…', 'Секунду…', 'One moment…'),
    );
  }
  async function start(topic) {
    if (!state) await refresh();
    if (!state || busy) return;
    return turn('start', topic ? { mode: 'chat', topic } : { mode: 'quick' });
  }
  function addPhrase(cs, translation, b) {
    run(async () => {
      const saved = await api('cards', {
        origin: 'manual',
        target_cs: cs,
        translation,
        language: getLanguage(),
      });
      state = await api('dialogue');
      if (b) {
        b.textContent = saved.duplicate
          ? l('Уже в карточках', 'Уже в картках', 'Already saved')
          : l('Сохранено', 'Збережено', 'Saved');
        b.disabled = true;
      }
    }).then(() => {
      if (b?.disabled) msg(b.textContent);
    });
  }
  async function record(input, controls) {
    if (cancelAudio || busy) return;
    if (!state.voice) {
      ask = true;
      render();
      body.lastElementChild.scrollIntoView({ block: 'nearest' });
      return;
    }
    busy = true;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (panel.hidden || document.hidden) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const rec = new MediaRecorder(stream);
      const chunks = [];
      let sending = false,
        timer;
      const stop = (send) => {
        clearTimeout(timer);
        sending = send;
        if (rec.state === 'recording') rec.stop();
        stream.getTracks().forEach((t) => t.stop());
      };
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = () => {
        cancelAudio = null;
        body.inert = false;
        if (!sending) {
          msg('');
          render();
          return;
        }
        render();
        run(
          async () => {
            try {
              const audio = await pcm(new Blob(chunks, { type: rec.mimeType }));
              const r = await fetch('/api/learning/dictate/' + crypto.randomUUID(), {
                method: 'POST',
                headers: {
                  'X-Telegram-Init-Data': telegram.initData,
                  'Content-Type': 'application/octet-stream',
                },
                body: audio,
                credentials: 'omit',
                redirect: 'error',
                signal: AbortSignal.timeout(55000),
              });
              if (!r.ok) throw new Error(String(r.status));
              draft = [draft.trim(), (await r.json()).text].filter(Boolean).join(' ');
            } catch (e) {
              if (['403', '429'].includes(e.message)) throw e;
              throw new Error('voice');
            }
          },
          l('Распознаю речь…', 'Розпізнаю мовлення…', 'Transcribing…'),
        );
      };
      rec.start();
      cancelAudio = () => stop(false);
      input.disabled = true;
      const send = button(l('Распознать', 'Розпізнати', 'Transcribe'), () => stop(true), true);
      controls.replaceChildren(send, button(l('Отменить', 'Скасувати', 'Cancel'), cancelAudio));
      msg(l('Идёт запись · до 15 секунд', 'Триває запис · до 15 секунд', 'Recording · up to 15 seconds'));
      timer = setTimeout(() => stop(true), 15000);
    } catch {
      stream?.getTracks().forEach((t) => t.stop());
      displayError(new Error('voice'));
    } finally {
      busy = false;
    }
  }
  function composer() {
    const input = el('textarea', 'talk-input');
    input.rows = 2;
    input.lang = 'cs';
    input.maxLength = 500;
    input.placeholder = l('Твой ответ по-чешски', 'Твоя відповідь чеською', 'Your answer in Czech');
    input.setAttribute('aria-label', input.placeholder);
    input.value = draft;
    const controls = el('div', 'talk-buttons');
    const send = button(
      l('Ответить', 'Відповісти', 'Reply'),
      () => {
        if (draft.trim()) turn('answer', { answer: draft.trim().replace(/\s+/g, ' ') });
      },
      true,
    );
    send.disabled = !draft.trim();
    input.oninput = () => {
      draft = input.value;
      send.disabled = !draft.trim();
    };
    input.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        send.click();
      }
    };
    controls.append(send);
    if (state.microphone && navigator.mediaDevices && window.MediaRecorder)
      controls.append(button(l('Голосом', 'Голосом', 'Speak'), () => record(input, controls)));
    if (state.can_hint) controls.append(button(l('Подсказка', 'Підказка', 'Hint'), () => turn('hint')));
    if (state.mode === 'quick')
      controls.append(button(l('Показать ответ', 'Показати відповідь', 'Show answer'), () => turn('reveal')));
    body.append(input, controls);
    if (ask) {
      const message = el(
        'p',
        'talk-tip',
        l(
          'Голосовой ввод сейчас недоступен. Напиши ответ или вернись в чат.',
          'Голосове введення зараз недоступне. Напиши відповідь або повернися до чату.',
          'Voice input is unavailable right now. Type your answer or return to chat.',
        ),
      );
      body.append(message);
    }
  }
  function resultCard(r) {
    const result = el('article', 'talk-result');
    const label = r.revealed
      ? l('Ответ открыт', 'Відповідь відкрито', 'Answer revealed')
      : r.recent_review
        ? l('После повторения', 'Після повторення', 'After reviewing')
        : outcome(r.outcome);
    result.append(el('span', 'talk-outcome', label), el('strong', 'talk-target', r.target));
    const target = result.querySelector('.talk-target');
    target.lang = 'cs';
    if (r.translation) result.append(el('p', 'talk-meaning', r.translation));
    if (r.outcome === 'alternative')
      result.append(el('p', 'talk-sub', l(
        'Ответ подходит к ситуации. Слово из карточки пока не использовано, поэтому повторим его позже. Ниже пример с ним.',
        'Відповідь підходить до ситуації. Слово з картки ще не використано, тому повторимо його пізніше. Нижче приклад із ним.',
        'Your answer fits the situation. You have not used the card’s word yet, so we will review it later. Here is an example using it.',
      )));
    if (r.answer) {
      result.append(el('span', 'talk-caption', l('Твой ответ', 'Твоя відповідь', 'Your answer')));
      const answer = el('p', 'talk-response', r.answer);
      answer.lang = 'cs';
      result.append(answer);
    }
    if (r.example && r.example !== r.answer && r.example !== r.target) {
      result.append(el('span', 'talk-caption', l('Пример со словом из карточки', 'Приклад зі словом із картки', 'Example using your card’s word')));
      const example = el('p', 'talk-response', r.example);
      example.lang = 'cs';
      result.append(example);
    }
    if (r.due && Number.isFinite(Date.parse(r.due)))
      result.append(
        el(
          'span',
          'talk-due',
          l('Повторить', 'Повторити', 'Review') +
            ' ' +
            new Date(r.due).toLocaleDateString(getLanguage(), {
              day: 'numeric',
              month: 'short',
              timeZone: 'Europe/Prague',
            }),
        ),
      );
    return result;
  }
  function render() {
    clearInterval(clock);
    if (!state || cancelAudio) return;
    const live = state.phase !== 'idle';
    topics.hidden = live;
    const title = el('div', 'talk-title');
    const heading = el(
      'h2',
      '',
      state.mode === 'chat'
        ? l('Разговор', 'Розмова', 'Conversation')
        : l('5 минут практики', '5 хвилин практики', '5-minute practice'),
    );
    heading.tabIndex = -1;
    title.append(heading);
    root.append(status);
    body.replaceChildren(title);
    if (!live) {
      const blurb = state.available
        ? l(
            'Вспомни свои слова в новых ситуациях. До трёх коротких диалогов.',
            'Пригадай свої слова в нових ситуаціях. До трьох коротких діалогів.',
            'Recall your words in new situations. Up to three short conversations.',
          )
        : l(
            'Добавь выражение или начни обычный разговор ниже.',
            'Додай вираз або почни звичайну розмову нижче.',
            'Add a phrase or start a conversation below.',
          );
      body.append(el('p', 'talk-sub', blurb));
      if (state.available)
        body.append(button(l('Начать практику', 'Почати практику', 'Start practice'), () => start(), true));
      else {
        const a = el('a', 'primary-button', l('К карточкам', 'До карток', 'Open cards'));
        a.href = '#cards';
        body.append(a);
      }
      return;
    }
    let nextSituation;
    const timerNote = el('p', 'talk-timer-note');
    timerNote.hidden = true;
    const quick = state.mode === 'quick';
    const expired = () => quick && practiceTimeLeft(state.started) === 0;
    if (quick) {
      const completed = state.results.length + (state.skipped_count ?? 0);
      const position = Math.min(state.goal, completed + (state.phase === 'speaking' ? 1 : 0));
      const progress = el(
        'span',
        'talk-position',
        l('Ситуация', 'Ситуація', 'Situation') +
          ' ' +
          position +
          ' ' +
          l('из', 'із', 'of') +
          ' ' +
          state.goal,
      );
      const badge = el('span', 'talk-badge');
      const tick = () => {
        const left = practiceTimeLeft(state.started);
        badge.textContent = Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0');
        badge.setAttribute(
          'aria-label',
          l('Осталось времени', 'Залишилось часу', 'Time left') + ' ' + badge.textContent,
        );
        timerNote.hidden = left > 0 || state.phase === 'done';
        timerNote.textContent =
          state.phase === 'speaking'
            ? l(
                'Пять минут прошли. Можешь спокойно закончить эту ситуацию.',
                'П’ять хвилин минули. Можеш спокійно завершити цю ситуацію.',
                'Five minutes are up. Take your time to finish this situation.',
              )
            : l(
                'На сегодня достаточно. Заверши практику и посмотри результат.',
                'На сьогодні достатньо. Заверши практику й переглянь результат.',
                'That’s enough for now. Finish practice to see your results.',
              );
        if (nextSituation) nextSituation.hidden = left === 0;
      };
      const meta = el('div', 'talk-meta');
      meta.append(progress);
      if (state.phase !== 'done') meta.append(badge);
      body.append(meta);
      tick();
      if (state.phase !== 'done') clock = setInterval(tick, 1000);
    }
    const log = el('div', 'talk-log');
    const finalResult = state.results?.at(-1);
    const duplicateExample =
      (state.phase === 'done' || state.phase === 'between') &&
      state.messages.at(-1)?.role === 'bot' &&
      state.messages.at(-1)?.text === finalResult?.example;
    for (const m of duplicateExample ? state.messages.slice(0, -1) : state.messages) {
      const bubble = el('div', 'talk-message ' + m.role, m.text);
      bubble.lang = 'cs';
      log.append(bubble);
      if (m.note) log.append(el('small', 'talk-sub', m.note));
      if (m.phrase && m.translation) {
        const save = button('+ ' + m.phrase + ' · ' + m.translation, () =>
          addPhrase(m.phrase, m.translation, save),
        );
        log.append(save);
      }
    }
    body.append(log);
    log.scrollTop = log.scrollHeight;
    if ((state.hint || state.hint_start) && state.phase === 'speaking') {
      const hint = el('aside', 'talk-tip');
      hint.append(
        el('strong', 'talk-hint-title', l('Небольшая подсказка', 'Невелика підказка', 'A little hint')),
      );
      if (state.hint)
        hint.append(
          el(
            'p',
            '',
            l('Вспомни, как сказать', 'Пригадай, як сказати', 'Think how to say') + ' «' + state.hint + '».',
          ),
        );
      if (state.hint_start) {
        hint.append(
          el('span', 'talk-caption', l('Можно начать так', 'Можна почати так', 'You can start with')),
        );
        const opening = el('p', 'talk-hint-start', state.hint_start);
        opening.lang = 'cs';
        hint.append(opening);
      }
      body.append(hint);
    }
    if (state.phase === 'done') {
      heading.textContent = l('Практика завершена', 'Практику завершено', 'Practice complete');
      heading.className = 'talk-complete';
      const summary = el('div', 'talk-results');
      for (const r of state.results) summary.append(resultCard(r));
      body.append(summary);
    } else if (state.phase === 'between' && !state.last_skipped && state.results.length) {
      body.append(resultCard(state.results[state.results.length - 1]));
    }
    body.append(timerNote);
    if (state.phase === 'speaking') composer();
    if (state.phase === 'between' && !expired()) {
      nextSituation = button(
        l('Следующая ситуация', 'Наступна ситуація', 'Next situation'),
        () => turn('next'),
        true,
      );
      body.append(nextSituation);
    }
    body.append(
      button(
        state.phase === 'done' ? l('Готово', 'Готово', 'Done') : l('Завершить', 'Завершити', 'Finish'),
        () => turn('finish'),
      ),
    );
  }
  new MutationObserver(() => {
    if (panel.hidden) cancelAudio?.();
    else refresh();
  }).observe(panel, { attributes: true, attributeFilter: ['hidden'] });
  window.addEventListener('pagehide', () => cancelAudio?.());
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) cancelAudio?.();
  });
  onLanguageChange(() => {
    render();
    refresh();
  });
  refresh();
  return { start };
}
