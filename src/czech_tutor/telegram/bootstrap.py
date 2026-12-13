import logging
import re

import httpx
from aiogram import Bot, Dispatcher
from aiogram.filters import ExceptionTypeFilter
from aiogram.types import ErrorEvent
from aiogram.types import Message as TelegramMessage
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.config import Settings
from czech_tutor.persistence import voice_jobs as jobs
from czech_tutor.persistence.models import Conversation, Message, VoiceJob
from czech_tutor.persistence.users import get_user
from czech_tutor.telegram.access_handlers import PILOT_REVIEWER_ID, create_access_router
from czech_tutor.telegram.general_feedback import claim_quota_feedback
from czech_tutor.telegram.handlers import create_router
from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.onboarding import telegram_language
from czech_tutor.telegram.pilot_admin_handlers import create_pilot_admin_router
from czech_tutor.telegram.practice_handlers import create_practice_router
from czech_tutor.telegram.privacy import PrivacyGate
from czech_tutor.telegram.recap_offer import send_recap_offer
from czech_tutor.telegram.recovery_handlers import create_recovery_router
from czech_tutor.telegram.reminder_handlers import create_reminder_router
from czech_tutor.telegram.reply_sender import NoticeActions, SpeechActions
from czech_tutor.telegram.request_guard import RequestGuardActions
from czech_tutor.telegram.usage_handlers import create_usage_router
from czech_tutor.telegram.voice_cards import reconcile_voice_card
from czech_tutor.telegram.voice_handlers import VoiceActions
from czech_tutor.tutor.access_service import AccessService
from czech_tutor.tutor.beta_observability import record_incident
from czech_tutor.tutor.context import PracticeContext
from czech_tutor.tutor.delivery_service import confirm_reply_delivery
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.feedback_notice import claim_notice, complete_notice
from czech_tutor.tutor.memory_service import MemoryService
from czech_tutor.tutor.permissions import PermissionRequired, PermissionService
from czech_tutor.tutor.pilot_activity import track_quota_limit, track_reply_delivery
from czech_tutor.tutor.practice_recap import RecapService
from czech_tutor.tutor.profile_service import ChatPreferences
from czech_tutor.tutor.request_guard import acquire_request, release_request
from czech_tutor.tutor.reset_service import reset_conversation_context
from czech_tutor.tutor.schemas import ReplyToSend
from czech_tutor.tutor.speech_service import complete_speech, prepare_speech, release_speech
from czech_tutor.tutor.text_delivery import can_deliver_reply, claim_text_recovery
from czech_tutor.tutor.text_service import process_text_message
from czech_tutor.tutor.usage_policy import UsageLimitError, UsagePolicy
from czech_tutor.tutor.usage_service import UsageGuard
from czech_tutor.tutor.voice_retry import VoiceRetry, retry_choices
from czech_tutor.tutor.voice_schemas import VoiceInput, VoiceReply
from czech_tutor.tutor.voice_service import (
    cancel_unused_voice_reservations,
    cancel_voice_input,
    cleanup_voice_resources,
    confirm_voice_input,
    load_voice_input,
    process_voice_message,
    release_voice_reply,
    request_voice_edit,
    submit_voice_edit,
)

logger = logging.getLogger(__name__)


def _log_storage_error(error: BaseException) -> None:
    cause = error
    visited: set[int] = set()
    invalidated: bool | str = "unknown"
    while id(cause) not in visited:
        visited.add(id(cause))
        if isinstance(cause, DBAPIError):
            invalidated = cause.connection_invalidated
            cause = cause.orig
            break
        nested = cause.__cause__ or cause.__context__
        if nested is None or id(nested) in visited:
            break
        cause = nested
    sqlstate = getattr(cause, "sqlstate", None)
    if not isinstance(sqlstate, str) or re.fullmatch(r"[A-Z0-9]{5}", sqlstate) is None:
        sqlstate = "unknown"
    logger.warning(
        "Pilot storage is unavailable stage=dispatcher error_class=%s cause_class=%s "
        "sqlstate=%s connection_invalidated=%s",
        type(error).__name__, type(cause).__name__, sqlstate, invalidated,
    )


