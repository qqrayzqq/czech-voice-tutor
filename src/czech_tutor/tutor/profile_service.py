from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.users import (
    get_user,
    update_answer_length,
    update_interface_language,
    update_language_level,
    update_response_mode,
    upsert_user,
)
from czech_tutor.tutor.schemas import (
    ProfileSettings,
    ProfileUsage,
    UpdateAnswerLength,
    UpdateInterfaceLanguage,
    UpdateLanguageLevel,
    UpdateResponseMode,
)
from czech_tutor.tutor.usage_service import UsageGuard


async def load_profile_usage(guard: UsageGuard, telegram_user_id: int) -> ProfileUsage:
    """Use the same quota policy as Telegram; never expose global spend."""
    snapshot = await guard.snapshot(telegram_user_id)
    period = snapshot.period
    tier = "practice" if snapshot.practice_day else period
    return ProfileUsage(
        period=period,
        reset_at=snapshot.reset_at,
        asr_remaining=snapshot.asr_remaining,
        asr_limit=None if period == "admin" else getattr(guard.policy, f"{tier}_asr"),
        asr_seconds_remaining=snapshot.asr_seconds_remaining,
        asr_seconds_limit=None if period == "admin" else getattr(guard.policy, f"{tier}_seconds"),
        llm_remaining=snapshot.llm_remaining,
        llm_limit=None if period == "admin" else getattr(guard.policy, f"{tier}_llm"),
        tts_remaining=snapshot.tts_remaining,
        tts_limit=None if period == "admin" else getattr(guard.policy, f"{tier}_tts"),
    )


async def load_profile(
    session: AsyncSession,
    telegram_user_id: int,
) -> ProfileSettings | None:
    """Build a profile DTO for an existing learner in the caller's session."""

    user = await get_user(session, telegram_user_id)
    if user is None:
        return None
    return ProfileSettings(
        language_level=user.language_level,
        answer_length=user.answer_length,
        response_mode=user.response_mode,
        interface_language=getattr(user, "interface_language", None) or "ru",
    )


async def save_language_level(
    session: AsyncSession,
    telegram_user_id: int,
    preference: UpdateLanguageLevel,
) -> UpdateLanguageLevel | None:
    """Save the level and reuse its validated DTO; the caller must still commit."""
    found = await update_language_level(session, telegram_user_id, preference.language_level)
    if not found:
        return None
    return preference


async def save_answer_length(
    session: AsyncSession,
    telegram_user_id: int,
    preference: UpdateAnswerLength,
) -> UpdateAnswerLength | None:
    """Save answer length and reuse its validated DTO before caller commit."""
    found = await update_answer_length(session, telegram_user_id, preference.answer_length)
    if not found:
        return None
    return preference


async def save_response_mode(
    session: AsyncSession,
    telegram_user_id: int,
    preference: UpdateResponseMode,
) -> UpdateResponseMode | None:
    if not await update_response_mode(session, telegram_user_id, preference.response_mode):
        return None
    return preference


async def save_interface_language(
    session: AsyncSession,
    telegram_user_id: int,
    preference: UpdateInterfaceLanguage,
) -> UpdateInterfaceLanguage | None:
    if not await update_interface_language(
        session, telegram_user_id, preference.interface_language
    ):
        return None
    return preference


class ChatPreferences:
    """Short transactions shared by onboarding and localized Telegram commands."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self.sessions = sessions

    async def language(self, user_id: int, fallback: str) -> str:
        try:
            async with self.sessions.begin() as session:
                user = await get_user(session, user_id)
                return user.interface_language if user else fallback
        except SQLAlchemyError:
            return fallback

    async def open(
        self, user_id: int, username: str | None, fallback: str,
    ) -> tuple[str, str | None]:
        async with self.sessions.begin() as session:
            user = await upsert_user(session, user_id, username, initial_language=fallback)
            return user.interface_language, user.language_level

    async def choose_language(self, user_id: int, username: str | None, language: str) -> None:
        async with self.sessions.begin() as session:
            user = await upsert_user(session, user_id, username, initial_language=language)
            user.interface_language = language

    async def choose_level(
        self, user_id: int, username: str | None, fallback: str, level: str,
    ) -> str:
        async with self.sessions.begin() as session:
            user = await upsert_user(session, user_id, username, initial_language=fallback)
            user.language_level = level
            return user.interface_language
