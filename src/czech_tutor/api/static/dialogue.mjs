import { setButtonWaiting } from './button-waiting.mjs';
import { learningClient } from './learning-client.mjs';
import { getLanguage, onLanguageChange } from './localization.mjs';

let activeButton = null;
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
  b.addEventListener('click', (event) => { activeButton = b; try { fn(event); } finally { activeButton = null; } });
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
  // Advertise the handshake here so mixed cached modules remain compatible.
  const api = learningClient(telegram.initData, (url, options) => {
    if (url === '/api/learning/dialogue') options.headers['X-Practice-Timer'] = 'ready';
    if (options.method === 'GET') return fetch(url, options);
    invalidate();
    return fetch(url, options).finally(invalidate);
  });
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
    permissionVersion = 0,
    clearRecordingPosition = () => {},
    clock,
    ask = false,
    generation = 0,
    focusAfterRender,
    focusSelection,
    serverOffset = 0,
    latestServerTime = -Infinity,
    lastClockStart,
    lastClockLeft = 300,
    preparingTimer = false,
    pageActive = true;
  // Only an idle screen can skip a read. Never reuse an active session's clock.
  let idleAt = 0, version = 0;
  function forget() {
    idleAt = 0;
    version++;
  }
  function invalidate() {
    window.dispatchEvent(new Event('cvt-learning-change'));
  }
  window.addEventListener('cvt-learning-change', forget);
  window.addEventListener('pagehide', forget);
  telegram.onEvent?.('deactivated', forget);
  document.addEventListener('change', event => {
    if (event.target.name === 'language_level') forget();
  });
  const msg = (s) => {
    status.classList.remove('is-announcement');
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
    if (['privacy_permission_required', '403', '401'].includes(err.message)) {
      invalidate();
      state = undefined;
      draft = '';
      ask = false;
      clearInterval(clock);
      root.append(status);
      body.replaceChildren(privacy());
      if (err.message === '401') {
        msg(l('Открой приложение заново из чата.', 'Відкрий застосунок знову з чату.', 'Reopen the app from chat.'));
        return;
      }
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
  function syncClock(snapshot) {
    const at = Date.parse(snapshot?.server_now);
    // Idempotent replays carry the original timestamp and must not restart the clock.
    if (Number.isFinite(at) && at > latestServerTime) {
      latestServerTime = at; serverOffset = at - Date.now();
    }
  }
  async function ready() {
    syncClock(state);
    if (state?.mode !== 'quick' || state.phase !== 'speaking' || state.started) return;
    preparingTimer = true;
    render(); body.inert = true;
    try {
      state = await api('dialogue', { action: 'ready', expected_revision: state.revision });
      syncClock(state);
    } finally {
      preparingTimer = false;
      if (!state.started) { render(); body.inert = true; }
    }
  }
  function renderAtComposer() {
    const input = body.querySelector('.talk-input');
    const top = input?.getBoundingClientRect().top;
    const y = window.scrollY;
    render();
    const updated = body.querySelector('.talk-input');
    window.scrollTo(0, updated && Number.isFinite(top) ? window.scrollY + updated.getBoundingClientRect().top - top : y);
  }
  function showComposer() {
    const input = body.querySelector('.talk-input');
    const controls = body.querySelector('.talk-buttons');
    if (!input || !controls) return;
    const nav = document.querySelector('.app-nav')?.getBoundingClientRect().top;
    const bottom = Number.isFinite(nav) ? Math.min(innerHeight, nav) - 12 : innerHeight - 12;
    const top = input.getBoundingClientRect().top;
    const end = controls.getBoundingClientRect().bottom;
    if (end > bottom) window.scrollBy(0, end - bottom);
    else if (top < 12) window.scrollBy(0, top - 12);
  }
  async function run(task, label = '', trigger = activeButton, preserveComposer = false) {
    if (busy || cancelAudio) return;
    generation++;
    busy = true;
    let restoreTrigger = () => {};
    if (trigger) {
      restoreTrigger = setButtonWaiting(trigger, label || l('Сохраняю…', 'Зберігаю…', 'Saving…'));
    }
    root.append(status);
    body.inert = true;
    topics.inert = true;
    msg(label);
    if (trigger) status.classList.add('is-announcement');
    try {
      await task();
      await ready();
      msg('');
      if (preserveComposer) renderAtComposer();
      else render();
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
      } else {
        if (preserveComposer) renderAtComposer();
        displayError(e);
      }
    } finally {
      busy = false;
      restoreTrigger();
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
      if (preserveComposer) showComposer();
    }
  }
  async function refresh() {
    if (panel.hidden || busy || cancelAudio) return;
    const age = Date.now() - idleAt;
    if (state?.phase === 'idle' && idleAt && age >= 0 && age < 30000) return;
    const token = ++generation;
    const reading = version;
    idleAt = 0;
    busy = true;
    body.inert = true;
    root.setAttribute('aria-busy', 'true');
    // Keep the existing layout during revalidation; announce only a slow read.
    const waiting = setTimeout(() => {
      if (!state || state.phase === 'idle') msg(l('Обновляю практику…', 'Оновлюю практику…', 'Updating practice…'));
    }, state ? 1200 : 350);
    try {
      const current = await api('dialogue');
      if (token !== generation) return;
      if (state && current.revision !== state.revision) {
        draft = '';
        ask = false;
      }
      state = current;
      syncClock(state);
      if (state.phase === 'idle' && version === reading) idleAt = Date.now();
      if (!panel.hidden && !document.hidden) await ready();
      msg('');
      render();
    } catch (e) {
      if (token !== generation) return;
      idleAt = 0;
      displayError(e);
      if ((!state || state.phase === 'idle') && (e.name === 'AbortError' || e instanceof TypeError || /^5..$/.test(e.message))) {
        state = undefined;
        root.append(status);
        body.replaceChildren(button(l('Попробовать ещё раз', 'Спробувати ще раз', 'Try again'), () => refresh(), true));
      }
    } finally {
      clearTimeout(waiting);
      if (token === generation) {
        busy = false;
        body.inert = false;
        root.removeAttribute('aria-busy');
      }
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
        if (action === 'start' || action === 'next' || (action === 'finish' && state.phase === 'idle')) focusAfterRender = '.talk-title h2';
      },
      action === 'answer' ? l('Проверяю…', 'Перевіряю…', 'Checking…') : action === 'hint' ? l('Подсказка…', 'Підказка…', 'Hint…') : l('Секунду…', 'Секунду…', 'One moment…'),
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
    const permissionToken = ++permissionVersion;
    cancelAudio = () => { permissionVersion++; msg(''); };
    const voiceButton = activeButton;
    const restorePermission = voiceButton ? setButtonWaiting(voiceButton, l('Микрофон…', 'Мікрофон…', 'Microphone…')) : () => {};
    msg(l('Разреши доступ к микрофону.', 'Дозволь доступ до мікрофона.', 'Allow microphone access.'));
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      cancelAudio = null;
      if (permissionToken !== permissionVersion || panel.hidden || document.hidden) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const rec = new MediaRecorder(stream);
      const chunks = [];
      let stopped = false, failed = false;
      let sending = false,
        timer, ticker, startedAt;
      const stop = (send, automatic = false) => {
        if (stopped) return;
        stopped = true;
        controls.querySelector('.talk-recording-dot')?.remove();
        const phase = controls.querySelector('.talk-recording > span');
        // Preserve text nodes: replacing them can move WebKit's scroll anchor.
        if (phase) phase.firstChild.data = l('Остановлено', 'Зупинено', 'Stopped');
        const elapsed = controls.querySelector('.talk-recording-time');
        if (elapsed) elapsed.firstChild.data = '0:' + String(automatic ? 15 : Math.min(15, Math.floor((performance.now() - startedAt) / 1000))).padStart(2, '0') + ' / 0:15';
        const note = controls.querySelector('.talk-recording-note');
        if (note) note.firstChild.data = send ? l('Проверь текст перед отправкой ответа.', 'Перевір текст перед надсиланням відповіді.', 'Check the text before sending your answer.') : '';
        controls.querySelectorAll('button').forEach(node => { node.disabled = true; });
        clearTimeout(timer);
        clearInterval(ticker);
        sending = send;
        msg(l('Запись остановлена.', 'Запис зупинено.', 'Recording stopped.'));
        status.classList.add('is-announcement');
        if (rec.state === 'recording') rec.stop();
        stream.getTracks().forEach((t) => t.stop());
      };
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = () => {
        if (!stopped) stop(false);
        clearInterval(ticker);
        cancelAudio = null;
        body.inert = false;
        if (!sending) {
          msg(failed ? l('Не удалось записать голос. Попробуй ещё раз.', 'Не вдалося записати голос. Спробуй ще раз.', 'Recording failed. Try again.') : l('Запись отменена.', 'Запис скасовано.', 'Recording cancelled.'));
          if (pageActive && !panel.hidden && !document.hidden) {
            renderAtComposer(); showComposer();
          } else render();
          return;
        }
        run(
          async () => {
            try {
              const audio = await pcm(new Blob(chunks, { type: rec.mimeType }));
              const r = await fetch('/api/learning/dictate/' + crypto.randomUUID(), {
                method: 'POST',
                headers: {
                  'X-Telegram-Init-Data': telegram.initData,
                  'Content-Type': 'application/octet-stream',
                  'X-Practice-Timer': 'ready',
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
          l('Распознаю…', 'Розпізнаю…', 'Transcribing…'),
          send,
          true,
        );
      };
      rec.onstart = () => {
        if (stopped || rec.state !== 'recording') return;
        startedAt = performance.now();
        const indicator = el('div', 'talk-recording');
        indicator.append(el('span', 'talk-recording-dot'), el('span', '', l('Запись', 'Запис', 'Recording')));
        const elapsed = el('span', 'talk-recording-time', '0:00 / 0:15');
        indicator.append(elapsed);
        controls.prepend(indicator);
        controls.append(el('p', 'talk-recording-note', l('Через 15 секунд автоматически распознаем речь.', 'Через 15 секунд автоматично розпізнаємо мовлення.', 'Auto-stop and transcription after 15 seconds.')));
        ticker = setInterval(() => { elapsed.firstChild.data = '0:' + String(Math.min(15, Math.floor((performance.now() - startedAt) / 1000))).padStart(2, '0') + ' / 0:15'; }, 200);
        timer = setTimeout(() => stop(true, true), 15000);
        msg(l('Запись началась.', 'Запис почався.', 'Recording started.'));
        status.classList.add('is-announcement');
        (stream.getAudioTracks?.() || stream.getTracks()).forEach(track => {
          const interrupted = () => { if (!stopped) { failed = true; stop(false); } };
          track.addEventListener?.('ended', interrupted, { once: true });
          track.addEventListener?.('mute', interrupted, { once: true });
          if (track.muted || track.readyState === 'ended') interrupted();
        });
      };
      rec.onerror = () => { failed = true; stop(false); };
      rec.start();
      cancelAudio = () => stop(false);
      input.disabled = true;
      const send = button(l('Остановить', 'Зупинити', 'Stop'), () => stop(true), true);
      controls.classList.add('is-recording');
      controls.replaceChildren(send, button(l('Отменить', 'Скасувати', 'Cancel'), cancelAudio));
      let offset = 0;
      let positionFrame;
      const position = () => {
        positionFrame = null;
        if (!controls.isConnected) return;
        const box = controls.getBoundingClientRect();
        const naturalTop = box.top - offset;
        const nav = Number.parseFloat(getComputedStyle(root).getPropertyValue('--bottom-nav-height')) || 76;
        const lower = Math.max(8, innerHeight - nav - 10 - box.height);
        offset = Math.min(lower, Math.max(8, naturalTop)) - naturalTop;
        controls.style.translate = '0 ' + offset + 'px';
      };
      const schedulePosition = () => { if (!positionFrame) positionFrame = requestAnimationFrame(position); };
      window.addEventListener('scroll', schedulePosition, { passive: true });
      window.addEventListener('resize', schedulePosition);
      clearRecordingPosition = () => {
        cancelAnimationFrame(positionFrame);
        window.removeEventListener('scroll', schedulePosition);
        window.removeEventListener('resize', schedulePosition);
        controls.style.translate = '';
      };
      schedulePosition();

    } catch (error) {
      if (permissionToken !== permissionVersion || panel.hidden || document.hidden) { msg(''); return; }
      stream?.getTracks().forEach((t) => t.stop());
      if (error.name === 'NotAllowedError') msg(l('Нет доступа к микрофону. Разреши его в настройках и попробуй снова.', 'Немає доступу до мікрофона. Дозволь його в налаштуваннях і спробуй знову.', 'Microphone access denied. Allow it in settings and try again.'));
      else displayError(new Error('voice'));
    } finally {
      restorePermission();
      if (!stream) cancelAudio = null;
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
        ? l('Верно с первой попытки', 'Правильно з першої спроби', 'Correct on the first attempt')
        : outcome(r.outcome);
    result.append(el('span', 'talk-outcome', label), el('strong', 'talk-target', r.target));
    const target = result.querySelector('.talk-target');
    target.lang = 'cs';
    if (r.recent_review) result.append(el('p', 'talk-sub', l('Слово недавно было в карточках. Проверим ещё раз после перерыва.', 'Слово нещодавно було в картках. Перевіримо ще раз після перерви.', 'This word was recently in your cards. We will check it again after a break.')));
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
          l('Следующая практика в диалоге:', 'Наступна практика в діалозі:', 'Next dialogue practice:') +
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
    clearRecordingPosition();
    clearRecordingPosition = () => {};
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
        : state.has_dialogue_history
          ? l('Доступные ситуации пройдены. Новые появятся по расписанию диалогов. Можно добавить выражение или начать разговор ниже.', 'Доступні ситуації пройдено. Нові з’являться за розкладом діалогів. Можна додати вираз або почати розмову нижче.', 'Available situations are complete. New ones follow the dialogue schedule. Add a phrase or start a conversation below.')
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
    const expired = () => quick && (state.started ? practiceTimeLeft(state.started, Date.now() + serverOffset) : 300) === 0;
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
        if (state.started !== lastClockStart) { lastClockStart = state.started; lastClockLeft = 300; }
        const left = Math.min(lastClockLeft, state.started ? practiceTimeLeft(state.started, Date.now() + serverOffset) : 300);
        lastClockLeft = left;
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
      for (const r of [...state.results].reverse()) summary.append(resultCard(r));
      body.append(summary);
    } else if (state.phase === 'between' && !state.last_skipped && state.results.length) {
      body.append(resultCard(state.results[state.results.length - 1]));
    }
    body.append(timerNote);
    if (state.phase === 'speaking') {
      if (quick && !state.started) {
        const startTimer = button(l('Начать отсчёт', 'Почати відлік', 'Start timer'), () => turn('ready'), true);
        if (preparingTimer) {
          startTimer.disabled = true;
          setButtonWaiting(startTimer, l('Готовлю…', 'Готую…', 'Preparing…'));
        }
        body.append(startTimer);
      }
      else composer();
    }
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
  window.addEventListener('pagehide', () => { pageActive = false; cancelAudio?.(); });
  window.addEventListener('pageshow', () => { pageActive = true; });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { forget(); cancelAudio?.(); }
    else if (state?.mode === 'quick' && state.phase === 'speaking' && !state.started) refresh();
  });
  onLanguageChange(() => {
    forget();
    render();
    refresh();
  });
  refresh();
  return { start };
}
