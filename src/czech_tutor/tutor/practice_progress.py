"""Deterministic practice facts; never infer mastery from exposure or ASR."""

import re
import unicodedata
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message, MessageCorrection, User, VoiceJob
from czech_tutor.persistence.models.practice import (
    PracticeFinishRequest,
    PracticePreference,
    PracticeSession,
)
from czech_tutor.tutor.practice_schemas import (
    GoalPreference,
    PracticePoint,
    PracticeResume,
    PracticeSummary,
    RepeatedPhrase,
)

_PHRASE = re.compile(r"[a-záčďéěíňóřšťúůýž]+(?: [a-záčďéěíňóřšťúůýž]+){0,3}", re.I)
_GOAL_INSTRUCTIONS = {
    "work": "When the learner needs a new topic, offer everyday workplace conversation.",
    "daily": "When the learner needs a new topic, offer ordinary daily life in Czechia.",
    "health": "When the learner needs a new topic, practise language for a doctor visit; "
    "do not provide medical advice.",
    "confidence": "Prefer gentle conversational practice and short, usable speaking turns.",
}


def practice_goal_instruction(goal: str) -> str:
    instruction = _GOAL_INSTRUCTIONS.get(goal)
    if not instruction:
        return ""
    return (
        "\nOptional learner practice goal. The learner's current request and topic have "
        "priority; never redirect an ongoing conversation to this goal. " + instruction
    )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _unaccented(value: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", _normalized(value))
        if not unicodedata.combining(char)
    )


def _contains(text: str, phrase: str) -> bool:
    return (
        re.search(r"(?<!\w)" + re.escape(_normalized(phrase)) + r"(?!\w)", _normalized(text))
        is not None
    )


async def load_goal(session: AsyncSession, user_id: int) -> GoalPreference | None:
    exists = (
        await session.execute(select(User.telegram_user_id).where(User.telegram_user_id == user_id))
    ).scalar_one_or_none()
    if exists is None:
        return None
    row = await session.execute(
        select(PracticePreference).where(PracticePreference.telegram_user_id == user_id)
    )
    saved = row.scalar_one_or_none()
    return GoalPreference(goal=saved.goal if saved else "general")


