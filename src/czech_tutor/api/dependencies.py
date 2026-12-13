from secrets import compare_digest
from typing import Annotated

from fastapi import Header, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.config import Settings
from czech_tutor.telegram.mini_app_auth import get_mini_app_user_id, validate_mini_app_identity
from czech_tutor.tutor.errors import MiniAppAuthError, StorageError


async def get_current_user_id(
    request: Request,
    init_data: Annotated[
        str | None,
        Header(alias="X-Telegram-Init-Data"),
    ] = None,
) -> int:
    if init_data is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid Mini App authentication.",
        )
    settings: Settings = request.app.state.settings
    try:
        access_service = getattr(request.app.state, "access_service", None)
        if access_service is None:
            user_id = get_mini_app_user_id(init_data, settings.bot_token, settings.allowed_user_ids)
            await check_generation_permission(request, user_id)
            return user_id
        user_id = validate_mini_app_identity(init_data, settings.bot_token)
        if not await access_service.is_allowed(user_id):
            raise MiniAppAuthError("Mini App user is not allowed.")
        await check_generation_permission(request, user_id)
        return user_id
    except MiniAppAuthError:
        raise HTTPException(
            status_code=401,
            detail="Invalid Mini App authentication.",
        )
    except (SQLAlchemyError, StorageError):
        raise HTTPException(503, detail='Access verification is temporarily unavailable.') from None


async def verify_telegram_webhook(
    request: Request,
    secret_token: Annotated[
        str | None,
        Header(alias="X-Telegram-Bot-Api-Secret-Token"),
    ] = None,
) -> None:
    settings: Settings = request.app.state.settings
    if settings.webhook_secret is None:
        raise HTTPException(
            status_code=503,
            detail="Webhook is not configured.",
        )
    if secret_token is None:
        raise HTTPException(
            status_code=403,
            detail="Invalid Webhook authentication.",
        )
    if not compare_digest(
        secret_token.encode("utf-8"),
        settings.webhook_secret.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=403,
            detail="Invalid Webhook authentication.",
        )


async def check_generation_permission(request: Request, user_id: int) -> None:
    """Server-side gate on generation/edit paths, leaving rights and reads accessible."""
    path = request.url.path
    generation = (
        path in {'/api/practice/start', '/api/practice/finish'}
        or (path.startswith('/api/feedback/') and path.endswith('/translation'))
        or path.startswith('/api/voice-jobs/')
    )
    if not generation:
        return
    permissions = getattr(request.app.state, 'permission_service', None)
    if permissions is None:
        from czech_tutor.tutor.permissions import PermissionService
        settings = getattr(request.app.state, 'settings', None)
        permissions = PermissionService(getattr(request.app.state, 'session_factory', None),
            enforced=getattr(settings, 'privacy_enforcement_enabled', False))
    if not await permissions.allowed(user_id, voice=path.startswith('/api/voice-jobs/')):
        raise HTTPException(403, detail={'code': 'privacy_permission_required'},
                            headers={'Cache-Control': 'no-store'})
