"""Stable Czech feedback copy and persisted at-most-once notice attempts."""

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models import Conversation, Message
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.schemas import ReplyToSend

_ERROR = (
    "Děkuji! V téhle větě je něco k opravě. Podívejme se na to společně. ✍️",
    "Rozumím ti. V rozboru najdeš opravu, která ti pomůže příště. ✍️",
    "Díky za zprávu! Mám pro tebe krátké vysvětlení k opravě. ✍️",
    "Pojďme se podívat na jednu jazykovou věc v tvé zprávě. ✍️",
)
_ADVICE = (
    "V rozboru najdeš tip, jak to říct přirozeněji. 💡",
    "Mám pro tebe krátký tip k vyjádření. 💡",
)
_EXPLANATION = "Vysvětlení si můžeš přečíst tady. 📖"


def notice_text(answer: ReplyToSend) -> str | None:
    if answer.feedback_status == "not_evaluated":
        return _EXPLANATION if answer.has_note else None
    if answer.feedback_status != "evaluated":
        return None
    turn = answer.reply_id // 2
    if answer.corrections_count:
        return _ERROR[turn % len(_ERROR)]
    if answer.advice_count:
        return _ADVICE[turn % len(_ADVICE)]
    return _EXPLANATION if answer.has_note else None


async def claim_notice(
    session_factory: async_sessionmaker[AsyncSession], user_id: int, reply_id: int
) -> bool:
    try:
        async with session_factory.begin() as session:
            result = await session.execute(
                update(Message)
                .where(
                    Message.id == reply_id,
                    Message.role == "assistant",
                    Message.conversation_id.in_(
                        select(Conversation.id).where(Conversation.telegram_user_id == user_id)
                    ),
                    Message.notice_state == "pending",
                    or_(
                        Message.feedback_status == "evaluated",
                        and_(
                            Message.feedback_status == "not_evaluated",
                            func.length(func.trim(Message.note_ru)) > 0,
                        ),
                    ),
                    Message.telegram_message_id.is_(None),
                )
                .values(notice_state="sending")
                .returning(Message.id)
                .execution_options(synchronize_session=False)
            )
            return result.scalar_one_or_none() is not None
    except SQLAlchemyError:
        raise StorageError("Failed to reserve feedback notice.") from None


async def complete_notice(
    session_factory: async_sessionmaker[AsyncSession], user_id: int, reply_id: int, message_id: int
) -> None:
    try:
        async with session_factory.begin() as session:
            await session.execute(
                update(Message)
                .where(
                    Message.id == reply_id,
                    Message.role == "assistant",
                    Message.conversation_id.in_(
                        select(Conversation.id).where(Conversation.telegram_user_id == user_id)
                    ),
                    Message.notice_state == "sending",
                )
                .values(notice_state="sent", notice_message_id=message_id)
                .execution_options(synchronize_session=False)
            )
    except SQLAlchemyError:
        raise StorageError("Failed to record feedback notice.") from None
