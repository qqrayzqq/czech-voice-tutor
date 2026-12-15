"""Versioned platform authorisation, distinct from a universal GDPR legal basis.

Enforcement stays off until the final notice, account facts and age scenario are approved.
No Telegram contents, username, IP or initData enter this ledger.
"""

from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.card_audio import erase_personal_audio
from czech_tutor.persistence.models.permission import PermissionEvent, PermissionState
from czech_tutor.tutor.telegram_notices import TELEGRAM_VERSION, telegram_notice

NOTICE_VERSION = "2026-12-11-draft1"
PURPOSES = ("text_practice", "voice_processing")
# NOTICE_VERSION stays stable for the permission scope and the unchanged reminders.
MINI_APP_VERSION = "app-2026-12-12-v3"
MINI_APP_NOTICE = {
    "ru": (
        "Для занятий сохраняем сообщения, слова и прогресс и используем ИИ для ответов "
        "и переводов. Голосовой формат отправляет аудио сервису распознавания. "
        "Выбери формат ниже. Подробности — в политике. Выбор можно отозвать в настройках."
    ),
    "uk": (
        "Для занять зберігаємо повідомлення, слова й прогрес і використовуємо ШІ для "
        "відповідей та перекладів. Голосовий формат передає аудіо сервісу розпізнавання. "
        "Обери формат нижче. Подробиці — у політиці. Вибір можна відкликати в налаштуваннях."
    ),
    "en": (
        "We save practice messages, words and progress and use AI for replies and translations. "
        "Voice practice sends audio to a transcription service. Choose your format below. "
        "Details are in the privacy policy. Withdraw your choice in settings."
    ),
}
_OPERATOR = {
    "ru": "Оператор: Vladyslav Asyrbabayan, OSVČ, IČO 30349575; контакт @qqrayzqq. ",
    "uk": "Оператор: Vladyslav Asyrbabayan, OSVČ, IČO 30349575; контакт @qqrayzqq. ",
    "en": "Operator: Vladyslav Asyrbabayan, OSVČ, IČO 30349575; contact @qqrayzqq. ",
}
NOTICE = {lang: _OPERATOR[lang] + text for lang, text in MINI_APP_NOTICE.items()}
REMINDER_NOTICE = {
    "ru": (
        "Добровольные напоминания о практике в выбранные дни и время. "
        "Отключить можно в настройках или кнопкой в сообщении."
    ),
    "uk": (
        "Добровільні нагадування про практику у вибрані дні та час. "
        "Вимкнути можна в налаштуваннях або кнопкою в повідомленні."
    ),
    "en": (
        "Optional practice reminders on your chosen days and time. "
        "Turn them off in settings or using the message button."
    ),
}


def language_key(language: str) -> str:
    return language if language in NOTICE else "ru"


def notice_version(source: str, purpose: str) -> str:
    if purpose == "practice_reminders":
        return NOTICE_VERSION
    return TELEGRAM_VERSION if source == "telegram" else MINI_APP_VERSION


def notice_hash(
    language: str,
    purpose: str,
    *,
    source: str = "api",
    action: str = "grant",
    displayed_purpose: str | None = None,
) -> str:
    language = language_key(language)
    version = notice_version(source, purpose)
    if purpose == "practice_reminders":
        text = REMINDER_NOTICE[language]
    elif source == "telegram":
        text = telegram_notice(language, displayed_purpose or purpose, action)
    else:
        text = MINI_APP_NOTICE[language]
    return sha256(f"{version}\n{purpose}\n{text}".encode()).hexdigest()


def append_permission_event(
    session: AsyncSession,
    user_id: int,
    purpose: str,
    action: str,
    language: str,
    source: str,
    *,
    displayed_purpose: str | None = None,
) -> None:
    language = language_key(language)
    session.add(
        PermissionEvent(
            user_id=user_id,
            purpose=purpose,
            action=action,
            # State tracks the shared permission contract, evidence tracks the surface.
            version=notice_version(source, purpose),
            notice_hash=notice_hash(
                language, purpose, source=source, action=action, displayed_purpose=displayed_purpose
            ),
            language=language,
            source=source,
            created_at=datetime.now(UTC),
        )
    )


class StalePermission(ValueError):
    pass


class PermissionRequired(ValueError):
    pass


