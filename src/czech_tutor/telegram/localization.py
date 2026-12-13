"""Russian/Ukrainian service copy; Czech conversation is never translated here."""

# Copy paragraphs are kept intact for translation review.
# ruff: noqa: E501

_COPY = {
    "retry_voice": ("Повторить", "Повторити"),
    "retry_text": ("Речь распознана, но ответ не готов. Нажми «Повторить» — я отвечу по сохранённому тексту.", "Мовлення розпізнано, але відповіді немає. Натисни «Повторити», і я відповім за збереженим текстом."),
    "retry_audio": ("Не удалось распознать речь. Нажми «Повторить» — я возьму то же голосовое из чата.", "Не вдалося розпізнати мовлення. Натисни «Повторити», і я візьму те саме голосове з чату."),
    "retry_stale": ("Эта кнопка уже не действует. Открой /voice, чтобы проверить запись.", "Ця кнопка вже не діє. Відкрий /voice, щоб перевірити запис."),
    "retry_download": ("Не удалось загрузить запись из чата. Попробуй ещё раз чуть позже.", "Не вдалося завантажити запис із чату. Спробуй ще раз трохи пізніше."),
    "retry_duration": ("Голосовое · {seconds} с", "Голосове · {seconds} с"),
    "voice_done": ("На последнее голосовое уже есть ответ в чате.", "На останнє голосове вже є відповідь у чаті."),
    "uncertain_review": ("Разбор: неясные места", "Розбір: неясні місця"),
    "request_busy": (
        "Я ещё готовлю предыдущий ответ. Повтори это действие после него.",
        "Я ще готую попередню відповідь. Повтори цю дію після неї.",
    ),
    "request_unavailable": (
        "Сейчас не удалось принять сообщение. Попробуй чуть позже.",
        "Зараз не вдалося прийняти повідомлення. Спробуй трохи пізніше.",
    ),
    "request_timeout": (
        (
            "Обработка заняла слишком много времени. Если ответ не появился, проверь "
            "/voice или отправь новое сообщение."
        ),
        (
            "Обробка тривала надто довго. Якщо відповідь не з’явилася, перевір /voice "
            "або надішли нове повідомлення."
        ),
    ),
    "recover_copy": (
        "Копия сохранённого ответа, если он не появился в чате. Новая генерация не запускалась.",
        "Копія збереженої відповіді, якщо вона не з’явилася в чаті. Нову генерацію не запускали.",
    ),
    "recover_empty": (
        "В текущем разговоре нет сохранённого текстового ответа без подтверждённой доставки.",
        "У поточній розмові немає збереженої текстової відповіді без підтвердженої доставки.",
    ),
    "recover_usage": (
        "Отправь /recover без аргументов, чтобы получить последний сохранённый текстовый ответ.",
        "Надішли /recover без аргументів, щоб отримати останню збережену текстову відповідь.",
    ),
    "reset_done": (
        (
            "Новый разговор начат. Предыдущие сообщения больше не входят в контекст. "
            "Старые разборы и профиль сохранены. Можно выбрать новую тему."
        ),
        (
            "Новий діалог розпочато. Попередні повідомлення більше не входять у "
            "контекст. Старі розбори та профіль збережено. Можна обрати нову тему."
        ),
    ),
    "reset_error": (
        "Сейчас не удалось начать новый разговор. Попробуй /reset чуть позже.",
        "Зараз не вдалося почати новий діалог. Спробуй /reset трохи пізніше.",
    ),
    "profile": ("Профиль", "Профіль"),
    "profile_open": (
        "Открой профиль: настройки и оставшиеся квоты.",
        "Відкрий профіль: налаштування та залишок квот.",
    ),
    "profile_unavailable": ("Профиль пока не подключён.", "Профіль поки не підключено."),
    "command_unknown": (
        "Эта команда недоступна. Введи / в поле сообщения, чтобы открыть меню команд.",
        "Ця команда недоступна. Введи / у полі повідомлення, щоб відкрити меню команд.",
    ),
    "transcript": ("📖 Текст ответа", "📖 Текст відповіді"),
    "review": ("✏️ Посмотреть разбор", "✏️ Переглянути розбір"),
    "advice": ("💡 Посмотреть совет", "💡 Переглянути пораду"),
    "explanation": ("📖 Пояснение", "📖 Пояснення"),
    "send": ("✅ Отправить", "✅ Надіслати"),
    "edit": ("✏️ Изменить", "✏️ Змінити"),
    "cancel": ("❌ Отмена", "❌ Скасувати"),
    "check": ("🔄 Проверить", "🔄 Перевірити"),
    "recover": ("📩 Получить ответ", "📩 Отримати відповідь"),
    "confirmation": (
        "🎤 Распознанный текст:\n«{text}»\n\nОтправить репетитору или исправить?",
        "🎤 Розпізнаний текст:\n«{text}»\n\nНадіслати репетитору чи виправити?",
    ),
    "fallback": (
        (
            "Не удалось уверенно понять фразу. Можно повторить голосовое или исправить "
            "текст здесь:\n«{text}»\n\nРедактор необязателен — можем продолжить разговор."
        ),
        (
            "Не вдалося впевнено зрозуміти фразу. Можна повторити голосове або "
            "виправити текст тут:\n«{text}»\n\nРедактор необов’язковий — можемо продовжити "
            "розмову."
        ),
    ),
    "editing": (
        (
            "🎤 Текущий текст:\n«{text}»\n\n✏️ Нажми «Изменить»: текст в редакторе уже "
            "заполнен. Поправь нужный фрагмент и сохрани. После этого подтверди "
            "отправку в чате."
        ),
        (
            "🎤 Поточний текст:\n«{text}»\n\n✏️ Натисни «Змінити»: текст у редакторі вже "
            "заповнено. Виправ потрібний фрагмент і збережи. Потім підтвердь надсилання "
            "в чаті."
        ),
    ),
    "chat_edit": (
        (
            "✏️ Редактор пока не подключён. Скопируй текущий текст, исправь нужный "
            "фрагмент и отправь обычным сообщением. Не больше 2000 символов. После "
            "этого подтверди отправку. Вернуться к голосовому можно через /voice."
        ),
        (
            "✏️ Редактор поки не підключено. Скопіюй поточний текст, виправ потрібний "
            "фрагмент і надішли звичайним повідомленням. Не більше 2000 символів. Потім "
            "підтвердь надсилання. Повернутися до голосового можна через /voice."
        ),
    ),
    "unavailable_voice": (
        "Нет доступного голосового сообщения. Можно записать новое.",
        "Немає доступного голосового повідомлення. Можна записати нове.",
    ),
    "transcribing": (
        "🎤 Голосовое ещё распознаётся. Проверь немного позже или отмени его.",
        "🎤 Голосове ще розпізнається. Перевір трохи пізніше або скасуй його.",
    ),
    "saved_reply": (
        "Ответ репетитора сохранён. Нажми «Получить ответ», чтобы получить его.",
        "Відповідь репетитора збережено. Натисни «Отримати відповідь», щоб отримати її.",
    ),
    "generation_failed": (
        (
            "Не удалось получить ответ репетитора на это голосовое. Чтобы попробовать "
            "ещё раз, отправь новое сообщение."
        ),
        (
            "Не вдалося отримати відповідь репетитора на це голосове. Щоб спробувати ще "
            "раз, надішли нове повідомлення."
        ),
    ),
    "processing": (
        (
            "Голосовое уже принято. Ответ отправлен или ещё готовится. Если он не "
            "появился, проверь /voice немного позже."
        ),
        (
            "Голосове вже прийнято. Відповідь надіслано або ще готується. Якщо вона не "
            "з’явилася, перевір /voice трохи пізніше."
        ),
    ),
    "card_in_flight": (
        "Сообщение уже отправляется. Если оно не появится, проверь /voice чуть позже.",
        "Повідомлення вже надсилається. Якщо воно не з’явиться, перевір /voice трохи пізніше.",
    ),
    "cancelled": ("❌ Голосовое сообщение отменено.", "❌ Голосове повідомлення скасовано."),
    "submitted": ("✓ Исправленный текст отправлен.", "✓ Виправлений текст надіслано."),
    "voice_failed": (
        "Не удалось обработать это голосовое. Можно записать новое.",
        "Не вдалося обробити це голосове. Можна записати нове.",
    ),
    "empty": (
        "Не удалось распознать речь. Можно ввести текст или отменить голосовое.",
        "Не вдалося розпізнати мовлення. Можна ввести текст або скасувати голосове.",
    ),
    "too_long": (
        (
            "Текст слишком длинный. Сократи его до 2000 символов через «Изменить» или "
            "отмени голосовое."
        ),
        "Текст задовгий. Скороти його до 2000 символів через «Змінити» або скасуй голосове.",
    ),
    "pending": (
        "Ниже также доступны сохранённые ответы на прежние голосовые.",
        "Нижче також доступні збережені відповіді на попередні голосові.",
    ),
    "answer": ("📩 Ответ: {text}", "📩 Відповідь: {text}"),
    "saved_answer": ("📩 Сохранённый ответ", "📩 Збережена відповідь"),
    "not_connected": (
        "Голосовые пока не подключены. Пришли текст для практики чешского.",
        "Голосові поки не підключені. Надішли текст для практики чеської.",
    ),
    "duration": (
        "Голосовое слишком длинное. Запиши не больше 1 мин 30 с.",
        "Голосове задовге. Запиши не більше 1 хв 30 с.",
    ),
    "size": (
        "Размер голосового слишком большой. Максимум — 5 МБ.",
        "Розмір голосового завеликий. Максимум — 5 МБ.",
    ),
    "download": (
        "Не удалось загрузить аудио из Telegram. Попробуй ещё раз.",
        "Не вдалося завантажити аудіо з Telegram. Спробуй ще раз.",
    ),
    "no_audio": (
        "В голосовом нет аудио. Попробуй записать ещё раз.",
        "У голосовому немає аудіо. Спробуй записати ще раз.",
    ),
    "active": (
        "У тебя уже есть активное голосовое сообщение. Вернёмся к нему.",
        "У тебе вже є активне голосове повідомлення. Повернімося до нього.",
    ),
    "input_limit": (
        (
            "Слишком длинное сообщение. Сейчас можно отправить не больше {max_chars} "
            "символов. Сократи текст и отправь снова."
        ),
        (
            "Повідомлення задовге. Зараз можна надіслати не більше {max_chars} "
            "символів. Скороти текст і надішли знову."
        ),
    ),
    "empty_text": (
        "Текст не должен быть пустым. Пришли исправленный вариант или открой /voice.",
        "Текст не має бути порожнім. Надішли виправлений варіант або відкрий /voice.",
    ),
    "error": (
        "Сейчас не удалось получить ответ. Попробуй чуть позже.",
        "Зараз не вдалося отримати відповідь. Спробуй трохи пізніше.",
    ),
    "asr_error": (
        (
            "Не удалось проверить распознавание. Команда /voice покажет, "
            "что случилось с записью."
        ),
        (
            "Не вдалося перевірити розпізнавання. Команда /voice покаже, "
            "що сталося із записом."
        ),
    ),
    "voice_error": (
        "Сейчас не удалось обработать голосовое. Попробуй чуть позже через /voice.",
        "Зараз не вдалося обробити голосове. Спробуй трохи пізніше через /voice.",
    ),
    "delivery_error": (
        (
            "Не удалось отправить ответ. Он сохранён: нажми «Получить ответ». Вернуться "
            "к текущему голосовому можно через /voice."
        ),
        (
            "Не вдалося надіслати відповідь. Її збережено: натисни «Отримати "
            "відповідь». Повернутися до поточного голосового можна через /voice."
        ),
    ),
    "budget_balance": (
        "Остаток общего бюджета с учётом резервов:\nДень: ${day:.6f}\nМесяц: ${month:.6f}",
        (
            "Залишок загального бюджету з урахуванням резервів:\nДень: "
            "${day:.6f}\nМісяць: ${month:.6f}"
        ),
    ),
    "budget_daily": ("дневного", "денного"),
    "budget_monthly": ("месячного", "місячного"),
    "budget_warning": (
        (
            "Пилот: достигнут порог {threshold}% {scope} бюджета.\nУчтено с резервами: "
            "${spent:.6f} из ${limit:.6f}.\n/pilot_budget — остаток."
        ),
        (
            "Пілот: досягнуто порогу {threshold}% {scope} бюджету.\nВраховано з "
            "резервами: ${spent:.6f} із ${limit:.6f}.\n/pilot_budget — залишок."
        ),
    ),
    "setup_language": (
        "Выбери язык меню и объяснений. Практика останется на чешском.",
        "Вибери мову меню та пояснень. Практика залишиться чеською.",
    ),
    "setup_existing": (
        "Твой уровень — {level}. Можешь сразу продолжить разговор или изменить настройки.",
        "Твій рівень — {level}. Можеш одразу продовжити розмову або змінити налаштування.",
    ),
    "setup_level": (
        "Выбери свой уровень чешского. Если сомневаешься, выбери ближайший — потом можно поменять.",
        "Вибери свій рівень чеської. Якщо вагаєшся, вибери найближчий — потім можна змінити.",
    ),
    "setup_done": (
        "Отлично, начнём с уровня {level}! 🙌",
        "Чудово, почнімо з рівня {level}! 🙌",
    ),
    "setup_voice": (
        "Можешь писать или отправлять голосовые.",
        "Можеш писати або надсилати голосові повідомлення.",
    ),
    "setup_hint": (
        "Если забудешь слово, просто скажи его на родном языке.",
        "Якщо забудеш слово, просто скажи його рідною мовою.",
    ),
    "setup_text_hint": (
        "Если забудешь слово, просто напиши его на родном языке.",
        "Якщо забудеш слово, просто напиши його рідною мовою.",
    ),
    "setup_translation": (
        "Привет! Как дела? Что ты сегодня делал?",
        "Привіт! Як справи? Що ти сьогодні робив?",
    ),
    "start_voice": (
        "Ahoj! Как прошёл день? Расскажи по-чешски — текстом или голосовым до 1 мин 30 с.",
        "Ahoj! Як минув день? Розкажи чеською — текстом або голосовим до 1 хв 30 с.",
    ),
    "start_text": (
        "Ahoj! Как прошёл день? Расскажи об этом по-чешски в текстовом сообщении.",
        "Ahoj! Як минув день? Розкажи про це чеською в текстовому повідомленні.",
    ),
    "start_hint": (
        (
            "Если забудешь слово, опиши его или скажи по-русски или по-украински. Я "
            "подскажу, как сказать по-чешски."
        ),
        (
            "Якщо забудеш слово, опиши його або скажи українською чи російською. Я "
            "підкажу, як сказати чеською."
        ),
    ),
    "start_feedback": (
        "Если есть исправления, под ответом появится кнопка «Посмотреть разбор».",
        "Якщо є виправлення, під відповіддю з’явиться кнопка «Переглянути розбір».",
    ),
    "finish_shortcut": (
        (
            "/finish — подвести итог: о чём говорили, что получилось и что стоит "
            "повторить. Разговор сохранится."
        ),
        (
            "/finish — підбити підсумок: про що говорили, що вдалося та що варто "
            "повторити. Розмова збережеться."
        ),
    ),
    "help_intro": (
        "Пиши по-чешски о своём дне или разыграй ситуацию из жизни. "
        "Если не хватает слова, попроси подсказку. Если ответ не появился, /recover вернёт "
        "копию последнего сохранённого текстового ответа без новой генерации. Доступные команды:",
        "Пиши чеською про свій день або розіграй життєву ситуацію. "
        "Якщо бракує слова, попроси підказку. Якщо відповідь не з’явилася, /recover поверне "
        "копію останньої збереженої текстової відповіді без нової генерації. Доступні команди:",
    ),
    "start_quota_voice": (
        "Осталось голосовых — {voices}, ответов бота — {replies}.",
        "Залишок голосових — {voices}, відповідей бота — {replies}.",
    ),
    "start_quota_text": (
        "Осталось ответов бота — {replies}.",
        "Залишок відповідей бота — {replies}.",
    ),
}

