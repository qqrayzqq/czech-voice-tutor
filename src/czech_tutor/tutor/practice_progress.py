"""Deterministic practice facts; never infer mastery from exposure or ASR."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message, MessageCorrection, User, VoiceJob
from czech_tutor.persistence.models.practice import (
    PracticeFinishRequest,
    PracticePreference,
    PracticeSession,
)
from czech_tutor.tutor.grammar_guard import invalid_change, saved_correction
from czech_tutor.tutor.practice_forms import MODAL, reflexive_span
from czech_tutor.tutor.practice_schemas import (
    GoalPreference,
    PracticePoint,
    PracticeResume,
    PracticeSummary,
    ProgressObservation,
    RepeatedPhrase,
    ReviewFocus,
)
from czech_tutor.tutor.practice_voice_evidence import (
    clear_voice_edit,
    clear_voice_fragment,
    voice_evidence,
)
from czech_tutor.tutor.schemas import Correction

_PHRASE = re.compile(r"[a-záčďéěíňóřšťúůýž]+(?: [a-záčďéěíňóřšťúůýž]+){0,3}", re.I)
_INSTRUCTION = re.compile(
    r"\b(?:přelož|přeložit|napiš|opakuj|zopakuj|vysvětli|переведи|перевести|напиши|повтори|"
    r"объясни|переклади|поясни|зроби|translate|repeat|write)\b",
    re.I,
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


def _excerpt(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _question(text: str) -> str:
    questions = [
        value.strip()
        for value in re.findall(r"[^.!?\n]*\?", text)
        if 3 <= len(value.strip()) <= 160
    ]
    return questions[-1] if questions else ""


def _clean_learner_text(text: str) -> bool:
    # Ambiguous quotations and metalinguistic instructions are not evidence of reuse.
    return not any(char in text for char in "\"'„“”«»`‘’") and not _INSTRUCTION.search(text)


def _copied_from_tutor(
    text: str,
    phrase: str,
    preceding: list[tuple[Message, Message]],
) -> bool:
    if preceding and _contains(preceding[-1][1].text, phrase):
        return True
    sentences = [value.strip() for value in re.split(r"[.!?\n]+", text) if _contains(value, phrase)]
    return any(
        _normalized(sentence) in _normalized(reply.text)
        for sentence in sentences
        for _, reply in preceding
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
                Message.telegram_chat_id == conversation.telegram_user_id,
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


async def _resume_context(session: AsyncSession, conversation: Conversation) -> PracticeResume:
    reply = aliased(Message)
    pair = (
        await session.execute(
            select(Message, reply)
            .join(reply, reply.reply_to_message_id == Message.id)
            .where(
                Message.conversation_id == conversation.id,
                reply.conversation_id == conversation.id,
                Message.role == "user",
                reply.role == "assistant",
                Message.telegram_chat_id == conversation.telegram_user_id,
                Message.generation_status == "completed",
                Message.id > conversation.history_reset_after_id,
                Message.feedback_status != "superseded",
                reply.feedback_status != "superseded",
                reply.telegram_chat_id == conversation.telegram_user_id,
                reply.telegram_message_id > 0,
            )
            .order_by(reply.id.desc())
            .limit(1)
        )
    ).first()
    if pair is None:
        return PracticeResume()
    source, assistant = pair
    return PracticeResume(
        can_resume=True,
        excerpt=_excerpt(source.text, 180) if source.telegram_message_id > 0 else None,
        source_message_id=source.id,
        assistant_excerpt=" ".join(assistant.text.split()),
        question=_question(assistant.text),
    )


def _with_resume(summary: PracticeSummary, context: PracticeResume) -> PracticeSummary:
    return summary.model_copy(
        update={
            "can_resume": context.can_resume,
            "resume_reply": context.assistant_excerpt,
            "resume_question": context.question,
        }
    )


def _changed_tokens(original: str, corrected: str) -> tuple[list[str], list[str], int, int]:
    before, after = original.split(), corrected.split()
    start = 0
    while start < min(len(before), len(after)) and (
        _normalized(before[start]) == _normalized(after[start])
    ):
        start += 1
    stop = 0
    while stop < min(len(before), len(after)) - start and (
        _normalized(before[-stop - 1]) == _normalized(after[-stop - 1])
    ):
        stop += 1
    return before, after, start, stop


def _correction_key(original: str, corrected: str) -> tuple[str, str]:
    before, after, start, stop = _changed_tokens(original, corrected)
    changed_before = " ".join(before[start : len(before) - stop])
    changed_after = " ".join(after[start : len(after) - stop])
    # Insertions and short particles need their context to avoid unrelated matches.
    if min(len(changed_before), len(changed_after)) <= 2:
        return _normalized(original), _normalized(corrected)
    return _normalized(changed_before), _normalized(changed_after)


def _compact_correction(original: str, corrected: str) -> tuple[str, str]:
    key = _correction_key(original, corrected)
    if key == (_normalized(original), _normalized(corrected)):
        return original.strip(), corrected.strip()
    before, after, start, stop = _changed_tokens(original, corrected)
    left = max(0, start - 1)
    # Keep both words in a bound reflexive predicate (se zeptal / zeptal se).
    if left and {word.casefold() for word in before[left - 1 : start]} & {"se", "si"}:
        left -= 1
    # Include one shared neighbour, keeping the complete changed span intact.
    right = min(1, stop) if not start else 0
    return (
        " ".join(before[left : len(before) - stop + right]),
        " ".join(after[left : len(after) - stop + right]),
    )


def _particle_context(text: str, original: str, corrected: str) -> tuple[str, str] | None:
    """Expand only the practice span, never the saved highlight."""
    if not original or corrected.casefold() not in {"se", "si"}:
        return None
    matches = list(re.finditer(rf"(?<!\w){re.escape(original)}(?!\w)", text))
    if len(matches) != 1:
        return None
    left, right = text[:matches[0].start()], text[matches[0].end():]
    # Keep an adjacent lexical verb. A pronoun alone is not a usable drill.
    modal = re.match(rf"\s+{MODAL}\s+\w{{2,}}[aáeěiíouý]t\b", right, re.I)
    if modal:
        return original + modal[0], corrected + modal[0]
    following = re.match(r"\s+(\w{3,})\b", right)
    previous = re.search(r"\b(\w{3,})\s+$", left)
    # Bare -ou is also an adjective ending. Require a recognizable verb stem.
    plural = r"(?:vezm|nes|vez|ved|půjd|jd|řekn|zvedn|sedn|lehn|všimn|rozhodn|pomen)ou"
    if following and re.search(
        rf"(?:[aáeěiíouý]t|l[aiyo]?|me|te|[áí]m?|áš|íš|{plural})$", following[1], re.I
    ):
        return original + following[0], corrected + following[0]
    if previous and re.search(r"(?:[aáeěiíouý]t|l[aiyo]?)$", previous[1], re.I):
        return previous[0] + original, previous[0] + corrected
    return None


def _used_span(text: str, phrase: str) -> str | None:
    if _contains(text, phrase):
        return phrase
    return reflexive_span(text, phrase)


def _shown_by_tutor(text: str, phrase: str) -> bool:
    if _used_span(text, phrase):
        return True
    # A pronoun can interrupt the model's example. Be more conservative for
    # exposure than for positive evidence of an independent learner utterance.
    reduced = re.sub(r"\b(se|si)\s+(?:ho|ji|je|to|tě|mě|nás|vás)\s+", r"\1 ", text, flags=re.I)
    return reduced != text and reflexive_span(reduced, phrase) is not None


def _short_answer(text: str, phrase: str, question: str) -> bool:
    # A two-word answer needs an independent question licensing the preposition.
    if _normalized(text).rstrip(".!") != _normalized(phrase) or len(phrase.split()) < 2:
        return False
    prep = phrase.casefold().split()[0]
    if prep not in {"s", "se", "pro", "bez", "od", "u", "na", "o", "do", "k"}:
        return False
    return bool(re.search(
        rf"\b{prep} (?:kým|čím|koho|čeho|co|kom|čem|komu|čemu)\b[^.!?]*\?", question, re.I,
    ))


@dataclass(frozen=True)
class _Correction:
    edit: Correction
    index: int
    source: Message
    original: str
    corrected: str
    key: tuple[str, str]


async def _voice_evidence(
    session: AsyncSession,
    pairs: list[tuple[Message, Message]],
) -> dict[int, dict]:
    sources = {source.id: source for source, _ in pairs}
    jobs = (
        await session.execute(
            select(VoiceJob)
            .where(VoiceJob.source_message_id.in_(sources))
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return {
        job.source_message_id: (
            voice_evidence(sources[job.source_message_id].text, job)
            if job.telegram_user_id
            == job.telegram_chat_id
            == sources[job.source_message_id].telegram_chat_id
            and job.telegram_message_id == sources[job.source_message_id].telegram_message_id
            else {"aligned": False, "uncertain_spans": []}
        )
        for job in jobs
    }


async def _corrections(
    session: AsyncSession,
    pairs: list[tuple[Message, Message]],
) -> tuple[list[_Correction], dict[int, dict], list[MessageCorrection]]:
    if not pairs:
        return [], {}, []
    by_id = {source.id: (index, source, reply) for index, (source, reply) in enumerate(pairs)}
    voice = await _voice_evidence(session, pairs)
    rows = (
        (
            await session.execute(
                select(MessageCorrection)
                .where(
                    MessageCorrection.message_id.in_(by_id),
                    MessageCorrection.kind == "error",
                )
                .order_by(MessageCorrection.id)
            )
        )
        .scalars()
        .all()
    )
    result = []
    for row in rows:
        index, source, reply = by_id[row.message_id]
        if (
            (
                source.id in voice
                and not clear_voice_edit(source.text, row.original, row.corrected, voice[source.id])
            )
            or source.feedback_status != "evaluated"
            or reply.feedback_status != "evaluated"
            or not row.original.strip()
            or not row.corrected.strip()
            or invalid_change(source.text, row.original, row.corrected)
            or _unaccented(row.original) == _unaccented(row.corrected)
            # Punctuation alone cannot be practised by speaking.
            or re.findall(r"\w+", _normalized(row.original)) == re.findall(
                r"\w+", _normalized(row.corrected)
            )
            or not _contains(source.text, row.original)
            or not _clean_learner_text(source.text)
            or _copied_from_tutor(source.text, row.original, pairs[:index])
        ):
            continue
        checked = saved_correction(source.text, row, reply.feedback_language or "ru")
        original, corrected = _compact_correction(checked.original, checked.corrected)
        if source.text.count(original) > 1 and source.text.count(checked.original) == 1:
            original, corrected = checked.original, checked.corrected
        if corrected.casefold() in {"se", "si"}:
            expanded = _particle_context(source.text, original, corrected)
            if not expanded:
                continue
            original, corrected = expanded
            if source.id in voice and not clear_voice_fragment(
                source.text, original, voice[source.id],
            ):
                continue
        if max(len(original), len(corrected)) > 160:
            continue
        result.append(
            _Correction(
                checked,
                index,
                source,
                original,
                corrected,
                _correction_key(original, corrected),
            )
        )
    return result, voice, rows


def _evidence(
    pairs: list[tuple[Message, Message]],
    corrections: list[_Correction],
    voice: dict[int, dict],
    *,
    reuse_ids: set[int],
    error_rows: list[MessageCorrection],
) -> list[tuple[RepeatedPhrase, _Correction]]:
    if len(pairs) < 3:
        return []
    result, seen, reused = [], set(), set()
    # Prefer the nearest valid correction, then the shorter nested span at that source.
    candidates = sorted(corrections, key=lambda item: (-item.index, len(item.corrected)))
    for correction in candidates:
        phrase, source, index = correction.corrected, correction.source, correction.index
        if (
            correction.key in seen
            or len(phrase) > 64
            or not _PHRASE.fullmatch(phrase)
            or _contains(source.text.replace(correction.original, " ", 1), phrase)
        ):
            continue
        for later_index in range(index + 2, len(pairs)):
            later, later_reply = pairs[later_index]
            used = _used_span(later.text, phrase)
            if not used or _contains(later.text, correction.original):
                continue
            corrected_input = source.text.replace(correction.original, phrase, 1)
            if _normalized(later.text).rstrip(".!?") == _normalized(corrected_input).rstrip(".!?"):
                continue
            if (
                later.id not in reuse_ids
                or later.id in reused
                or (
                    later.id in voice
                    and not clear_voice_fragment(
                        later.text,
                        used,
                        voice[later.id],
                        exact=False,
                    )
                )
                or later.feedback_status != "evaluated"
                or later_reply.feedback_status != "evaluated"
                or (len(later.text.split()) < 4
                    and not _short_answer(later.text, used, pairs[later_index - 1][1].text))
                or _normalized(later.text) == _normalized(source.text)
                or not _clean_learner_text(later.text)
                or _copied_from_tutor(later.text, used, pairs[:later_index])
                or any(_shown_by_tutor(reply.text, phrase) for _, reply in pairs[index:later_index])
                or any(
                    item.message_id == later.id and (
                        _contains(item.original, used) or _contains(used, item.original)
                    )
                    for item in error_rows
                )
            ):
                continue
            result.append(
                (
                    RepeatedPhrase(
                        phrase=used,
                        correction_message_id=source.id,
                        reuse_message_id=later.id,
                    ),
                    correction,
                )
            )
            seen.add(correction.key)
            reused.add(later.id)
            break
        if len(result) == 3:
            break
    return result


def _review_focus(
    corrections: list[_Correction],
    current_ids: set[int],
    reuse_indices: dict[tuple[str, str], int],
) -> list[ReviewFocus]:
    groups: dict[tuple[str, str], list[_Correction]] = {}
    for correction in corrections:
        groups.setdefault(correction.key, []).append(correction)
    current_groups = [
        items for items in groups.values() if any(item.source.id in current_ids for item in items)
    ]
    current_groups.sort(
        key=lambda items: (
            reuse_indices.get(items[0].key, -1) > max(item.index for item in items),
            -len({item.source.id for item in items}),
            -max(item.index for item in items),
        )
    )
    result = []
    for items in current_groups[:2]:
        current = [item for item in items if item.source.id in current_ids]
        best = min(current, key=lambda item: (-item.index, len(item.corrected)))
        ids = sorted({item.source.id for item in items})
        result.append(
            ReviewFocus(
                original=best.original,
                corrected=best.corrected,
                explanation=best.edit.explanation_ru[:400],
                occurrences=len(ids),
                source_ids=ids,
                used_later=reuse_indices.get(best.key, -1) > max(item.index for item in items),
            )
        )
    return result


def _practice_points(
    corrections: list[_Correction],
    current_ids: set[int],
) -> list[PracticePoint]:
    result, seen = [], set()
    for item in reversed(corrections):
        if item.source.id not in current_ids:
            continue
        original, corrected = item.edit.original, item.edit.corrected
        if max(len(original), len(corrected)) > 160 or corrected.casefold() in {"se", "si"}:
            original, corrected = item.original, item.corrected
        if _normalized(corrected) in seen:
            continue
        result.append(
            PracticePoint(
                original=original,
                corrected=corrected,
                explanation=item.edit.explanation_ru[:400],
                source_message_id=item.source.id,
            )
        )
        seen.add(_normalized(corrected))
        if len(result) == 3:
            break
    return result


async def _summary(
    session: AsyncSession,
    pairs: list[tuple[Message, Message]],
    *,
    evidence_pairs: list[tuple[Message, Message]] | None = None,
) -> PracticeSummary:
    if not pairs:
        return PracticeSummary()
    history = evidence_pairs if evidence_pairs is not None else pairs
    current_ids = {source.id for source, _ in pairs}
    corrections, voice, error_rows = await _corrections(session, history)
    points = _practice_points(corrections, current_ids)
    language = (
        await session.execute(
            select(User.interface_language).where(
                User.telegram_user_id == pairs[-1][0].telegram_chat_id
            )
        )
    ).scalar_one_or_none()
    if points:
        next_step = {
            "en": "Try correcting a sentence in a new situation.",
            "uk": "Спробуй виправити фразу в новій ситуації.",
            "ru": "Попробуй исправить фразу в новой ситуации.",
        }.get(language, "Попробуй исправить фразу в новой ситуации.")
    else:
        question = _question(pairs[-1][1].text)
        if question:
            next_step = (
                "Continue the conversation: answer the question"
                if language == "en"
                else "Продовж розмову: дай відповідь на запитання"
                if language in {"uk", "en"}
                else "Продолжи разговор: ответь на вопрос"
            )
            next_step += f" «{question}»"
        else:
            next_step = (
                "Continue this topic: add one detail or ask a follow-up question."
                if language == "en"
                else "Продовж цю тему: додай одну подробицю або постав уточнювальне запитання."
                if language in {"uk", "en"}
                else "Продолжи эту тему: добавь одну подробность или задай уточняющий вопрос."
            )
    evidence = _evidence(history, corrections, voice, reuse_ids=current_ids, error_rows=error_rows)
    repeated = [item for item, _ in evidence]
    indices = {source.id: index for index, (source, _) in enumerate(history)}
    review_focus = _review_focus(
        corrections,
        current_ids,
        {correction.key: indices[item.reuse_message_id] for item, correction in evidence},
    )
    focus = next((item for item in review_focus if not item.used_later), None)
    if focus is None and review_focus:
        focus = review_focus[0]
    if focus is not None:
        form = focus.corrected.lower().strip(" .!?")
        words = form.split()
        if len(words) in {2, 3} and {"se", "si"}.intersection(words):
            action = next((w for w in reversed(words) if w not in {"se", "si"}), "")
            if action.isalpha() and re.search(r"(?:[aáeěiíouý]t|l[aiyo]?)$", action):
                next_step = {
                    "ru": f"Составь фразу со словом «{action}». Проверь короткие слова рядом.",
                    "uk": f"Склади нову фразу зі словом «{action}». Перевір короткі слова поруч.",
                    "en": f"Make a new sentence with “{action}”. Check the short words next to it.",
                }.get(language, next_step)
        elif re.search(r"\b(dvě|dva|tři|čtyři|pět|šest|\d+) (jízdenky|jízdenek)$", form):
            next_step = {
                "ru": "Попроси в кассе столько же билетов в другой город и уточни цену.",
                "uk": "Попроси в касі стільки ж квитків до іншого міста й уточни ціну.",
                "en": "Ask for the same number of tickets to another city and check the price.",
            }.get(language, next_step)
        elif form.endswith(" hodin"):
            next_step = {
                "ru": "Предложи встречу после пяти и уточни, удобно ли это собеседнику.",
                "uk": "Домовся про зустріч. Запропонуй час після п’ятої й уточни, чи це зручно.",
                "en": "Arrange a meeting after five. Suggest a time and ask if it works.",
            }.get(language, next_step)
    count = len(pairs)
    if language == "en":
        participation = f"In this conversation: {count} {'turn' if count == 1 else 'turns'}"
    elif language == "uk":
        noun = (
            "репліка"
            if count % 10 == 1 and count % 100 != 11
            else (
                "репліки"
                if count % 10 in {2, 3, 4} and count % 100 not in {12, 13, 14}
                else "реплік"
            )
        )
        participation = f"У розмові: {count} {noun}"
    else:
        noun = (
            "реплика"
            if count % 10 == 1 and count % 100 != 11
            else (
                "реплики"
                if count % 10 in {2, 3, 4} and count % 100 not in {12, 13, 14}
                else "реплик"
            )
        )
        participation = f"В разговоре: {count} {noun}"
    observations = [
        ProgressObservation(
            kind="participation",
            text=participation,
            source_ids=[source.id for source, _ in pairs],
        )
    ]
    by_id = {source.id: source for source, _ in history}
    for item, correction in evidence:
        text = (
            f"After the correction, the expression ‘{item.phrase}’ appeared in a new message"
            if language == "en"
            else f"Після виправлення вираз «{item.phrase}» з’явився в новій репліці"
            if language == "uk"
            else f"После исправления выражение «{item.phrase}» появилось в новой реплике"
        )
        observations.append(
            ProgressObservation(
                kind="reuse",
                text=text,
                original=correction.original,
                corrected=correction.corrected,
                before=" ".join(by_id[item.correction_message_id].text.split()),
                after=" ".join(by_id[item.reuse_message_id].text.split()),
                source_ids=[item.correction_message_id, item.reuse_message_id],
            )
        )
    return PracticeSummary(
        exchange_count=len(pairs),
        started_at=_utc(pairs[0][0].created_at),
        source_message_ids=[source.id for source, _ in pairs],
        repeated_phrases=repeated,
        review_focus=review_focus,
        progress_observations=observations,
        resume_reply=" ".join(pairs[-1][1].text.split()),
        resume_question=_question(pairs[-1][1].text),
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
    if saved.reset_after_id != conversation.history_reset_after_id or not saved.source_message_ids:
        return PracticeSummary()
    selected = [pair for pair in pairs if pair[0].id in saved.source_message_ids]
    if [pair[0].id for pair in selected] != saved.source_message_ids:
        selected = await _turns(session, conversation, source_ids=saved.source_message_ids)
        if [pair[0].id for pair in selected] != saved.source_message_ids:
            return PracticeSummary()
    # Validate persisted proof again: changed ASR/feedback must not retain old achievements.
    history = await _turns(session, conversation)
    result = await _summary(
        session,
        selected,
        evidence_pairs=[pair for pair in history if pair[0].id <= selected[-1][0].id],
    )
    result = _with_resume(result, await _resume_context(session, conversation))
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
        return _with_resume(PracticeSummary(), await _resume_context(session, conversation))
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
    result = await _summary(session, current, evidence_pairs=pairs)
    return _with_resume(result, await _resume_context(session, conversation))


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
    return await _resume_context(session, conversation) if conversation else PracticeResume()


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
