"""Bounded lexical retrieval of original user statements, never inferred facts."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message

MAX_EVIDENCE_CHARS = 3200
MAX_QUOTES = 8
MAX_CANDIDATES = 32
_STOP_WORDS = frozenset('''
co o a i v ve na do je jsem jsi jsme jste jsou mám máš má kde kdy jak kdo mi mě mně
můj moje mé mi to ty se si s z ze už ještě nebo prosím připomeň řekni víš víme
what who where when how the is am are i my me you about please remind tell know
current input message
что как где когда кто я ты он она мы вы мне меня мои мой это ли и в на не
мне напомни скажи знаешь про у об о що як де коли хто мені мене мій та чи
'''.split())
# These are retrieval hints only. Matching one never confirms its text as biography.
_IMPORTANT = (
    'nejsem', 'nepracu', 'nebydl', 'nemám', 'není můj', 'nejsou moje',
    'oprava', 'upřes', 'přestěhov', 've skutečnosti', 'skutečné údaje',
    'jmenuj', 'bydl', 'zkoušk', 'alerg', 'penicil', 'arašíd',
    'не явля', 'не работ', 'не жив', 'не мой', 'не моя', 'я не ',
    'исправ', 'уточн', 'на самом деле', 'меня зовут', 'живу', 'экзамен', 'аллерг',
    'насправді', 'виправ', 'живу', 'іспит', 'алергі',
    'i am not', "i'm not", 'correction', 'actually', 'my name', 'i live', 'allerg',
)
_SEARCH_GROUPS = (
    (('bydl', 'měst', 'city', 'live', 'жив', 'город'),
     ('bydl', 'přestěhov', 'жив', 'город', 'i live')),
    (('zkouš', 'exam', 'экзам', 'іспит'), ('zkouš', 'exam', 'экзам', 'іспит')),
    (('jmén', 'jmenu', 'name', 'зовут', 'имя'), ('jmén', 'jmenu', 'name', 'зовут', 'имя')),
)


@dataclass(frozen=True)
class SourceQuote:
    source_id: int
    text: str
    recorded_at: datetime

    def as_dict(self) -> dict[str, int | str]:
        timestamp = self.recorded_at
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return {"source_id": self.source_id, "text": self.text,
                "recorded_at": timestamp.astimezone(UTC).isoformat()}


def _keywords(query: str) -> list[str]:
    words = re.findall(r'[^\W\d_]+', query.casefold(), flags=re.UNICODE)
    terms = []
    for word in words:
        if word in _STOP_WORDS or len(word) < 3:
            continue
        # A cheap inflection-tolerant prefix, not a linguistic fact extractor.
        term = word[:-2] if len(word) > 5 else word[:-1] if len(word) == 4 else word
        if len(term) >= 3 and term not in terms:
            terms.append(term)
        if len(terms) >= 10:
            break
    for triggers, expansions in _SEARCH_GROUPS:
        if any(any(word.startswith(prefix) for prefix in triggers) for word in words):
            terms.extend(term for term in expansions if term not in terms)
    return terms[:24]


async def find_memory_evidence(
    session: AsyncSession,
    conversation: Conversation,
    before_source_id: int,
    query_text: str,
) -> list[SourceQuote]:
    """Quote eligible older inputs without promoting claims or commands to truth.

    Search the archive in one SELECT, bounded by rows and final serialized size.
    Caller supplies the oldest fresh source ID so no raw pair is duplicated.
    """
    source = aliased(Message)
    reply = aliased(Message)
    terms = _keywords(query_text)
    relevant = or_(*(source.text.ilike('%' + term + '%') for term in terms)) if terms else None
    important = or_(*(source.text.ilike('%' + marker + '%') for marker in _IMPORTANT))
    condition = or_(relevant, important) if relevant is not None else important
    # Relevant older evidence outranks unrelated newer markers. Within a group,
    # favor newer explicit corrections, then emit the selected quotes in order.
    rank = case((relevant, 2), else_=0) if relevant is not None else 0
    rows = (await session.execute(
        select(source.id, source.text, source.created_at)
        .join(reply, reply.reply_to_message_id == source.id)
        .join(Conversation, Conversation.id == source.conversation_id)
        .where(
            Conversation.id == conversation.id,
            Conversation.telegram_user_id == conversation.telegram_user_id,
            source.role == 'user',
            source.generation_status == 'completed',
            source.feedback_status.not_in(('clarification', 'superseded')),
            source.id > Conversation.history_reset_after_id,
            source.id < before_source_id,
            reply.id < before_source_id,
            reply.conversation_id == conversation.id,
            reply.role == 'assistant',
            reply.feedback_status.not_in(('clarification', 'superseded')),
            reply.telegram_chat_id.is_not(None),
            reply.telegram_message_id.is_not(None),
            condition,
        )
        .order_by((rank + case((important, 1), else_=0)).desc(), source.id.desc())
        .limit(MAX_CANDIDATES)
    )).all()
    selected = []
    for source_id, text, recorded_at in rows:
        candidate = [*selected, SourceQuote(source_id, text, recorded_at)]
        payload = [quote.as_dict() for quote in candidate]
        if len(json.dumps(payload, ensure_ascii=False, separators=(',', ':'))) > MAX_EVIDENCE_CHARS:
            continue
        selected = candidate
        if len(selected) == MAX_QUOTES:
            break
    return sorted(selected, key=lambda quote: quote.source_id)
