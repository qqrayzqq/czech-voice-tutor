"""Identity-only, content-free privacy controls; never grants pilot admission."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.telegram.mini_app_auth import validate_mini_app_identity
from czech_tutor.tutor.errors import MiniAppAuthError
from czech_tutor.tutor.permissions import PermissionService, StalePermission

router = APIRouter()


async def privacy_identity(
    request: Request,
    init_data: Annotated[str | None, Header(alias="X-Telegram-Init-Data")] = None,
) -> int:
    try:
        return validate_mini_app_identity(init_data or "", request.app.state.settings.bot_token)
    except MiniAppAuthError:
        raise HTTPException(
            401, "Invalid Mini App authentication.", headers={"Cache-Control": "no-store"}
        ) from None


def service(request):
    existing = getattr(request.app.state, "permission_service", None)
    return existing or PermissionService(
        request.app.state.session_factory,
        enforced=getattr(request.app.state.settings, "privacy_enforcement_enabled", False),
    )


class PermissionChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["text_practice", "voice_processing", "practice"]
    action: Literal["grant", "withdraw", "refuse"]
    version: str = Field(max_length=80)
    revision: int = Field(ge=0, strict=True)
    language: Literal["ru", "uk", "en"]
    voice_revision: int | None = Field(default=None, ge=0, strict=True)
    allow_voice: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def format_choice(self):
        if self.purpose == "practice":
            if self.action != "grant" or self.voice_revision is None or self.allow_voice is None:
                raise ValueError("An explicit practice format and both revisions are required")
        elif self.voice_revision is not None or self.allow_voice is not None:
            raise ValueError("Format choice fields require practice purpose")
        return self


@router.get("/api/privacy/permissions")
async def permissions(
    request: Request,
    user_id: Annotated[int, Depends(privacy_identity)],
    language: Literal["ru", "uk", "en"] = "ru",
):
    try:
        return await service(request).status(user_id, language)
    except SQLAlchemyError:
        raise HTTPException(503, "Privacy controls are temporarily unavailable.") from None


@router.post("/api/privacy/permissions")
async def change_permission(
    patch: PermissionChange, request: Request, user_id: Annotated[int, Depends(privacy_identity)]
):
    permissions = service(request)
    if not permissions.enforced:
        raise HTTPException(503, {"code": "privacy_controls_inactive"})
    try:
        if patch.purpose == "practice":
            await permissions.begin_practice(
                user_id,
                patch.allow_voice,
                patch.version,
                patch.revision,
                patch.voice_revision,
                patch.language,
                "api",
            )
        else:
            await permissions.change(
                user_id,
                patch.purpose,
                patch.action,
                patch.version,
                patch.revision,
                patch.language,
                "api",
            )
        return await permissions.status(user_id, patch.language)
    except StalePermission:
        raise HTTPException(409, {"code": "stale_privacy_permission"}) from None
    except SQLAlchemyError:
        raise HTTPException(503, "Privacy controls are temporarily unavailable.") from None