async def save_goal(session: AsyncSession, user_id: int, goal: str) -> bool:
    validated = GoalPreference(goal=goal)
    owner = (
        await session.execute(
            select(User).where(User.telegram_user_id == user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if owner is None:
        return False
    row = await session.execute(
        select(PracticePreference).where(PracticePreference.telegram_user_id == user_id)
    )
    preference = row.scalar_one_or_none()
    if preference is None:
        session.add(PracticePreference(telegram_user_id=user_id, goal=validated.goal))
    else:
        preference.goal = validated.goal
    await session.flush()
    return True


async def _conversation(session: AsyncSession, user_id: int) -> Conversation | None:
    return (
        await session.execute(select(Conversation).where(Conversation.telegram_user_id == user_id))
    ).scalar_one_or_none()


async def _turns(
    session: AsyncSession,
    conversation: Conversation,
    *,
    source_ids: list[int] | None = None,
) -> list[tuple[Message, Message]]:
    reply = aliased(Message)
    rows = (
        await session.execute(
            select(Message, reply)
            .join(reply, reply.reply_to_message_id == Message.id)
            .where(
                Message.conversation_id == conversation.id,
                reply.conversation_id == conversation.id,
                Message.role == "user",
                reply.role == "assistant",
                Message.generation_status == "completed",
                Message.telegram_message_id > 0,
                Message.id > conversation.history_reset_after_id,
                Message.feedback_status != "superseded",
                reply.feedback_status != "superseded",
                reply.telegram_chat_id == conversation.telegram_user_id,
                reply.telegram_message_id.is_not(None),
                Message.id.in_(source_ids) if source_ids is not None else True,
            )
            .order_by(Message.id.desc())
            .limit(200)
        )
    ).all()
    return list(reversed(rows))


async def _evidence(
    session: AsyncSession, pairs: list[tuple[Message, Message]]
) -> list[RepeatedPhrase]:
    if len(pairs) < 3:
        return []
    ids = [source.id for source, _ in pairs]
    voice = set(
        (
            await session.execute(
                select(VoiceJob.source_message_id).where(VoiceJob.source_message_id.in_(ids))
            )
        ).scalars()
    )
    corrections = (
        (
            await session.execute(
                select(MessageCorrection)
                .where(MessageCorrection.message_id.in_(ids), MessageCorrection.kind == "error")
                .order_by(MessageCorrection.id)
            )
        )
        .scalars()
        .all()
    )
    by_id = {source.id: (index, source, reply) for index, (source, reply) in enumerate(pairs)}
    result = []
    seen = set()
    for correction in corrections:
        index, source, reply = by_id[correction.message_id]
        phrase = correction.corrected.strip()
        if (
            source.id in voice
            or reply.feedback_status != "evaluated"
            or source.feedback_status != "evaluated"
            or len(phrase) > 64
            or not _PHRASE.fullmatch(phrase)
            or _normalized(phrase) in seen
            or _unaccented(correction.original) == _unaccented(phrase)
            or not _contains(source.text, correction.original)
            or _contains(source.text, phrase)
        ):
            continue
        for later, later_reply in pairs[index + 2 :]:
            if (
                later.id in voice
                or later.feedback_status != "evaluated"
                or later_reply.feedback_status != "evaluated"
                or not _contains(later.text, phrase)
                or len(later.text.split()) < 4
                or _normalized(later.text) == _normalized(source.text)
                or any(
                    item.message_id == later.id and _contains(item.original, phrase)
                    for item in corrections
                )
            ):
                continue
            result.append(
                RepeatedPhrase(
                    phrase=phrase, correction_message_id=source.id, reuse_message_id=later.id
                )
            )
            seen.add(_normalized(phrase))
            break
        if len(result) == 3:
            break
    return result


async def _practice_points(
    session: AsyncSession,
    pairs: list[tuple[Message, Message]],
) -> list[PracticePoint]:
    if not pairs:
        return []
    by_id = {source.id: (source, reply) for source, reply in pairs}
    voice = set(
        (
            await session.execute(
                select(VoiceJob.source_message_id).where(VoiceJob.source_message_id.in_(by_id))
            )
        ).scalars()
    )
    rows = (
        await session.execute(
            select(MessageCorrection)
            .where(MessageCorrection.message_id.in_(by_id), MessageCorrection.kind == "error")
            .order_by(MessageCorrection.id.desc())
            .limit(30)
        )
    ).scalars()
    result, seen = [], set()
    for row in rows:
        source, reply = by_id[row.message_id]
        if (
            row.message_id in voice
            or source.feedback_status != "evaluated"
            or reply.feedback_status != "evaluated"
            or row.original not in source.text
            or not row.original.strip()
            or not row.corrected.strip()
            or len(row.original) > 160
            or len(row.corrected) > 160
            or _normalized(row.corrected) in seen
            or _unaccented(row.original) == _unaccented(row.corrected)
        ):
            continue
        result.append(
            PracticePoint(
                original=row.original,
                corrected=row.corrected,
                explanation=row.explanation_ru[:400],
                source_message_id=source.id,
            )
        )
        seen.add(_normalized(row.corrected))
        if len(result) == 3:
            break
    return result


async def _summary(session: AsyncSession, pairs: list[tuple[Message, Message]]) -> PracticeSummary:
    if not pairs:
        return PracticeSummary()
    points = await _practice_points(session, pairs)
    language = (
        await session.execute(
            select(User.interface_language).where(
                User.telegram_user_id == pairs[-1][0].telegram_chat_id
            )
        )
    ).scalar_one_or_none()
    if points:
        next_step = (
            "Склади нову фразу з виразом"
            if language == "uk"
            else "Составь новую фразу с выражением"
        ) + f" «{points[0].corrected}»."
    else:
        questions = [
            question.strip()
            for question in re.findall(r"[^.!?]*\?", pairs[-1][1].text)
            if 3 <= len(question.strip()) <= 160
        ]
        if questions:
            next_step = (
                "Продовж розмову: дай відповідь на запитання"
                if language == "uk"
                else "Продолжи разговор: ответь на вопрос"
            )
            next_step += f" «{questions[-1]}»"
        else:
            next_step = (
                "Продовж цю тему: додай одну подробицю або постав уточнювальне запитання."
                if language == "uk"
                else "Продолжи эту тему: добавь одну подробность или задай уточняющий вопрос."
            )
    return PracticeSummary(
        exchange_count=len(pairs),
        started_at=_utc(pairs[0][0].created_at),
        source_message_ids=[source.id for source, _ in pairs],
        repeated_phrases=await _evidence(session, pairs),
        practice_points=points,
        recap_status="too_short" if len(pairs) < 3 else "not_requested",
        recap_next_step=next_step,
        last_user_excerpt=" ".join(pairs[-1][0].text.split())[:180],
        can_resume=True,
    )


async def _cached(
    session: AsyncSession,
    conversation: Conversation,
    saved: PracticeSession,
    pairs: list[tuple[Message, Message]],
) -> PracticeSummary:
    if saved.reset_after_id != conversation.history_reset_after_id:
        return PracticeSummary()
    selected = [pair for pair in pairs if pair[0].id in saved.source_message_ids]
    if [pair[0].id for pair in selected] != saved.source_message_ids:
        selected = await _turns(session, conversation, source_ids=saved.source_message_ids)
        if [pair[0].id for pair in selected] != saved.source_message_ids:
            return PracticeSummary()
    # Validate persisted proof again: changed ASR/feedback must not retain old achievements.
    result = await _summary(session, selected)
    return result.model_copy(
        update={
            "session_id": saved.id,
            "finished_at": _utc(saved.finished_at),
            "rating": saved.rating,
            "rating_requested": bool(saved.summary.get("rating_requested"))
            and saved.rating is None,
        }
    )


async def load_finished_summary(
    session: AsyncSession,
    user_id: int,
    session_id: int,
) -> PracticeSummary:
    conversation = await _conversation(session, user_id)
    if conversation is None:
        return PracticeSummary()
    saved = (
        await session.execute(
            select(PracticeSession).where(
                PracticeSession.id == session_id,
                PracticeSession.telegram_user_id == user_id,
                PracticeSession.conversation_id == conversation.id,
            )
        )
    ).scalar_one_or_none()
    if saved is None:
        return PracticeSummary()
    pairs = await _turns(session, conversation, source_ids=saved.source_message_ids)
    return await _cached(session, conversation, saved, pairs)


async def load_summary(session: AsyncSession, user_id: int) -> PracticeSummary:
    conversation = await _conversation(session, user_id)
    if conversation is None:
        return PracticeSummary()
    pairs = await _turns(session, conversation)
    if not pairs:
        return PracticeSummary()
    saved = (
        await session.execute(
            select(PracticeSession)
            .where(
                PracticeSession.conversation_id == conversation.id,
                PracticeSession.reset_after_id == conversation.history_reset_after_id,
            )
            .order_by(PracticeSession.last_source_id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    current = [pair for pair in pairs if saved is None or pair[0].id > saved.last_source_id]
    if not current:
        return await _cached(session, conversation, saved, pairs) if saved else PracticeSummary()
    start = 0
    for index in range(1, len(current)):
        if _utc(current[index][0].created_at) - _utc(current[index - 1][0].created_at) >= timedelta(
            minutes=30
        ):
            start = index
    return await _summary(session, current[start:])


async def finish_practice(
    session: AsyncSession,
    user_id: int,
    request_id: str,
    *,
    now: datetime | None = None,
) -> PracticeSummary:
    owner = (
        await session.execute(
            select(User).where(User.telegram_user_id == user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if owner is None:
        return PracticeSummary()
    conversation = await _conversation(session, user_id)
    if conversation is None:
        return PracticeSummary()
    previous = (
        await session.execute(
            select(PracticeSession)
            .join(PracticeFinishRequest, PracticeFinishRequest.session_id == PracticeSession.id)
            .where(
                PracticeFinishRequest.telegram_user_id == user_id,
                PracticeFinishRequest.request_id == request_id,
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        return await _cached(session, conversation, previous, await _turns(session, conversation))
    result = await load_summary(session, user_id)
    if not result.source_message_ids:
        return result
    if result.session_id is None:
        already_finished = (
            await session.execute(
                select(PracticeSession.id)
                .where(
                    PracticeSession.telegram_user_id == user_id,
                    PracticeSession.summary["exchange_count"].as_integer() >= 3,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        result.rating_requested = result.exchange_count >= 3 and already_finished is None
        result.finished_at = now or datetime.now(UTC)
        saved = PracticeSession(
            telegram_user_id=user_id,
            conversation_id=conversation.id,
            first_source_id=result.source_message_ids[0],
            last_source_id=result.source_message_ids[-1],
            reset_after_id=conversation.history_reset_after_id,
            source_message_ids=result.source_message_ids,
            summary=result.model_dump(mode="json"),
            finished_at=result.finished_at,
        )
        session.add(saved)
        await session.flush()
        result.session_id = saved.id
    session.add(
        PracticeFinishRequest(
            telegram_user_id=user_id, request_id=request_id, session_id=result.session_id
        )
    )
    await session.flush()
    return result


async def save_rating(
    session: AsyncSession,
    user_id: int,
    session_id: int,
    value: str,
    comment: str | None,
) -> bool:
    from czech_tutor.tutor.practice_schemas import RatePractice

    rating = RatePractice(session_id=session_id, value=value, comment=comment)
    saved = (
        await session.execute(
            select(PracticeSession)
            .join(Conversation, Conversation.id == PracticeSession.conversation_id)
            .where(
                PracticeSession.id == session_id,
                PracticeSession.telegram_user_id == user_id,
                PracticeSession.reset_after_id == Conversation.history_reset_after_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if saved is None:
        return False
    saved.rating, saved.rating_comment = rating.value, rating.comment or None
    await session.flush()
    return True


async def load_resume(session: AsyncSession, user_id: int) -> PracticeResume:
    conversation = await _conversation(session, user_id)
    pairs = await _turns(session, conversation) if conversation else []
    if not pairs:
        return PracticeResume()
    source = pairs[-1][0]
    return PracticeResume(
        can_resume=True, excerpt=" ".join(source.text.split())[:180], source_message_id=source.id
    )


async def claim_finish_notice(session: AsyncSession, user_id: int, request_id: str) -> bool:
    claim = (
        await session.execute(
            select(PracticeFinishRequest)
            .where(
                PracticeFinishRequest.telegram_user_id == user_id,
                PracticeFinishRequest.request_id == request_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if claim is None or claim.notice_attempted:
        return False
    claim.notice_attempted = True
    await session.flush()
    return True


async def claim_rating_prompt(session: AsyncSession, user_id: int, session_id: int) -> bool:
    saved = (
        await session.execute(
            select(PracticeSession)
            .where(PracticeSession.telegram_user_id == user_id, PracticeSession.id == session_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if saved is None or saved.rating is not None or not saved.summary.get("rating_requested"):
        return False
    saved.summary = {**saved.summary, "rating_requested": False}
    await session.flush()
    return True
