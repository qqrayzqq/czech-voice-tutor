"""Owner-checked practice preferences and cached conversation recaps."""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.tutor.general_feedback import claim_general_feedback_prompt
from czech_tutor.tutor.pilot_activity import best_effort_event
from czech_tutor.tutor.practice_activity import PracticeActivity, load_activity
from czech_tutor.tutor.practice_progress import (
    finish_practice,
    load_finished_summary,
    load_goal,
    load_resume,
    load_summary,
    save_goal,
    save_rating,
)
from czech_tutor.tutor.practice_recap import attach_cached_recap
from czech_tutor.tutor.practice_schemas import (
    FinishPractice,
    GoalPreference,
    PracticeResume,
    PracticeSummary,
    RatePractice,
)
from czech_tutor.tutor.recap_offer import can_finish_from_reply

logger = logging.getLogger(__name__)
router = APIRouter()
Owner = Annotated[int, Depends(get_current_user_id)]


def _unavailable() -> HTTPException:
    logger.warning("Practice progress storage is unavailable")
    return HTTPException(
        503, "Practice progress is temporarily unavailable.", headers={"Cache-Control": "no-store"}
    )


async def _require_profile(session, user_id: int) -> None:
    if await load_goal(session, user_id) is None:
        raise HTTPException(404, "Profile not found.")


@router.get("/api/practice/activity")
async def get_activity(
    request: Request, response: Response, user_id: Owner,
) -> PracticeActivity:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            result = await load_activity(session, user_id)
    except SQLAlchemyError:
        raise _unavailable() from None
    if result is None:
        raise HTTPException(404, "Profile not found.")
    return result


@router.get("/api/practice/goal")
async def get_goal(request: Request, response: Response, user_id: Owner) -> GoalPreference:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            preference = await load_goal(session, user_id)
    except SQLAlchemyError:
        raise _unavailable() from None
    if preference is None:
        raise HTTPException(404, "Profile not found.")
    return preference


@router.patch("/api/practice/goal")
async def patch_goal(
    preference: GoalPreference,
    request: Request,
    response: Response,
    user_id: Owner,
) -> GoalPreference:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            found = await save_goal(session, user_id, preference.goal)
    except SQLAlchemyError:
        raise _unavailable() from None
    if not found:
        raise HTTPException(404, "Profile not found.")
    return preference


@router.get("/api/practice/summary")
async def get_summary(
    request: Request, response: Response, user_id: Owner,
    session_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
) -> PracticeSummary:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            await _require_profile(session, user_id)
            if session_id is not None:
                result = await load_finished_summary(session, user_id, session_id)
                if result.session_id is None:
                    raise HTTPException(404, "Practice session not found.")
            else:
                result = await load_summary(session, user_id)
            current = await load_summary(session, user_id) if session_id is not None else result
            count = current.exchange_count if current.session_id is None else 0
            result = await attach_cached_recap(session, user_id, result)
            return result.model_copy(update={
                "rating_requested": False,
                "current_exchange_count": count,
                "can_finish_current": count >= 3,
            })
    except SQLAlchemyError:
        raise _unavailable() from None


@router.post("/api/practice/finish")
async def finish(
    action: FinishPractice,
    request: Request,
    response: Response,
    user_id: Owner,
) -> PracticeSummary:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            await _require_profile(session, user_id)
            if action.offer_reply_id is not None and not await can_finish_from_reply(
                session, user_id, action.offer_reply_id, request_id=str(action.request_id),
            ):
                raise HTTPException(409, "Practice invitation is no longer current.",
                                    headers={"Cache-Control": "no-store"})
            result = await finish_practice(session, user_id, str(action.request_id))
            result.rating_requested = False
    except SQLAlchemyError:
        raise _unavailable() from None
    if result.session_id is not None:
        await best_effort_event(
            request.app.state.session_factory, user_id, "practice_finished", str(result.session_id)
        )
        recap_service = getattr(request.app.state, "recap_service", None)
        if recap_service is not None:
            try:
                result = await recap_service.generate(user_id, result.session_id)
                result.rating_requested = False
            except Exception:
                logger.warning("Failed to build optional practice recap")
                result.recap_status = "unavailable"
        if result.session_id is not None:
            try:
                async with asyncio.timeout(1):
                    async with request.app.state.session_factory.begin() as session:
                        claimed = await claim_general_feedback_prompt(session, user_id)
                result.general_feedback_requested = claimed
            except (SQLAlchemyError, TimeoutError):
                logger.warning("Failed to claim optional general feedback prompt")
    return result


@router.post("/api/practice/rating")
async def rate(
    rating: RatePractice,
    request: Request,
    response: Response,
    user_id: Owner,
) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            found = await save_rating(
                session, user_id, rating.session_id, rating.value, rating.comment
            )
    except SQLAlchemyError:
        raise _unavailable() from None
    if not found:
        raise HTTPException(404, "Practice session not found.")
    return {"ok": True}


@router.get("/api/practice/resume")
async def get_resume(request: Request, response: Response, user_id: Owner) -> PracticeResume:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with request.app.state.session_factory.begin() as session:
            await _require_profile(session, user_id)
            return await load_resume(session, user_id)
    except SQLAlchemyError:
        raise _unavailable() from None
