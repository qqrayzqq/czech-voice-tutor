"""Reply-keyboard choices for the learner's existing profile."""

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

LANGUAGES = {"🌐 Українська": "uk", "🌐 Русский": "ru", "🌐 English": "en"}
LEVELS = {f"📘 {level}": level for level in ("A1", "A2", "B1", "B2", "C1", "C2")}


def telegram_language(code: str | None) -> str:
    locale = (code or "").lower().split("-")[0]
    return locale if locale in {"ru", "uk", "en"} else "ru"


def choice_keyboard(labels: dict[str, str], columns: int) -> ReplyKeyboardMarkup:
    buttons = [KeyboardButton(text=label) for label in labels]
    return ReplyKeyboardMarkup(
        keyboard=[buttons[pos : pos + columns] for pos in range(0, len(buttons), columns)],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
