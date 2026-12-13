import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path as FilePath
from typing import Annotated

import httpx
from aiogram import Bot
from aiogram.types import Update
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.beta_routes import router as beta_router
from czech_tutor.api.dependencies import get_current_user_id, verify_telegram_webhook
from czech_tutor.api.engagement_routes import router as engagement_router
from czech_tutor.api.practice_routes import router as practice_router
from czech_tutor.api.privacy_routes import router as privacy_router
from czech_tutor.api.progress_routes import router as progress_router
from czech_tutor.api.reminder_routes import router as reminder_router
from czech_tutor.api.translation_routes import router as translation_router
from czech_tutor.api.voice_routes import router as voice_router
from czech_tutor.config import Settings
from czech_tutor.persistence.connection import (
    create_database_engine,
    create_session_factory,
)
from czech_tutor.persistence.users import get_user
from czech_tutor.telegram.access_handlers import send_approval_notice
from czech_tutor.telegram.bootstrap import create_dispatcher
from czech_tutor.telegram.menu import set_command_menu
from czech_tutor.tutor.beta_admin import OWNER_ID
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.feedback_service import load_reply_feedback, translation_texts
from czech_tutor.tutor.permissions import PermissionService
from czech_tutor.tutor.profile_service import (
    load_profile,
    load_profile_usage,
    save_answer_length,
    save_interface_language,
    save_language_level,
    save_response_mode,
)
from czech_tutor.tutor.schemas import (
    ProfileSettings,
    ReplyFeedback,
    UpdateAnswerLength,
    UpdateInterfaceLanguage,
    UpdateLanguageLevel,
    UpdateResponseMode,
)
from czech_tutor.tutor.translation import sentence_ranges

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.WARNING)
    load_dotenv()
    settings = Settings.from_env()
    engine = create_database_engine(settings.database_url)
    bot = Bot(settings.bot_token)
    app.state.bot = bot
    try:
        app.state.settings = settings
        app.state.session_factory = create_session_factory(engine)
        async with httpx.AsyncClient() as client:
            app.state.translation_client = client
            if getattr(app.state, "hosted_learning", False):
                from czech_tutor.learning.pg_storage import PostgresStore

                app.state.learning_store = PostgresStore(settings.database_url)
                app.state.learning_available = True
            dispatcher = create_dispatcher(settings, app.state.session_factory, client, bot=bot)
            app.state.dispatcher = dispatcher
            app.state.permission_service = PermissionService(
                app.state.session_factory,
                enforced=getattr(settings, 'privacy_enforcement_enabled', False),
            )
            app.state.access_service = (
                dispatcher['access_service'] if settings.pilot_enabled else None
            )
            app.state.usage_guard = dispatcher['usage_guard'] if settings.pilot_enabled else None
            app.state.recap_service = (
                dispatcher['recap_service'] if settings.pilot_enabled else None
            )
            async def beta_notify_admitted(user_id: int) -> None:
                async with app.state.session_factory() as session:
                    profile = await get_user(session, user_id)
                    language = profile.interface_language if profile is not None else "ru"
                await send_approval_notice(bot, user_id, language)

            app.state.beta_notify_admitted = beta_notify_admitted
            yield
    finally:
        try:
            await engine.dispose()
        finally:
            await bot.session.close()


class MiniAppFiles(StaticFiles):
    """Keep local legal previews out of the ordinary application."""

    def lookup_path(self, path: str):
        filename, stat = super().lookup_path(path)
        if "public-docs" in FilePath(filename.casefold()).parts:
            return "", None
        return filename, stat


