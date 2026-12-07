"""Start authenticated practice through the bot's normal guarded message flow."""

import logging
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from aiogram.types import Chat, Message, Update, User
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.persistence.users import get_user
from czech_tutor.tutor.errors import StalePracticeError, StorageError
from czech_tutor.tutor.practice import (
    PracticeTopic,
    build_practice_starter,
    load_practice_context,
)
from czech_tutor.tutor.practice_outcome import (
    PracticeStartOutcome,
    has_delivered_practice_reply,
)

logger = logging.getLogger(__name__)

class PracticeRoute(APIRoute):
    """Keep even authentication and validation responses out of caches."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def no_store(request):
            try:
                result = await handle(request)
            except HTTPException as error:
                error.headers = {**(error.headers or {}), "Cache-Control": "no-store"}
                raise
            except RequestValidationError as error:
                result = await request_validation_exception_handler(request, error)
            result.headers["Cache-Control"] = "no-store"
            return result

        return no_store


router = APIRouter(prefix="/api/practice", route_class=PracticeRoute)


class StartPractice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: PracticeTopic
    request_id: UUID
    session_id: Annotated[StrictInt, Field(gt=0, le=2**63 - 1)] | None = None


@router.post("/start")
async def start_practice(
    command: StartPractice,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> Response:
    response.headers["Cache-Control"] = "no-store"
    bot = getattr(request.app.state, "bot", None)
    dispatcher = getattr(request.app.state, "dispatcher", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if bot is None or dispatcher is None or session_factory is None:
        raise HTTPException(
            503,
            detail="Practice is temporarily unavailable.",
            headers={"Cache-Control": "no-store"},
        )
    try:
        async with session_factory.begin() as session:
            learner = await get_user(session, user_id)
            if learner is None:
                raise HTTPException(
                    404, detail="Profile not found.", headers={"Cache-Control": "no-store"}
                )
            # The normal text workflow refreshes this value; preserve the saved identity.
            username = learner.username
            if command.session_id is not None and command.topic != "next_step":
                raise HTTPException(422, "Saved sessions are only used for next-step practice.")
            practice_context = await load_practice_context(session, user_id)
            starter = await build_practice_starter(
                session, user_id, command.topic,
                **({"session_id": command.session_id} if command.session_id is not None else {}),
            )
            if starter is None:
                raise HTTPException(
                    409,
                    detail="No saved next practice step is available.",
                    headers={"Cache-Control": "no-store"},
                )
    except (SQLAlchemyError, StorageError):
        logger.warning("Failed to prepare practice start")
        raise HTTPException(
            503,
            detail="Practice is temporarily unavailable.",
            headers={"Cache-Control": "no-store"},
        ) from None

    # Negative IDs form a separate namespace from real Telegram messages, in signed BIGINT.
    identity = f"practice:{command.topic}:{command.request_id}"
    if command.session_id is not None:
        identity += f":{command.session_id}"
    digest = sha256(identity.encode()).digest()
    message_id = -(int.from_bytes(digest[:8], "big") & ((1 << 63) - 1) or 1)
    update = Update(
        update_id=message_id,
        message=Message(
            message_id=message_id,
            date=datetime.now(UTC),
            chat=Chat(id=user_id, type="private"),
            from_user=User(id=user_id, first_name="Learner", is_bot=False, username=username),
            text=starter,
        ),
    )
    try:
        outcome = await dispatcher.feed_update(bot, update, practice_context=practice_context)
        if not isinstance(outcome, PracticeStartOutcome):
            outcome = PracticeStartOutcome("unavailable")
        elif outcome.status == "duplicate":
            async with session_factory.begin() as session:
                delivered = await has_delivered_practice_reply(session, user_id, message_id)
            if delivered:
                outcome = PracticeStartOutcome("already_started", retry_available=False)
    except StalePracticeError:
        outcome = PracticeStartOutcome("stale", retry_available=False)
    except Exception:
        logger.warning("Failed to start practice")
        outcome = PracticeStartOutcome("unavailable")

    status_codes = {
        "started": 200, "already_started": 200, "busy": 409, "duplicate": 409,
        "limit": 429, "unavailable": 503, "stale": 409,
    }
    return JSONResponse(
        status_code=status_codes[outcome.status],
        content={
            "ok": outcome.status in {"started", "already_started"},
            "status": outcome.status,
            "retry_available": outcome.retry_available,
        },
        headers={"Cache-Control": "no-store"},
    )
