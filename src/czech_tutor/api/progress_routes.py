"""Owner-checked practice preferences and cached conversation recaps."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.tutor.pilot_activity import best_effort_event
from czech_tutor.tutor.practice_progress import (
    claim_rating_prompt,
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
            return await attach_cached_recap(session, user_id, result)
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
            result = await finish_practice(session, user_id, str(action.request_id))
            if result.rating_requested and result.session_id is not None:
                result.rating_requested = await claim_rating_prompt(
                    session,
                    user_id,
                    result.session_id,
                )
    except SQLAlchemyError:
        raise _unavailable() from None
    if result.session_id is not None:
        await best_effort_event(
            request.app.state.session_factory, user_id, "practice_finished", str(result.session_id)
        )
        recap_service = getattr(request.app.state, "recap_service", None)
        if recap_service is not None:
            rating_requested = result.rating_requested
            try:
                result = await recap_service.generate(user_id, result.session_id)
                result.rating_requested = rating_requested and result.session_id is not None
            except Exception:
                logger.warning("Failed to build optional practice recap")
                result.recap_status = "unavailable"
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
