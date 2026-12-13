import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.integrations.deepl import TranslationLimit, TranslationUnavailable, translate
from czech_tutor.persistence.translations import claim_translation, save_translation
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.feedback_service import load_reply_feedback, translation_texts
from czech_tutor.tutor.pilot_activity import best_effort_client_event
from czech_tutor.tutor.product_events import ClientEventCommand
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
    reply_translator = getattr(state, "reply_translator", None)
    hosted = getattr(state, "learning_available", False)
    if hosted and not api_key and not callable(reply_translator):
        from czech_tutor.learning.providers import LearningModel
        from czech_tutor.learning.reply_translation import translate_reply as translate_saved

        async def reply_translator(source, language, context):
            return await translate_saved(LearningModel(state, user_id), source, language, context)

    if not api_key and not callable(reply_translator):
        raise HTTPException(503, detail="Translation is not configured.")
    response.headers["Cache-Control"] = "no-store"
    token = uuid4().hex
    try:
        async with state.session_factory.begin() as session:
            feedback = await load_reply_feedback(session, reply_id, user_id)
            if feedback is None:
                raise HTTPException(404, detail="Reply not found.")
            text = translation_texts(feedback).get(selection.source)
            if text is None:
                raise HTTPException(404, detail="Translation source not found.")
            language = feedback.interface_language
            try:
                start, end, context = resolve_selection(text, selection)
            except ValueError:
                raise HTTPException(422, detail="Invalid translation selection.") from None
            source = text[start:end]
            key = dict(reply_id=reply_id, source_key=selection.source, language=language,
                       start_offset=start, end_offset=end)
            cached = await claim_translation(session, key, user_id, token, datetime.now(UTC))
        if cached is None:
            if callable(reply_translator):
                try:
                    async with asyncio.timeout(22):
                        cached = await reply_translator(source, language, context)
                except TimeoutError:
                    raise TranslationUnavailable from None
            else:
                cached = await translate(
                    state.translation_client, api_key, source, language, context
                )
            async with state.session_factory.begin() as session:
                if not await save_translation(session, key, token, cached):
                    raise TranslationUnavailable
        await best_effort_client_event(
            state.session_factory, user_id, ClientEventCommand(
                name="translation_requested", reply_id=reply_id, source=selection.source,
            ),
        )
        return TranslatedReply(translation=cached, language=language)
    except TranslationLimit:
        raise HTTPException(429, detail="Translation limit reached.") from None
    except TranslationUnavailable:
        raise HTTPException(503, detail="Translation is temporarily unavailable.") from None
    except (SQLAlchemyError, StorageError):
        logger.warning("Failed to access reply translation storage.")
        raise HTTPException(503, detail="Translation is temporarily unavailable.") from None