def create_app(*, hosted_learning: bool = False) -> FastAPI:
    app = FastAPI(lifespan=lifespan)
    if hosted_learning:
        from czech_tutor.learning.production import install

        install(app)
        app.state.hosted_learning = True

    @app.middleware("http")
    async def private_beta_responses(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/api/admin/beta/", "/api/privacy/", "/api/profile")):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    app.include_router(privacy_router)
    app.include_router(beta_router)
    app.include_router(voice_router)
    app.include_router(practice_router)
    app.include_router(translation_router)
    app.include_router(engagement_router)
    app.include_router(progress_router)
    app.include_router(reminder_router)
    app.mount(
        "/mini-app",
        MiniAppFiles(directory=FilePath(__file__).resolve().parent / "static", html=True),
        name="mini-app",
    )

    @app.get("/", include_in_schema=False)
    async def public_home() -> FileResponse:
        return FileResponse(
            FilePath(__file__).resolve().parent / "static" / "landing.html",
            media_type="text/html",
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/replies/{reply_id}/feedback")
    async def get_reply_feedback(
        request: Request,
        reply_id: Annotated[int, Path(gt=0)],
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> ReplyFeedback:
        session_factory = request.app.state.session_factory
        try:
            async with session_factory() as session:
                feedback = await load_reply_feedback(session, reply_id, telegram_user_id)
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to load reply feedback: reply_id=%s", reply_id)
            raise HTTPException(
                status_code=503,
                detail="Feedback is temporarily unavailable.",
            )
        if feedback is None:
            raise HTTPException(404, detail="Reply not found.")
        settings = getattr(request.app.state, "settings", None)
        cards = bool(getattr(request.app.state, "learning_available", False))
        translator = bool(getattr(settings, "deepl_api_key", None)) or callable(
            getattr(request.app.state, "reply_translator", None)
        )
        translator = translator or (cards and bool(getattr(settings, "openai_api_key", None)))
        if translator or cards:
            return feedback.model_copy(update={
                "learning_available": cards,
                "translation_available": translator,
                "translation_sentences": sentence_ranges(feedback.reply_cs),
                "translation_sources": {key: sentence_ranges(text)
                                        for key, text in translation_texts(feedback).items()
                                        if text.strip() and (translator or key == "reply"
                                            or key.endswith((".original", ".corrected")))},
            })
        return feedback

    @app.post(
        "/telegram/webhook",
        dependencies=[Depends(verify_telegram_webhook)],
    )
    async def telegram_webhook(
        update: Update,
        request: Request,
    ) -> dict[str, bool]:
        bot = request.app.state.bot
        dispatcher = request.app.state.dispatcher
        await dispatcher.feed_update(bot, update)
        return {"ok": True}

    @app.get("/api/profile", response_model_exclude_unset=True)
    async def get_profile(
        request: Request,
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> ProfileSettings:
        """Read saved preferences for the authenticated Mini App user."""
        session_factory = request.app.state.session_factory
        try:
            async with session_factory() as session:
                profile = await load_profile(session, telegram_user_id)
            if profile is not None and (guard := getattr(request.app.state, "usage_guard", None)):
                usage = await load_profile_usage(guard, telegram_user_id)
                profile = profile.model_copy(update={"usage": usage})
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to load profile.")
            raise HTTPException(
                status_code=503,
                detail="Profile is temporarily unavailable.",
            )
        if profile is None:
            raise HTTPException(404, detail="Profile not found.")
        if telegram_user_id == OWNER_ID and getattr(
            request.app.state.settings, "pilot_enabled", False
        ):
            profile = profile.model_copy(update={"can_open_crm": True})
        return profile

    @app.patch("/api/profile/language-level")
    async def patch_language_level(
        preference: UpdateLanguageLevel,
        request: Request,
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> UpdateLanguageLevel:
        """Change only the authenticated learner's level and confirm after commit."""
        session_factory = request.app.state.session_factory
        try:
            async with session_factory.begin() as session:
                saved = await save_language_level(session, telegram_user_id, preference)
        except SQLAlchemyError:
            logger.warning("Failed to save profile preference: language_level")
            raise HTTPException(
                status_code=503,
                detail="Profile is temporarily unavailable.",
            )
        if saved is None:
            raise HTTPException(404, detail="Profile not found.")
        return saved

    @app.patch("/api/profile/answer-length")
    async def patch_answer_length(
        preference: UpdateAnswerLength,
        request: Request,
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> UpdateAnswerLength:
        """Change only answer length and return its value after successful commit."""
        session_factory = request.app.state.session_factory
        try:
            async with session_factory.begin() as session:
                saved = await save_answer_length(session, telegram_user_id, preference)
        except SQLAlchemyError:
            logger.warning("Failed to save profile preference: answer_length")
            raise HTTPException(
                status_code=503,
                detail="Profile is temporarily unavailable.",
            )
        if saved is None:
            raise HTTPException(404, detail="Profile not found.")
        return saved

    @app.patch("/api/profile/response-mode")
    async def patch_response_mode(
        preference: UpdateResponseMode,
        request: Request,
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> UpdateResponseMode:
        try:
            async with request.app.state.session_factory.begin() as session:
                saved = await save_response_mode(session, telegram_user_id, preference)
        except SQLAlchemyError:
            logger.warning("Failed to save profile preference: response_mode")
            raise HTTPException(503, detail="Profile is temporarily unavailable.") from None
        if saved is None:
            raise HTTPException(404, detail="Profile not found.")
        return saved

    @app.patch("/api/profile/interface-language")
    async def patch_interface_language(
        preference: UpdateInterfaceLanguage,
        request: Request,
        telegram_user_id: Annotated[int, Depends(get_current_user_id)],
    ) -> UpdateInterfaceLanguage:
        try:
            async with request.app.state.session_factory.begin() as session:
                saved = await save_interface_language(session, telegram_user_id, preference)
        except SQLAlchemyError:
            logger.warning("Failed to save profile preference: interface_language")
            raise HTTPException(503, detail="Profile is temporarily unavailable.") from None
        if saved is None:
            raise HTTPException(404, detail="Profile not found.")
        settings = request.app.state.settings
        await set_command_menu(
            getattr(request.app.state, "bot", None), telegram_user_id,
            getattr(settings, "mini_app_url", None), saved.interface_language,
            is_admin=telegram_user_id in getattr(settings, "admin_user_ids", frozenset()),
            pilot_enabled=getattr(settings, "pilot_enabled", False),
            voice_enabled=bool(getattr(settings, "soniox_api_key", None)),
        )
        return saved

    return app
