"""Exact-owner beta administration. Every response is private and non-cacheable."""

import logging
from enum import IntEnum
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.persistence.beta import TrackingUnavailable
from czech_tutor.telegram.mini_app_auth import validate_mini_app_identity
from czech_tutor.tutor.beta_admin import (
    OWNER_ID,
    BetaConflict,
    BetaNotFound,
    change_access,
    load_dashboard,
    load_participant,
    save_note,
    save_review,
)
from czech_tutor.tutor.beta_report_context import load_report_context
from czech_tutor.tutor.errors import MiniAppAuthError, StorageError

logger = logging.getLogger(__name__)
CACHE_HEADERS = {"Cache-Control": "private, no-store"}


def require_owner(request: Request) -> None:
    init_data = request.headers.get("X-Telegram-Init-Data")
    if not init_data:
        raise HTTPException(401, "Invalid Mini App authentication.")
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(503, "Beta administration is temporarily unavailable.")
    try:
        user_id = validate_mini_app_identity(init_data, settings.bot_token)
    except MiniAppAuthError:
        raise HTTPException(401, "Invalid Mini App authentication.") from None
    if user_id != OWNER_ID:
        raise HTTPException(403, "Beta administration is available only to its owner.")


class BetaRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private_handler(request):
            try:
                # Validate signature and exact ownership before parsing mutation bodies or IDs.
                require_owner(request)
                response = await handler(request)
            except HTTPException as error:
                response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
            except RequestValidationError:
                response = JSONResponse(
                    {"detail": "Invalid beta administration request."}, status_code=422
                )
            except BetaConflict:
                response = JSONResponse(
                    {"detail": "The version or request identity has changed."}, status_code=409
                )
            except BetaNotFound:
                response = JSONResponse(
                    {"detail": "The selected beta record was not found."}, status_code=404
                )
            except (SQLAlchemyError, StorageError, TrackingUnavailable):
                logger.warning("Beta administration storage unavailable")
                response = JSONResponse(
                    {"detail": "Beta administration is temporarily unavailable."}, status_code=503
                )
            except Exception as error:
                logger.error("Beta administration failed class=%s", type(error).__name__)
                response = JSONResponse({"detail": "Beta administration failed."}, status_code=500)
            response.headers.update(CACHE_HEADERS)
            return response

        return private_handler


router = APIRouter(prefix="/api/admin/beta", route_class=BetaRoute)


class PeriodDays(IntEnum):
    day = 1
    week = 7
    month = 30


Days = Annotated[PeriodDays, Query()]
UserId = Annotated[int, Path(gt=0)]


class NoteEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=2000, strict=True)
    version: int = Field(ge=0, strict=True)


class ReportEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["new", "work", "check", "done"]
    note: str = Field(max_length=2000, strict=True)
    version: int = Field(ge=0, strict=True)


class AccessEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["admit", "revoke"]
    request_id: UUID


def components(request):
    state = request.app.state
    sessions = getattr(state, "session_factory", None)
    access = getattr(state, "access_service", None)
    guard = getattr(state, "usage_guard", None)
    if sessions is None or access is None or guard is None:
        raise HTTPException(503, "Beta administration is temporarily unavailable.")
    return sessions, access, guard


@router.get("/dashboard")
async def dashboard(
    request: Request, days: Days = PeriodDays.week,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647, multiple_of=200)] = 0,
):
    sessions, access, guard = components(request)
    return await load_dashboard(sessions, access, guard, days=days, offset=offset)


@router.get("/participants/{user_id}")
async def participant(request: Request, user_id: UserId, days: Days = PeriodDays.week):
    sessions, access, guard = components(request)
    return await load_participant(sessions, access, guard, user_id, days=days)


@router.patch("/participants/{user_id}/note")
async def participant_note(request: Request, user_id: UserId, body: NoteEdit):
    sessions, _, _ = components(request)
    return await save_note(sessions, user_id, body.text, body.version)


@router.patch("/reports/{report_id}")
async def report_review(request: Request, report_id: Annotated[int, Path(gt=0)], body: ReportEdit):
    sessions, _, _ = components(request)
    return await save_review(sessions, report_id, body.status, body.note, body.version)


@router.post("/participants/{user_id}/access")
async def participant_access(request: Request, user_id: UserId, body: AccessEdit):
    sessions, access, _ = components(request)
    notify = getattr(request.app.state, "beta_notify_admitted", None)
    return await change_access(sessions, access, user_id, body.action, str(body.request_id), notify)


@router.get("/reports/{report_id}/context")
async def report_context(request: Request, report_id: Annotated[int, Path(gt=0)]):
    sessions = getattr(request.app.state, "session_factory", None)
    if sessions is None:
        raise HTTPException(503, "Beta administration is temporarily unavailable.")
    return await load_report_context(sessions, report_id)
