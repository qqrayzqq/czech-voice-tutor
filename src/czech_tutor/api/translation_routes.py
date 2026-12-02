import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.integrations.deepl import TranslationLimit, TranslationUnavailable, translate
from czech_tutor.persistence.feedback_queries import get_reply_for_user
from czech_tutor.persistence.translations import claim_translation, save_translation
from czech_tutor.persistence.users import get_user
from czech_tutor.tutor.translation import TranslatedReply, TranslationSelection, resolve_selection

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/api/feedback/{reply_id}/translation")
async def translate_reply(
    reply_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
    selection: TranslationSelection,
    request: Request,
    response: Response,
    user_id: Annotated[int, Depends(get_current_user_id)],
) -> TranslatedReply:
    state = request.app.state
    api_key = getattr(state.settings, "deepl_api_key", None)
    if not api_key:
        raise HTTPException(503, detail="Translation is not configured.")
    response.headers["Cache-Control"] = "no-store"
    token = uuid4().hex
    try:
        async with state.session_factory.begin() as session:
            reply = await get_reply_for_user(session, reply_id, user_id)
            if reply is None:
                raise HTTPException(404, detail="Reply not found.")
            learner = await get_user(session, user_id)
            if learner is None:
                raise HTTPException(404, detail="Profile not found.")
            language = learner.interface_language or "ru"
            try:
                start, end, context = resolve_selection(reply.text, selection)
            except ValueError:
                raise HTTPException(422, detail="Invalid translation selection.") from None
            source = reply.text[start:end]
            key = dict(reply_id=reply_id, language=language, start_offset=start, end_offset=end)
            cached = await claim_translation(session, key, user_id, token, datetime.now(UTC))
        if cached is None:
            cached = await translate(state.translation_client, api_key, source, language, context)
            async with state.session_factory.begin() as session:
                if not await save_translation(session, key, token, cached):
                    raise TranslationUnavailable
        return TranslatedReply(translation=cached, language=language)
    except TranslationLimit:
        raise HTTPException(429, detail="Translation limit reached.") from None
    except TranslationUnavailable:
        raise HTTPException(503, detail="Translation is temporarily unavailable.") from None
    except SQLAlchemyError:
        logger.warning("Failed to access reply translation storage.")
        raise HTTPException(503, detail="Translation is temporarily unavailable.") from None