def create_dispatcher(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    bot: Bot | None = None,
) -> Dispatcher:
    usage_guard = UsageGuard(session_factory, UsagePolicy(
        daily_budget_micro=settings.pilot_daily_budget_micro,
        monthly_budget_micro=settings.pilot_monthly_budget_micro,
    ), admin_user_ids=settings.admin_user_ids) if settings.pilot_enabled else None
    usage_kwargs = {'usage_guard': usage_guard} if usage_guard is not None else {}
    access = AccessService(
        session_factory, allowed_user_ids=settings.allowed_user_ids,
        admin_user_ids=settings.admin_user_ids,
    ) if settings.pilot_enabled else None
    permissions = PermissionService(session_factory,
        enforced=settings.privacy_enforcement_enabled)

    async def permitted_access(user_id: int) -> bool:
        return (await access.is_allowed(user_id) if access is not None
                else user_id in settings.allowed_user_ids) and await permissions.allowed(user_id)

    context_kwargs = {"context_memory": True} if settings.memory_enabled else {}
    if settings.memory_enabled and (usage_guard is None or access is None):
        raise ValueError("Conversation memory requires pilot access and budget accounting.")
    memory_service = MemoryService(
        session_factory, client, settings.openai_api_key, usage_guard, permitted_access,
    ) if settings.memory_enabled else None
    recap_service = RecapService(
        session_factory, client, settings.openai_api_key, usage_guard, permitted_access,
    ) if usage_guard is not None and access is not None else None

    async def reset_context(user_id: int, username: str | None, chat_id: int, message_id: int):
        result = await reset_conversation_context(
            session_factory, user_id, username, chat_id, message_id,
            only_existing=permissions.enforced,
        )
        if usage_guard is not None:
            await cancel_unused_voice_reservations(session_factory, user_id, **usage_kwargs)
        return result

    async def reply_to_text(
        telegram_user_id: int,
        username: str | None,
        telegram_chat_id: int,
        telegram_message_id: int,
        text: str,
        *,
        practice_context: PracticeContext | None = None,
    ) -> ReplyToSend | None:
        await permissions.require(telegram_user_id)
        return await process_text_message(
            session_factory=session_factory,
            client=client,
            api_key=settings.openai_api_key,
            telegram_user_id=telegram_user_id,
            username=username,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
            text=text,
            **usage_kwargs,
            **context_kwargs,
            **({"practice_context": practice_context} if practice_context is not None else {}),
        )

    async def recap_allowed(user_id: int) -> bool:
        return await permitted_access(user_id)

    async def may_deliver(user_id: int, reply_id: int) -> bool:
        return await recap_allowed(user_id) and await can_deliver_reply(
            session_factory, user_id, reply_id,
        )

    async def confirm_reply_sent(
        reply_id: int,
        telegram_chat_id: int,
        telegram_message_id: int,
    ) -> None:
        await confirm_reply_delivery(
            session_factory=session_factory,
            reply_id=reply_id,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
        )
        await track_reply_delivery(session_factory, reply_id)
        if usage_guard is not None:
            async with session_factory.begin() as session:
                owner = (await session.execute(select(Conversation.telegram_user_id)
                    .join(Message, Message.conversation_id == Conversation.id)
                    .where(Message.id == reply_id, Message.role == 'assistant'))).scalar_one()
            await usage_guard.delivered(owner)
        await send_recap_offer(
            session_factory, bot, telegram_chat_id, reply_id, is_allowed=recap_allowed,
            mini_app_url=settings.mini_app_url,
        )

    async def list_retries(user_id: int, **filters):
        await permissions.require(user_id, voice=True)
        return await retry_choices(session_factory, user_id, **filters)

    async def process_voice(
        telegram_user_id: int,
        username: str | None,
        telegram_chat_id: int,
        telegram_message_id: int,
        telegram_file_id: str,
        audio_bytes: bytes,
        *,
        duration_seconds: int | None = None,
        retry_of: VoiceRetry | None = None,
    ) -> VoiceInput | None:
        await permissions.require(telegram_user_id, voice=True)
        return await process_voice_message(
            session_factory=session_factory,
            client=client,
            soniox_api_key=settings.soniox_api_key or "",
            telegram_user_id=telegram_user_id,
            username=username,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
            telegram_file_id=telegram_file_id,
            audio_bytes=audio_bytes,
            defer_cleanup=True,
            **({"retry_of": retry_of} if retry_of else {}),
            **({'duration_seconds': duration_seconds, **usage_kwargs} if usage_guard else {}),
        )

    async def cleanup_voice(user_id: int) -> None:
        await cleanup_voice_resources(
            session_factory, client, settings.soniox_api_key or "", user_id, **usage_kwargs,
        )

    async def advance_voice(user_id: int, state: VoiceInput) -> VoiceReply | None:
        await permissions.require(user_id, voice=True)
        return await confirm_voice_input(
            session_factory,
            client,
            settings.openai_api_key,
            user_id,
            state.job_id,
            state.revision,
            automatic=True,
            **usage_kwargs,
            **context_kwargs,
        )

    async def remember_card(
        user_id: int, job_id: int, message_id: int, token: str | None = None
    ) -> bool:
        try:
            async with session_factory.begin() as session:
                return await jobs.remember_voice_card(
                    session, user_id, job_id, message_id, token=token
                )
        except SQLAlchemyError:
            raise StorageError("Failed to record voice card.") from None

    async def claim_card(
        user_id: int, job_id: int, expected: int | None, allow_recovery: bool = False
    ) -> str | None:
        try:
            async with session_factory.begin() as session:
                return await jobs.claim_voice_card(
                    session, user_id, job_id, expected, allow_recovery=allow_recovery
                )
        except SQLAlchemyError:
            raise StorageError("Failed to reserve voice card.") from None

    async def release_card(user_id: int, job_id: int, token: str) -> bool:
        try:
            async with session_factory.begin() as session:
                return await jobs.release_voice_card(session, user_id, job_id, token)
        except SQLAlchemyError:
            raise StorageError("Failed to release voice card.") from None

    async def reconcile_card(bot, user_id: int, job_id: int) -> bool:
        return await reconcile_voice_card(
            bot, session_factory, user_id, job_id, settings.mini_app_url
        )

    async def obsolete_cards(user_id: int) -> list[int]:
        async with session_factory.begin() as session:
            result = await session.execute(
                select(VoiceJob.card_message_id)
                .where(
                    VoiceJob.telegram_user_id == user_id,
                    VoiceJob.status.in_(("confirmed", "cancelled", "failed")),
                    VoiceJob.card_message_id.is_not(None),
                )
                .order_by(VoiceJob.id.desc())
                .limit(5)
            )
            return list(result.scalars())

    async def load_language(user_id: int) -> str:
        try:
            async with session_factory.begin() as session:
                learner = await get_user(session, user_id)
                return learner.interface_language if learner is not None else 'ru'
        except SQLAlchemyError:
            return "ru"

    async def prepare_notice(user_id: int, reply_id: int) -> bool:
        return await claim_notice(session_factory, user_id, reply_id)

    async def finish_notice(user_id: int, reply_id: int, message_id: int) -> None:
        await complete_notice(session_factory, user_id, reply_id, message_id)

    async def confirm_voice(
        telegram_user_id: int,
        job_id: int,
        revision: int,
        recover: bool,
    ) -> VoiceReply | None:
        await permissions.require(telegram_user_id, voice=True)
        return await confirm_voice_input(
            session_factory=session_factory,
            client=client,
            openai_api_key=settings.openai_api_key,
            telegram_user_id=telegram_user_id,
            job_id=job_id,
            revision=revision,
            recover=recover,
            **usage_kwargs,
            **context_kwargs,
        )

    async def confirm_with_cleanup(user_id, job_id, revision, recover, on_accepted):
        await permissions.require(user_id, voice=True)
        return await confirm_voice_input(
            session_factory,
            client,
            settings.openai_api_key,
            user_id,
            job_id,
            revision,
            recover,
            on_accepted=on_accepted,
            **usage_kwargs,
            **context_kwargs,
        )

    async def cancel_voice(
        telegram_user_id: int,
        job_id: int,
        revision: int,
    ) -> bool:
        return await cancel_voice_input(
            session_factory=session_factory,
            client=client,
            soniox_api_key=settings.soniox_api_key or "",
            telegram_user_id=telegram_user_id,
            job_id=job_id,
            revision=revision,
            **usage_kwargs,
        )

    async def load_voice(telegram_user_id: int, job_id: int | None) -> VoiceInput | None:
        await permissions.require(telegram_user_id, voice=True)
        return await load_voice_input(
            session_factory=session_factory,
            client=client,
            soniox_api_key=settings.soniox_api_key or "",
            telegram_user_id=telegram_user_id,
            job_id=job_id,
            **usage_kwargs,
        )

    async def edit_voice(telegram_user_id: int, job_id: int, revision: int) -> VoiceInput | None:
        return await request_voice_edit(
            session_factory=session_factory,
            telegram_user_id=telegram_user_id,
            job_id=job_id,
            revision=revision,
        )

    async def submit_edit(
        telegram_user_id: int, telegram_chat_id: int, telegram_message_id: int, text: str
    ) -> VoiceInput | None:
        return await submit_voice_edit(
            session_factory=session_factory,
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
            text=text,
        )

    async def release_reply(telegram_user_id: int, job_id: int, delivery_token: str) -> None:
        await release_voice_reply(
            session_factory=session_factory,
            telegram_user_id=telegram_user_id,
            job_id=job_id,
            delivery_token=delivery_token,
        )

    voice_actions = None
    if settings.soniox_api_key:
        voice_actions = VoiceActions(
            process=process_voice,
            retries=list_retries,
            before_download=lambda user_id: permissions.require(user_id, voice=True),
            load=load_voice,
            request_edit=edit_voice,
            submit_edit=submit_edit,
            confirm=confirm_voice,
            cancel=cancel_voice,
            release_reply=release_reply,
            advance=advance_voice,
            cleanup=cleanup_voice,
            claim_card=claim_card,
            release_card=release_card,
            reconcile_card=reconcile_card,
            remember_card=remember_card,
            obsolete_cards=obsolete_cards,
            confirm_with_cleanup=confirm_with_cleanup,
            process_with_duration=process_voice if usage_guard else None,
        )

    async def prepare_audio(user_id: int, reply_id: int):
        await permissions.require(user_id)
        return await prepare_speech(
            session_factory,
            client,
            settings.open_router_api_key,
            user_id,
            reply_id,
            settings.tts_voice,
            **usage_kwargs,
        )

    async def prepare_audio_with_notice(user_id: int, reply_id: int, on_reserved):
        await permissions.require(user_id)
        return await prepare_speech(
            session_factory,
            client,
            settings.open_router_api_key,
            user_id,
            reply_id,
            settings.tts_voice,
            on_reserved=on_reserved,
            **usage_kwargs,
        )

    async def complete_audio(
        user_id: int,
        reply_id: int,
        token: str,
        file_id: str,
        chat_id: int,
        message_id: int,
    ) -> None:
        await complete_speech(
            session_factory,
            user_id,
            reply_id,
            token,
            file_id,
            chat_id,
            message_id,
        )

    async def release_audio(user_id: int, reply_id: int, token: str) -> None:
        await release_speech(session_factory, user_id, reply_id, token)

    speech_actions = (
        SpeechActions(
            prepare_audio, complete_audio, release_audio, prepare_audio_with_notice,
            claim_feedback=lambda user_id, reason: claim_quota_feedback(
                session_factory, user_id, reason,
            ),
        )
        if settings.tts_enabled
        else None
    )
    preferences = ChatPreferences(session_factory)
    dispatcher = Dispatcher()
    dispatcher['permission_service'] = permissions
    async def voice_access(user_id: int) -> bool:
        return bool(voice_actions) and (
            await access.is_allowed(user_id) if access else user_id in settings.allowed_user_ids
        )

    privacy_gate = PrivacyGate(
        permissions, settings.mini_app_url, read_language=preferences.language,
        voice_access=voice_access, allowed_ids=None if access else settings.allowed_user_ids,
    )
    dispatcher.update.outer_middleware(privacy_gate)

    @dispatcher.errors(ExceptionTypeFilter(PermissionRequired))
    async def permission_changed(event: ErrorEvent) -> bool:
        message = event.update.message
        actor = message.from_user if message else None
        if event.update.callback_query:
            actor = event.update.callback_query.from_user
            message = event.update.callback_query.message
        if actor and message and message.chat.type == 'private' and message.chat.id == actor.id:
            language = await preferences.language(actor.id, telegram_language(actor.language_code))
            await privacy_gate.prompt(bot or message.bot, actor.id, language,
                                      voice=bool(getattr(message, "voice", None)))
        return True

    dispatcher['recap_service'] = recap_service
    dispatcher.include_router(create_pilot_admin_router(
        session_factory, admin_user_ids=settings.admin_user_ids,
        mini_app_url=settings.mini_app_url,
    ))
    dispatcher.include_router(create_practice_router(
        session_factory, settings.allowed_user_ids,
        is_allowed=access.is_allowed if access is not None else None,
        load_language=load_language,
        recap_service=recap_service,
        mini_app_url=settings.mini_app_url,
    ))
    dispatcher.include_router(create_reminder_router(
        session_factory, settings.allowed_user_ids,
        access_service=access, usage_guard=usage_guard,
    ))
    if usage_guard is not None and access is not None:
        dispatcher['usage_guard'] = usage_guard
        dispatcher['access_service'] = access
        dispatcher.include_router(create_access_router(
            access, preferences.language, settings.mini_app_url,
        ))
        dispatcher.include_router(create_usage_router(
            usage_guard, access.is_allowed, load_language, settings.admin_user_ids,
            legacy_admin_commands=not bool(settings.mini_app_url),
        ))

        @dispatcher.errors(ExceptionTypeFilter(SQLAlchemyError, StorageError))
        async def pilot_storage_error(event: ErrorEvent) -> bool:
            _log_storage_error(event.exception)
            message = event.update.message
            if message is None and event.update.callback_query is not None:
                message = event.update.callback_query.message
            if isinstance(message, TelegramMessage) and message.chat.type == 'private':
                try:
                    actor = (event.update.callback_query.from_user if event.update.callback_query
                             else message.from_user)
                    language = telegram_language(actor.language_code if actor else None)
                    if actor is not None:
                        language = await preferences.language(actor.id, language)
                    await message.answer(ui('request_unavailable',language),parse_mode=None)
                except Exception:
                    logger.warning('Failed to send storage availability notice')
            return True

    slots: dict[str, str] = {}

    async def acquire_processing(user_id: int, username: str | None, request_key: str):
        claim = await acquire_request(session_factory, user_id, username, request_key)
        if usage_guard is not None and claim.status == 'acquired':
            try:
                slot = await usage_guard.acquire_slot(user_id, request_key)
                if slot is None:
                    raise UsageLimitError('concurrency')
                slots[claim.token] = slot
            except BaseException:
                await release_request(session_factory, user_id, claim.token)
                raise
        return claim

    async def release_processing(user_id: int, token: str) -> None:
        try:
            if usage_guard is not None and token in slots:
                await usage_guard.release_slot(slots.pop(token))
        finally:
            await release_request(session_factory, user_id, token)

    async def track_request_incident(
        user_id: int, code: str, message_id: int | None, event_key: str,
    ) -> bool:
        return await record_incident(
            session_factory, user_id, "request", code,
            severity="error" if code == "storage_failed" else "warning",
            outcome={"busy": "rejected", "storage_failed": "failed"}.get(code, "unknown"),
            telegram_message_id=message_id, event_key=f"request:{event_key}:{code}",
        )

    dispatcher.include_router(create_recovery_router(
        settings.allowed_user_ids,
        lambda user_id, username, chat_id, message_id: claim_text_recovery(
            session_factory, user_id, username, chat_id, message_id,
        ),
        confirm_reply_sent, may_deliver,
        request_guard=RequestGuardActions(
            lambda user_id, username, key: acquire_request(session_factory, user_id, username, key),
            lambda user_id, token: release_request(session_factory, user_id, token),
            read_language=preferences.language,
            on_incident=track_request_incident if settings.pilot_enabled else None,
        ),
        is_allowed=recap_allowed, load_language=load_language, mini_app_url=settings.mini_app_url,
    ))
    dispatcher.include_router(
        create_router(
            settings.allowed_user_ids,
            reply_to_text,
            confirm_reply_sent,
            settings.mini_app_url,
            **({"observability_factory": session_factory} if settings.pilot_enabled else {}),
            admin_user_ids=settings.admin_user_ids,
            voice_actions=voice_actions,
            speech_actions=speech_actions,
            notice_actions=NoticeActions(prepare_notice, finish_notice, may_deliver),
            load_language=load_language,
            preferences=preferences,
            **({"voice_allowed": lambda user_id: permissions.allowed(user_id, voice=True)}
               if voice_actions and permissions.enforced else {}),
            load_usage=usage_guard.snapshot if usage_guard is not None else None,
            reset_context=reset_context,
            request_guard=RequestGuardActions(
                acquire_processing, release_processing,
                on_incident=track_request_incident if settings.pilot_enabled else None,
                on_limit=lambda user_id, reason: track_quota_limit(
                    session_factory, user_id, reason,
                ),
                mini_app_url=settings.mini_app_url,
                claim_feedback=lambda user_id, reason: claim_quota_feedback(
                    session_factory, user_id, reason,
                ),
                read_language=preferences.language,
                after_release=memory_service.compact if memory_service is not None else None,
                **({'budget_warnings': usage_guard.take_budget_warnings,
                    'admin_user_ids': (frozenset({PILOT_REVIEWER_ID}) if settings.mini_app_url
                                       else settings.admin_user_ids)} if usage_guard else {}),
            ),
            **({'has_access': access.is_allowed, 'pilot_enabled': True} if access else {}),
        )
    )
    return dispatcher
