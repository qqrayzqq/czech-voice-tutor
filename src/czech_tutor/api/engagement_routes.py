"""Optional owner-bound pilot feedback and content-free interaction counters."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.telegram.general_feedback import notify_general_feedback
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.general_feedback import (
    FeedbackCommand,
    FeedbackConflict,
    FeedbackLimit,
    FeedbackNotFound,
    submit_feedback,
)
from czech_tutor.tutor.pilot_feedback import (
    ReportCommand,
    ReportConflict,
    ReportLimit,
    ReportNotFound,
    ReportResult,
    submit_report,
)
from czech_tutor.tutor.product_events import ClientEventCommand, record_client_event

logger = logging.getLogger(__name__)
router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}


@router.post("/api/replies/{reply_id}/report")
async def report_reply(
    reply_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
    command: ReportCommand,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> ReportResult:
    response.headers.update(_NO_STORE)
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(503, "Feedback is temporarily unavailable.", headers=_NO_STORE)
    try:
        async with factory.begin() as session:
            return await submit_report(session, user_id, reply_id, command)
    except ReportNotFound:
        raise HTTPException(404, "Reply not found.", headers=_NO_STORE) from None
    except ReportConflict:
        raise HTTPException(409, "Report request conflicts with an earlier submission.",
                            headers=_NO_STORE) from None
    except ReportLimit:
        raise HTTPException(429, "Daily report limit reached.", headers=_NO_STORE) from None
    except (SQLAlchemyError, StorageError):
        logger.warning("Failed to save learner report: reply_id=%s", reply_id)
        raise HTTPException(503, "Feedback is temporarily unavailable.",
                            headers=_NO_STORE) from None


@router.post("/api/events")
async def record_interaction(
    command: ClientEventCommand,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> dict[str, bool]:
    response.headers.update(_NO_STORE)
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(503, "Interaction recording is unavailable.", headers=_NO_STORE)
    try:
        async with factory.begin() as session:
            recorded = await record_client_event(session, user_id, command)
        return {"recorded": recorded}
    except (SQLAlchemyError, StorageError):
        logger.warning("Failed to record learner interaction")
        raise HTTPException(503, "Interaction recording is unavailable.",
                            headers=_NO_STORE) from None


@router.post("/api/feedback")
async def general_feedback(
    command: FeedbackCommand,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> dict[str, bool]:
    response.headers.update(_NO_STORE)
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(503, "Feedback is temporarily unavailable.", headers=_NO_STORE)
    try:
        async with factory.begin() as session:
            result = await submit_feedback(session, user_id, command)
    except FeedbackNotFound:
        raise HTTPException(404, "Profile not found.", headers=_NO_STORE) from None
    except FeedbackConflict:
        raise HTTPException(409, "Feedback request conflicts with an earlier submission.",
                            headers=_NO_STORE) from None
    except FeedbackLimit:
        raise HTTPException(429, "Daily feedback limit reached.", headers=_NO_STORE) from None
    except (SQLAlchemyError, StorageError):
        logger.warning("Failed to save general feedback")
        raise HTTPException(503, "Feedback is temporarily unavailable.",
                            headers=_NO_STORE) from None
    await notify_general_feedback(
        factory, getattr(request.app.state, "bot", None), result.feedback_id,
    )
    return {"ok": True}
