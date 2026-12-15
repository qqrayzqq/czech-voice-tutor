"""Keep a damaged attribution out of later prompts without editing stored messages."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.models import Message, VoiceJob
from czech_tutor.tutor.voice_feedback import _broken_report


def context_text(text: str, job: VoiceJob) -> str:
    if (job.status != "confirmed" or job.confirmed_text is not None
            or (job.transcript or "").strip() != text):
        return text
    metadata = job.asr_metadata
    if not isinstance(metadata, dict) or metadata.get("uncertainty_alignment") != "aligned":
        return text
    marks = metadata.get("low_confidence_words_1based")
    words = list(re.finditer(r"\S+", text))
    if (not isinstance(marks, list)
            or not all(type(i) is int and 1 <= i <= len(words) for i in marks)
            or len(set(marks)) != len(marks)):
        return text
    broken = _broken_report(words, {i - 1 for i in marks})
    if not broken:
        return text
    start, end = broken[2]
    # Preserve offsets of clear words for the recap's character-level evidence.
    return text[:start] + "…".ljust(end - start) + text[end:]


async def masked_inputs(
    session: AsyncSession, user_id: int, inputs: dict[int, str],
) -> dict[int, str]:
    candidates = [i for i, t in inputs.items() if re.search(
        r"\b(?:že|aby|jestli|(?:řekl|říkal|napsal|povídal)[aiy]?)\b", t, re.I,
    )]
    if not candidates:
        return {}
    result = await session.execute(
        select(VoiceJob).join(Message, Message.id == VoiceJob.source_message_id).where(
            VoiceJob.source_message_id.in_(candidates),
            VoiceJob.telegram_user_id == user_id,
            VoiceJob.telegram_chat_id == Message.telegram_chat_id,
            VoiceJob.telegram_chat_id == user_id,
            VoiceJob.telegram_message_id == Message.telegram_message_id,
            VoiceJob.status == "confirmed",
            VoiceJob.confirmed_text.is_(None),
        )
    )
    return {
        j.source_message_id: context_text(inputs[j.source_message_id], j)
        for j in result.scalars()
    }
