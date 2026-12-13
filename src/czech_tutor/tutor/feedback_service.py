from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.feedback_queries import (
    get_corrections_for_message,
    get_feedback_source,
    get_practice_starter,
    get_reply_for_user,
    get_voice_feedback_evidence,
)
from czech_tutor.persistence.users import get_user
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.practice import next_step_instruction
from czech_tutor.tutor.schemas import Correction, ReplyFeedback
from czech_tutor.tutor.speech_uncertainty import SpeechUncertainty, describe_speech_uncertainty


def translation_texts(feedback: ReplyFeedback) -> dict[str, str]:
    """Resolve source identifiers against the saved, owner-checked feedback."""
    # English explanations cannot be segmented by the UI's Latin-script filter.
    # Without trusted Czech spans, exclude them both from discovery and translation.
    texts = {"reply": feedback.reply_cs}
    if feedback.feedback_language != "en":
        texts["note"] = feedback.note_ru
    for index, correction in enumerate(feedback.corrections):
        prefix = f"correction.{index}."
        texts[prefix + "original"] = correction.original
        texts[prefix + "corrected"] = correction.corrected
        if feedback.feedback_language != "en":
            texts[prefix + "explanation"] = correction.explanation_ru
    return texts


async def load_reply_feedback(
    session: AsyncSession,
    reply_id: int,
    telegram_user_id: int,
) -> ReplyFeedback | None:
    """Read saved feedback for its owner within the caller's session."""
    try:
        reply = await get_reply_for_user(session, reply_id, telegram_user_id)
        if reply is None:
            return None

        source_message_id = reply.reply_to_message_id
        if source_message_id is None:
            raise StorageError("Saved reply is missing its source message.")

        source = await get_feedback_source(session, reply_id, telegram_user_id)
        if source is None:
            return None
        learner_source = bool(source[0])
        corrections = (
            await get_corrections_for_message(session, source_message_id) if learner_source else []
        )
        user = await get_user(session, telegram_user_id)
        locale = (user.interface_language or "ru") if user else "ru"
        instruction = None
        if not learner_source:
            starter = await get_practice_starter(session, reply_id, telegram_user_id)
            instruction = (next_step_instruction(starter, locale, reply.text)
                           if isinstance(starter, str) else None)
        uncertainty = None
        if learner_source and source[1]:
            evidence = await get_voice_feedback_evidence(session, reply_id, telegram_user_id)
            uncertainty = (describe_speech_uncertainty(*evidence)
                           if evidence is not None and evidence[0] == source[0]
                           else SpeechUncertainty(status='unavailable'))
    except SQLAlchemyError as error:
        raise StorageError("Failed to load reply feedback.") from error

    stored_status = (reply.feedback_status or "evaluated") if learner_source else "not_evaluated"
    known_status = stored_status in {"evaluated", "not_evaluated", "clarification", "superseded"}
    status = stored_status if known_status else "not_evaluated"
    return ReplyFeedback(
        reply_id=reply.id,
        source_text=source[0],
        speech_uncertainty=uncertainty,
        source_type=("voice" if source[1] else "text") if learner_source else None,
        reply_cs=reply.text,
        note_ru=(reply.note_ru or "")
        if learner_source and known_status and status not in {"clarification", "superseded"}
        else "",
        corrections=[
            Correction(
                original=correction.original,
                corrected=correction.corrected,
                explanation_ru=correction.explanation_ru,
                kind=correction.kind or "error",
            )
            for correction in corrections
            if status == "evaluated"
        ],
        advice_count=sum(c.kind == "advice" for c in corrections) if status == "evaluated" else 0,
        feedback_status=status,
        feedback_language=reply.feedback_language or "ru",
        interface_language=locale,
        practice_instruction=instruction,
    )