class PermissionService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], *, enforced: bool = False):
        self.sessions = sessions
        self.enforced = enforced

    async def allowed(self, user_id: int, *, voice: bool = False) -> bool:
        if not self.enforced:
            return True
        async with self.sessions.begin() as session:
            required = PURPOSES if voice else PURPOSES[:1]
            granted = await session.execute(
                select(PermissionState.purpose).where(
                    PermissionState.user_id == user_id,
                    PermissionState.purpose.in_(required),
                    PermissionState.granted.is_(True),
                    PermissionState.version == NOTICE_VERSION,
                )
            )
            return set(granted.scalars()) == set(required)

    async def require(self, user_id: int, *, voice: bool = False) -> None:
        if not await self.allowed(user_id, voice=voice):
            raise PermissionRequired("Current platform permission is required.")

    async def status(self, user_id: int, language: str):
        language = language_key(language)
        result = dict(
            enforced=self.enforced,
            version=MINI_APP_VERSION,
            notice_hash=notice_hash(language, "text_practice"),
            language=language,
            notice=NOTICE[language],
            mini_app_notice=MINI_APP_NOTICE[language],
            reminder_notice=REMINDER_NOTICE[language],
        )
        async with self.sessions.begin() as session:
            for purpose in PURPOSES:
                row = await session.get(PermissionState, (user_id, purpose))
                result[purpose] = {
                    "granted": bool(row and row.granted and row.version == NOTICE_VERSION),
                    "revision": row.revision if row else 0,
                }
        return result

    async def change(
        self,
        user_id: int,
        purpose: str,
        action: str,
        version: str,
        revision: int,
        language: str,
        source: str,
        *,
        text_revision: int | None = None,
    ) -> bool:
        if purpose not in PURPOSES or action not in ("grant", "withdraw", "refuse"):
            raise ValueError("Invalid permission action.")
        if version != notice_version(source, purpose):
            raise StalePermission("Notice version changed.")
        async with self.sessions.begin() as session:
            if purpose == "voice_processing" and action != "withdraw" and source == "telegram":
                # Lock in text → voice order so a withdraw/regrant invalidates earlier prompts.
                text = (
                    await session.execute(
                        select(PermissionState)
                        .where(
                            PermissionState.user_id == user_id,
                            PermissionState.purpose == "text_practice",
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if (
                    not text
                    or not text.granted
                    or text.version != NOTICE_VERSION
                    or text.revision != text_revision
                ):
                    raise StalePermission("Text permission changed.")
            await session.execute(
                insert(PermissionState)
                .values(user_id=user_id, purpose=purpose)
                .on_conflict_do_nothing(index_elements=["user_id", "purpose"])
            )
            row = (
                await session.execute(
                    select(PermissionState)
                    .where(
                        PermissionState.user_id == user_id,
                        PermissionState.purpose == purpose,
                    )
                    .with_for_update()
                )
            ).scalar_one()
            if row.revision != revision:
                if (
                    row.revision == revision + 1
                    and row.last_action == action
                    and row.version == NOTICE_VERSION
                ):
                    return False  # Exact retry, including old duplicate buttons.
                raise StalePermission("Permission action is stale.")
            row.granted = action == "grant"
            row.version = NOTICE_VERSION
            row.last_action = action
            row.revision += 1
            if purpose == "text_practice" and action != "grant":
                await erase_personal_audio(session, user_id)
            append_permission_event(session, user_id, purpose, action, language, source)
        return True

    async def begin_practice(
        self,
        user_id: int,
        allow_voice: bool,
        version: str,
        revision: int,
        voice_revision: int,
        language: str,
        source: str,
    ) -> bool:
        """Record one explicit format choice atomically, in text → voice lock order."""
        if version != notice_version(source, "text_practice"):
            raise StalePermission("Notice version changed.")
        async with self.sessions.begin() as session:
            rows = []
            for purpose in PURPOSES:
                await session.execute(
                    insert(PermissionState)
                    .values(user_id=user_id, purpose=purpose)
                    .on_conflict_do_nothing(index_elements=["user_id", "purpose"])
                )
                rows.append(
                    (
                        await session.execute(
                            select(PermissionState)
                            .where(
                                PermissionState.user_id == user_id,
                                PermissionState.purpose == purpose,
                            )
                            .with_for_update()
                        )
                    ).scalar_one()
                )
            expected = (revision, voice_revision)
            actions = ("grant", "grant" if allow_voice else "refuse")
            if any(row.revision != rev for row, rev in zip(rows, expected, strict=True)):
                if all(
                    row.revision == rev + 1
                    and row.last_action == action
                    and row.version == NOTICE_VERSION
                    for row, rev, action in zip(rows, expected, actions, strict=True)
                ):
                    return False
                raise StalePermission("Practice format changed.")
            for row, action in zip(rows, actions, strict=True):
                row.granted = action == "grant"
                row.version = NOTICE_VERSION
                row.last_action = action
                row.revision += 1
                append_permission_event(
                    session,
                    user_id,
                    row.purpose,
                    action,
                    language,
                    source,
                    displayed_purpose="text_practice",
                )
        return True
