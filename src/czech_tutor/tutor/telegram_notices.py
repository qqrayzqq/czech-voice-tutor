"""Short first choice, with the displayed wording recorded in the permission ledger."""

TELEGRAM_VERSION = "tg-20261212-v4"
WELCOME = {
    "ru": (
        "Ahoj! 🇨🇿 Добро пожаловать в Česky spolu!\n\n"
        "Давай учить чешский через настоящие разговоры.\n\n"
        "🎙️ Общайся голосом или текстом.\n"
        "✍️ Получай исправления с объяснениями.\n"
        "🧠 Сохраняй новые слова и учись использовать их в разговоре.\n\n"
        "Не бойся ошибаться — для этого мы здесь и собрались."
    ),
    "uk": (
        "Ahoj! 🇨🇿 Вітаю в Česky spolu!\n\n"
        "Вивчаймо чеську в реальних розмовах.\n\n"
        "🎙️ Спілкуйся голосом або текстом.\n"
        "✍️ Отримуй виправлення з поясненнями.\n"
        "🧠 Зберігай нові слова й учися вживати їх у розмові.\n\n"
        "Не бійся помилятися — ми тут для того, щоб учитися."
    ),
    "en": (
        "Ahoj! 🇨🇿 Welcome to Česky spolu!\n\n"
        "Let’s learn Czech through real conversations.\n\n"
        "🎙️ Send a voice message or type your reply.\n"
        "✍️ Get corrections with clear explanations.\n"
        "🧠 Save new words and practise using them in conversation.\n\n"
        "It’s fine to make mistakes. That’s how we learn!"
    ),
}
_CONSENT = {
    "ru": (
        "Начиная занятия, ты разрешаешь сохранять учебную историю и обрабатывать "
        "сообщения, включая голосовые, с помощью ИИ для обучения. "
        "Согласие можно отозвать в настройках."
    ),
    "uk": (
        "Починаючи заняття, ти дозволяєш зберігати історію навчання й обробляти "
        "повідомлення, зокрема голосові, за допомогою ШІ для навчання. "
        "Згоду можна відкликати в налаштуваннях."
    ),
    "en": (
        "By starting, you agree to let us save your learning history and use AI to process "
        "your messages, including voice messages, for your lessons. "
        "You can withdraw consent in settings."
    ),
}
TEXT_NOTICE = {lang: f"{intro}\n\n{_CONSENT[lang]}" for lang, intro in WELCOME.items()}
VOICE_NOTICE = {
    "ru": "Голосовой формат выключен. Продолжай текстом или включи голос в настройках.",
    "uk": "Голосовий формат вимкнено. Продовжуй текстом або ввімкни голос у налаштуваннях.",
    "en": "Voice practice is off. Keep typing or enable voice in settings.",
}
WITHDRAW_NOTICE = {
    "ru": "Что приостановить? История сохранится. Удаление данных — /data_rights.",
    "uk": "Що призупинити? Історія збережеться. Видалення даних — /data_rights.",
    "en": "What would you like to pause? History is kept. Data deletion — /data_rights.",
}


def telegram_notice(language: str, purpose: str, action: str) -> str:
    if action == "withdraw":
        return WITHDRAW_NOTICE[language]
    return (VOICE_NOTICE if purpose == "voice_processing" else TEXT_NOTICE)[language]