_EN = {
    "retry_voice": "Retry",
    "retry_text": "I have the transcript. Tap Retry to get a reply using that text.",
    "retry_audio": "I couldn’t transcribe your message. Tap Retry to use the same recording from this chat.",
    "retry_stale": "This button has expired. Use /voice to check the recording.",
    "retry_download": "I couldn’t load the recording from this chat. Try again later.",
    "retry_duration": "Voice message · {seconds} s",
    "voice_done": "The reply to your last voice message is already in the chat.",
    "uncertain_review": "Review: unclear parts",
    "request_busy": "I am still preparing the previous reply. Try this action again afterwards.",
    "request_unavailable": "I could not accept your message right now. Please try again later.",
    "request_timeout": (
        "Processing took too long. If the reply has not appeared, check /voice or "
        "send a new message."
    ),
    "recover_copy": (
        "A copy of your saved reply, in case it did not appear in the chat. No new "
        "reply was generated."
    ),
    "recover_empty": "There is no saved text reply without confirmed delivery in this conversation.",
    "recover_usage": "Send /recover without arguments to receive the latest saved text reply.",
    "reset_done": (
        "A new conversation has started. Previous messages are no longer in "
        "context. Your previous reviews and profile are saved. You can choose a new "
        "topic."
    ),
    "reset_error": "I could not start a new conversation. Try /reset again later.",
    "profile": "Profile",
    "profile_open": "Open your profile for settings and remaining quotas.",
    "profile_unavailable": "The profile is not connected yet.",
    "command_unknown": (
        "This command is unavailable. Type / in the message field to open the command menu."
    ),
    "transcript": "📖 Reply text",
    "review": "✏️ View review",
    "advice": "💡 View suggestion",
    "explanation": "📖 Explanation",
    "send": "✅ Send",
    "edit": "✏️ Edit",
    "cancel": "❌ Cancel",
    "check": "🔄 Check",
    "recover": "📩 Get reply",
    "confirmation": "🎤 Recognized text:\n“{text}”\n\nSend it to the tutor or edit it?",
    "fallback": (
        "I could not understand the phrase confidently. Record another voice "
        "message or edit the text here:\n“{text}”\n\nEditing is optional — we can "
        "continue the conversation."
    ),
    "editing": (
        "🎤 Current text:\n“{text}”\n\n✏️ Tap “Edit”: the editor is already filled in. "
        "Correct the relevant part and save, then confirm sending in the chat."
    ),
    "chat_edit": (
        "✏️ The editor is not connected yet. Copy the current text, edit the "
        "relevant part and send it as a regular message, up to 2000 characters. "
        "Then confirm sending. Return to your voice message with /voice."
    ),
    "unavailable_voice": "There is no available voice message. You can record a new one.",
    "transcribing": (
        "🎤 Your voice message is still being transcribed. Check again later or cancel it."
    ),
    "saved_reply": "Your tutor reply is saved. Tap “Get reply” to receive it.",
    "generation_failed": (
        "I could not get a tutor reply for this voice message. Send a new message to try again."
    ),
    "processing": (
        "Your voice message has been accepted. The reply was sent or is still being "
        "prepared. If it has not appeared, check /voice later."
    ),
    "card_in_flight": "The message is already being sent. If it does not appear, check /voice later.",
    "cancelled": "❌ Voice message cancelled.",
    "submitted": "✓ Edited text sent.",
    "voice_failed": "I could not process this voice message. You can record a new one.",
    "empty": "I could not recognize any speech. Enter text or cancel the voice message.",
    "too_long": (
        "The text is too long. Use “Edit” to shorten it to 2000 characters or "
        "cancel the voice message."
    ),
    "pending": "Saved replies to earlier voice messages are also available below.",
    "answer": "📩 Reply: {text}",
    "saved_answer": "📩 Saved reply",
    "not_connected": "Voice messages are not connected yet. Send text to practise Czech.",
    "duration": "The voice message is too long. Record up to 1 minute 30 seconds.",
    "size": "The voice message is too large. The maximum is 5 MB.",
    "download": "I could not download the audio from Telegram. Please try again.",
    "no_audio": "There is no audio in this voice message. Try recording again.",
    "active": "You already have an active voice message. Let’s return to it.",
    "input_limit": (
        "The message is too long. You can send up to {max_chars} characters. "
        "Shorten it and send it again."
    ),
    "empty_text": "The text cannot be empty. Send an edited version or open /voice.",
    "error": "I could not get a reply right now. Please try again later.",
    "asr_error": (
        "I couldn’t check the transcription. Use /voice to check "
        "the recording’s status."
    ),
    "voice_error": "I could not process the voice message right now. Try /voice again later.",
    "delivery_error": (
        "I could not send the reply. It is saved: tap “Get reply”. Return to your "
        "current voice message with /voice."
    ),
    "budget_balance": (
        "Remaining shared budget including reservations:\nDay: ${day:.6f}\nMonth: ${month:.6f}"
    ),
    "budget_daily": "daily",
    "budget_monthly": "monthly",
    "budget_warning": (
        "Pilot: {threshold}% of the {scope} budget reached.\nIncluding reservations: "
        "${spent:.6f} of ${limit:.6f}.\n/pilot_budget — remaining budget."
    ),
    "setup_language": "Choose the language for menus and explanations. Practice stays in Czech.",
    "setup_existing": "Your level is {level}. Continue the conversation or change your settings.",
    "setup_level": (
        "Choose your Czech level. If unsure, choose the closest one — you can change it later."
    ),
    "setup_done": "Great, let’s start at level {level}! 🙌",
    "setup_voice": "You can type or send voice messages.",
    "setup_hint": "If you forget a word, just say it in your own language.",
    "setup_text_hint": "If you forget a word, just write it in your own language.",
    "setup_translation": "Hi! How are you? What did you do today?",
    "start_voice": (
        "Ahoj! How was your day? Tell me in Czech — by text or a voice message up "
        "to 1 minute 30 seconds."
    ),
    "start_text": "Ahoj! How was your day? Tell me about it in a Czech text message.",
    "start_hint": (
        "If you forget a word, describe it or say it in English, Ukrainian or "
        "Russian. I will help you say it in Czech."
    ),
    "start_feedback": "If there are corrections, a “View review” button will appear below the reply.",
    "finish_shortcut": (
        "/finish — see a recap: what you discussed, what went well and what to "
        "revisit. The conversation is saved."
    ),
    "help_intro": (
        "Write in Czech about your day or practise a real-life situation. Ask for a "
        "hint if you need a word. If a reply does not appear, /recover returns a "
        "copy of the latest saved text reply without generating a new one. "
        "Available commands:"
    ),
    "start_quota_voice": "Remaining voice messages: {voices}; bot replies: {replies}.",
    "start_quota_text": "Remaining bot replies: {replies}.",
}


def ui(key: str, language: str = "ru", **values: object) -> str:
    return (_EN[key] if language == "en" else _COPY[key][1 if language == "uk" else 0]).format(
        **values
    )
