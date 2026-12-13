"""Authenticated reminder settings and a secret-protected hosted scheduler endpoint."""

import asyncio
import logging
from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.tutor.beta_admin import prune_incidents
from czech_tutor.tutor.permissions import StalePermission
from czech_tutor.tutor.reminder_schemas import (
    ReminderSettings,
    SnoozeReminders,
    UpdateReminders,
)
from czech_tutor.tutor.reminders import (
    load_reminders,
    run_reminders,
    save_reminders,
    snooze_reminders,
)
from czech_tutor.tutor.voice_cleanup import run_voice_cleanup

logger = logging.getLogger(__name__)
router = APIRouter()


def _available(request: Request) -> bool:
    return bool(
        getattr(request.app.state.settings, "reminder_cron_secret", None)
        or getattr(request.app.state, "local_reminder_scheduler", False)
    )


def _result(value: ReminderSettings | None, request: Request) -> ReminderSettings:
    if value is None:
        raise HTTPException(404, "Profile not found.", headers={"Cache-Control": "no-store"})
    return value.model_copy(update={"available": _available(request)})


def _unavailable() -> HTTPException:
    return HTTPException(
        503, "Reminders are temporarily unavailable.", headers={"Cache-Control": "no-store"}
    )


@router.get("/api/practice/reminders")
async def get_reminders(
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> ReminderSettings:
    response.headers["Cache-Control"] = "no-store"
    try:
        value = await load_reminders(request.app.state.session_factory, user_id)
    except SQLAlchemyError:
        logger.warning("Failed to load reminder settings")
        raise _unavailable() from None
    return _result(value, request)


@router.patch("/api/practice/reminders")
async def patch_reminders(
    patch: UpdateReminders,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> ReminderSettings:
    response.headers["Cache-Control"] = "no-store"
    try:
        value = await save_reminders(
            request.app.state.session_factory,
            user_id,
            patch,
            require_permission=getattr(
                request.app.state.settings, "privacy_enforcement_enabled", False
            ),
        )
    except StalePermission:
        raise HTTPException(
            409, {"code": "stale_reminder_permission"}, headers={"Cache-Control": "no-store"}
        ) from None
    except (ValidationError, ValueError):
        raise HTTPException(
            422, "Invalid reminder settings.", headers={"Cache-Control": "no-store"}
        ) from None
    except SQLAlchemyError:
        logger.warning("Failed to save reminder settings")
        raise _unavailable() from None
    return _result(value, request)


@router.post("/api/practice/reminders/snooze")
async def snooze(
    command: SnoozeReminders,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> ReminderSettings:
    response.headers["Cache-Control"] = "no-store"
    try:
        value = await snooze_reminders(request.app.state.session_factory, user_id, command.days)
    except SQLAlchemyError:
        logger.warning("Failed to snooze reminders")
        raise _unavailable() from None
    return _result(value, request)


async def verify_scheduler(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    secret = getattr(request.app.state.settings, "reminder_cron_secret", None)
    if not secret:
        raise HTTPException(
            503, "Reminder scheduling is not configured.", headers={"Cache-Control": "no-store"}
        )
    expected = f"Bearer {secret}".encode()
    if authorization is None or not compare_digest(authorization.encode(), expected):
        raise HTTPException(
            403, "Invalid scheduler authentication.", headers={"Cache-Control": "no-store"}
        )


@router.api_route(
    "/api/internal/reminders/run", methods=["GET", "POST"], dependencies=[Depends(verify_scheduler)]
)
async def scheduled_run(request: Request, response: Response) -> dict[str, int]:
    response.headers["Cache-Control"] = "no-store"
    settings = request.app.state.settings
    bot = getattr(request.app.state, "bot", None)
    sessions = getattr(request.app.state, "session_factory", None)
    if bot is None or sessions is None:
        raise _unavailable()
    access = getattr(request.app.state, "access_service", None)
    guard = getattr(request.app.state, "usage_guard", None)
    if getattr(settings, "pilot_enabled", False) and (access is None or guard is None):
        raise _unavailable()

    async def allowed(user_id: int) -> bool:
        if access is not None:
            admitted = await access.is_allowed(user_id)
        else:
            admitted = user_id in (settings.allowed_user_ids | settings.admin_user_ids)
        permissions = getattr(request.app.state, "permission_service", None)
        if admitted and getattr(settings, "privacy_enforcement_enabled", False):
            return bool(permissions and await permissions.allowed(user_id))
        return admitted

    # This maintenance task must not depend on a learner returning or retaining access.
    cleanup_stats = {}
    if getattr(request.app.state, "learning_available", False):
        from czech_tutor.learning.providers import cleanup_asr

        try:
            async with asyncio.timeout(5):
                await cleanup_asr(request.app.state)
        except Exception:
            logger.warning("Learning audio cleanup deferred")
    if getattr(settings, "voice_cleanup_enabled", False):
        client = getattr(request.app.state, "translation_client", None)
        key = getattr(settings, "soniox_api_key", None)
        if client is not None and key:
            stats = await run_voice_cleanup(sessions, client, key, limit=20, timeout_seconds=5)
            cleanup_stats = {f"voice_cleanup_{name}": value for name, value in stats.items()}
        else:
            logger.warning("Independent voice cleanup is enabled but not configured")
            cleanup_stats = {"voice_cleanup_unavailable": 1}

    try:
        permission_options = (
            {"require_permission": True}
            if getattr(settings, "privacy_enforcement_enabled", False)
            else {}
        )
        result = await run_reminders(
            sessions, bot, is_allowed=allowed, usage_guard=guard, **permission_options
        )
    except SQLAlchemyError:
        logger.warning("Failed to start scheduled reminders")
        raise _unavailable() from None

    try:
        async with asyncio.timeout(1):
            await prune_incidents(sessions)
    except Exception:
        # Diagnostics retention must not change reminder delivery outcomes.
        logger.warning("Failed to prune beta incident history")
    return result | cleanup_stats
