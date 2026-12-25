"""Bounded, content-free projections for the owner's beta control room."""

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import String, and_, case, cast, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import (
    AccessRequest,
    BetaIncident,
    BetaParticipantNote,
    BetaReportReview,
    BetaTrackingState,
    Conversation,
    GeneralFeedback,
    LearnerReport,
    Message,
    MessageCorrection,
    ProductEvent,
    ReplyAudio,
    UsageAccount,
    UsageOperation,
    User,
    VoiceJob,
)

if TYPE_CHECKING:
    from czech_tutor.tutor.access_service import AccessService
    from czech_tutor.tutor.usage_policy import UsageSnapshot
    from czech_tutor.tutor.usage_service import UsageGuard


PRAGUE = ZoneInfo("Europe/Prague")
PARTICIPANT_LIMIT = 200
FEED_LIMIT = 100
COUNTERS = (
    "incoming_text",
    "incoming_voice",
    "incoming_messages",
    "assistant_replies",
    "speech_generated",
    "speech_delivered",
    "feedback_opened",
    "answer_tab_opened",
    "feedback_tab_opened",
    "hint_opened",
    "practice_finished",
    "summary_opened",
    "summary_details_opened",
    "translation_requested",
    "reminder_opened",
)
EVENT_COUNTERS = {
    name: name
    for name in COUNTERS
    if name
    not in (
        "incoming_text",
        "incoming_voice",
        "incoming_messages",
        "assistant_replies",
        "speech_generated",
        "speech_delivered",
        "feedback_opened",
        "feedback_tab_opened",
    )
} | {"text_received": "incoming_text", "voice_received": "incoming_voice"}


class TrackingUnavailable(Exception):
    """The additive CRM migration has not been installed."""


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value).isoformat()


def period_start(now: datetime, days: int) -> datetime:
    day = now.astimezone(PRAGUE).date() - timedelta(days=days - 1)
    return datetime.combine(day, time.min, PRAGUE).astimezone(UTC)


def empty_stats() -> dict[str, int]:
    return dict.fromkeys(COUNTERS, 0)


def eligible(column, excluded):
    return and_(column > 0, column.not_in(excluded))


def report_snapshot(report: LearnerReport, review: BetaReportReview | None = None) -> dict:
    return {
        "id": report.id,
        "user_id": report.user_id,
        "reply_id": report.reply_id,
        "kind": report.kind,
        "origin_view": getattr(report, "origin_view", None),
        "comment": report.comment,
        "created_at": iso(report.created_at),
        "status": review.status if review else "new",
        "review_note": review.note if review else "",
        "version": review.version if review else 0,
        "updated_at": iso(review.updated_at) if review else None,
    }


def feedback_error_reply_exists(user_id, reply_id):
    """Strict error-tab eligibility as SQL metadata only, for intake and old-row projection."""
    reply, source = aliased(Message), aliased(Message)
    has_error = (
        select(MessageCorrection.id)
        .where(
            MessageCorrection.message_id == source.id,
            MessageCorrection.kind == "error",
        )
        .exists()
    )
    return (
        select(reply.id)
        .select_from(reply)
        .join(
            Conversation,
            Conversation.id == reply.conversation_id,
        )
        .join(
            source,
            and_(
                source.id == reply.reply_to_message_id,
                source.conversation_id == reply.conversation_id,
            ),
        )
        .where(
            Conversation.telegram_user_id == user_id,
            reply.id == reply_id,
            reply.role == "assistant",
            reply.telegram_chat_id == user_id,
            reply.telegram_message_id > 0,
            reply.feedback_status == "evaluated",
            source.role == "user",
            source.telegram_chat_id == user_id,
            source.telegram_message_id > 0,
            source.text != "",
            ~func.ltrim(source.text).like("/%"),
            source.feedback_status != "superseded",
            has_error,
        )
        .exists()
    )


def real_input(source):
    return and_(
        source.role == "user",
        source.telegram_chat_id == Conversation.telegram_user_id,
        source.telegram_message_id > 0,
        source.feedback_status != "superseded",
        ~func.ltrim(source.text).like("/%"),
    )


def practice_query(*, delivered=True):
    source, reply = aliased(Message), aliased(Message)
    query = (
        select(
            Conversation.telegram_user_id.label("user_id"),
            source.created_at.label("input_at"),
            reply.created_at.label("reply_at"),
            reply.id.label("reply_id"),
        )
        .select_from(source)
        .join(Conversation, Conversation.id == source.conversation_id)
        .join(
            reply,
            and_(
                reply.reply_to_message_id == source.id,
                reply.conversation_id == source.conversation_id,
            ),
        )
        .where(
            real_input(source),
            source.generation_status == "completed",
            reply.role == "assistant",
            reply.feedback_status != "superseded",
        )
    )
    if delivered:
        query = query.where(
            reply.telegram_chat_id == Conversation.telegram_user_id, reply.telegram_message_id > 0
        )
    return query.subquery()


def voice_source():
    return (
        select(VoiceJob.id)
        .where(
            or_(
                VoiceJob.source_message_id == Message.id,
                and_(
                    VoiceJob.telegram_chat_id == Message.telegram_chat_id,
                    VoiceJob.telegram_message_id == Message.telegram_message_id,
                ),
            )
        )
        .exists()
    )


def missing_inputs(ids: list[int], start: datetime, now: datetime):
    """Count stored receipts missing from telemetry, never the contents of a lesson."""
    def untracked(uid, mid):
        key = literal("tg:") + cast(uid, String) + ":" + cast(mid, String)
        # Match across day boundaries. A receipt can predate persistence by several seconds.
        return ~select(ProductEvent.id).where(
            ProductEvent.user_id == uid,
            ProductEvent.name.in_(("voice_received", "text_received")),
            ProductEvent.key == key,
        ).exists()

    voice = select(
        VoiceJob.telegram_user_id.label("uid"),
        VoiceJob.telegram_message_id.label("mid"),
        literal("incoming_voice").label("kind"),
    ).where(
        VoiceJob.telegram_user_id.in_(ids),
        VoiceJob.telegram_chat_id == VoiceJob.telegram_user_id,
        VoiceJob.telegram_message_id > 0,
        VoiceJob.created_at.between(start, now),
        untracked(VoiceJob.telegram_user_id, VoiceJob.telegram_message_id),
    )
    text = select(
        Conversation.telegram_user_id.label("uid"),
        Message.telegram_message_id.label("mid"),
        literal("incoming_text").label("kind"),
    ).select_from(Message).join(Conversation).where(
        Conversation.telegram_user_id.in_(ids),
        Message.created_at.between(start, now),
        real_input(Message),
        ~voice_source(),
        untracked(Conversation.telegram_user_id, Message.telegram_message_id),
    )
    missing = voice.union(text).subquery()
    return select(missing.c.uid, missing.c.kind, func.count()).group_by(
        missing.c.uid, missing.c.kind
    )


async def stats_for(
    session: AsyncSession,
    user_ids: list[int],
    start: datetime | None,
    now: datetime,
    *,
    lifetime: bool = False,
    admin_ids: frozenset[int] = frozenset(),
) -> dict[int, dict[str, int]]:
    stats = {user_id: empty_stats() for user_id in user_ids}
    if not user_ids:
        return stats
    event_filter = [ProductEvent.user_id.in_(user_ids), ProductEvent.created_at <= now]
    if start is not None:
        event_filter.append(ProductEvent.created_at >= start)
    rows = (
        await session.execute(
            select(
                ProductEvent.user_id,
                ProductEvent.name,
                func.count(),
            )
            .where(*event_filter)
            .group_by(ProductEvent.user_id, ProductEvent.name)
        )
    ).all()
    for user_id, name, count in rows:
        if name in EVENT_COUNTERS:
            stats[user_id][EVENT_COUNTERS[name]] = count
    # Legacy feedback_opened mixed the answer page with error feedback. Only a genuine
    # visible error tab qualifies, including when projecting pre-existing event rows.
    error_opens = (
        await session.execute(
            select(
                ProductEvent.user_id,
                func.count(),
            )
            .where(
                *event_filter,
                ProductEvent.name == "feedback_tab_opened",
                feedback_error_reply_exists(ProductEvent.user_id, ProductEvent.reply_id),
            )
            .group_by(ProductEvent.user_id)
        )
    ).all()
    for user_id, count in error_opens:
        stats[user_id]["feedback_opened"] = count
        stats[user_id]["feedback_tab_opened"] = count
    practice = practice_query()
    conditions = [
        practice.c.user_id.in_(user_ids),
        practice.c.input_at <= now,
        practice.c.reply_at <= now,
    ]
    if start is not None:
        conditions.append(practice.c.input_at >= start)
    for user_id, count in (
        await session.execute(
            select(
                practice.c.user_id,
                func.count(),
            )
            .where(*conditions)
            .group_by(practice.c.user_id)
        )
    ).all():
        stats[user_id]["assistant_replies"] = count
    saved_replies = practice_query(delivered=False)
    audio_filter = [
        saved_replies.c.user_id.in_(user_ids),
        ReplyAudio.created_at <= now,
        saved_replies.c.input_at <= now,
        saved_replies.c.reply_at <= now,
    ]
    if start is not None:
        audio_filter.append(ReplyAudio.created_at >= start)
    for user_id, generated, delivered in (
        await session.execute(
            select(
                saved_replies.c.user_id,
                func.count().filter(ReplyAudio.status.in_(("ready", "delivered"))),
                func.count().filter(
                    ReplyAudio.status == "delivered",
                    ReplyAudio.telegram_chat_id == saved_replies.c.user_id,
                    ReplyAudio.telegram_message_id > 0,
                ),
            )
            .select_from(ReplyAudio)
            .join(saved_replies, saved_replies.c.reply_id == ReplyAudio.reply_id)
            .where(*audio_filter)
            .group_by(saved_replies.c.user_id)
        )
    ).all():
        stats[user_id]["speech_generated"], stats[user_id]["speech_delivered"] = (
            generated,
            delivered,
        )
    if lifetime:
        # Revisions/voice transcripts share one real Telegram identity, not extra typed inputs.
        typed = (
            select(
                Conversation.telegram_user_id.label("user_id"),
                Message.telegram_chat_id,
                Message.telegram_message_id,
            )
            .select_from(Message)
            .join(Conversation)
            .where(
                Conversation.telegram_user_id.in_(user_ids),
                real_input(Message),
                ~voice_source(),
                Message.created_at <= now,
            )
            .distinct()
            .subquery()
        )
        for user_id, count in (
            await session.execute(select(typed.c.user_id, func.count()).group_by(typed.c.user_id))
        ).all():
            stats[user_id]["incoming_text"] = count
        for user_id, count in (
            await session.execute(
                select(
                    VoiceJob.telegram_user_id,
                    func.count(),
                )
                .where(
                    VoiceJob.telegram_user_id.in_(user_ids),
                    VoiceJob.telegram_chat_id == VoiceJob.telegram_user_id,
                    VoiceJob.telegram_message_id > 0,
                    VoiceJob.created_at <= now,
                )
                .group_by(VoiceJob.telegram_user_id)
            )
        ).all():
            stats[user_id]["incoming_voice"] = count
    elif start is not None and (admins := sorted(admin_ids.intersection(user_ids))):
        for uid, kind, count in (await session.execute(missing_inputs(admins, start, now))).all():
            stats[uid][kind] += count
    for item in stats.values():
        item["incoming_messages"] = item["incoming_text"] + item["incoming_voice"]
    return stats


async def participants(
    session: AsyncSession,
    access_service: "AccessService",
    excluded: set[int],
    start: datetime,
    now: datetime,
    *,
    user_id: int | None = None,
    offset: int = 0,
) -> tuple[list[dict], bool]:
    conditions = [eligible(User.telegram_user_id, excluded)]
    if user_id is not None:
        conditions.append(User.telegram_user_id == user_id)
    admins = set(access_service.admin_user_ids) - excluded
    trusted = (set(access_service.allowed_user_ids) | admins) - excluded
    # Metadata columns only: do not fetch processing tokens or any lesson/audio objects.
    statement = (
        select(
            User.telegram_user_id,
            User.username,
            User.language_level,
            User.interface_language,
            User.response_mode,
            AccessRequest.status,
            AccessRequest.requested_at,
            AccessRequest.admitted_at,
            UsageAccount.trial_started_at,
            BetaParticipantNote.text,
            BetaParticipantNote.version,
            BetaParticipantNote.updated_at,
        )
        .select_from(User)
        .outerjoin(AccessRequest, AccessRequest.user_id == User.telegram_user_id)
        .outerjoin(UsageAccount, UsageAccount.user_id == User.telegram_user_id)
        .outerjoin(BetaParticipantNote, BetaParticipantNote.user_id == User.telegram_user_id)
        .where(*conditions)
        .order_by(
            case(
                (
                    or_(
                        AccessRequest.admitted_at.is_not(None),
                        User.telegram_user_id.in_(trusted),
                    ),
                    0,
                ),
                else_=1,
            ),
            AccessRequest.requested_at.nulls_last(),
            User.telegram_user_id,
        )
        .offset(offset).limit(PARTICIPANT_LIMIT + 1)
    )
    rows = (await session.execute(statement)).all()
    truncated = len(rows) > PARTICIPANT_LIMIT
    rows = rows[:PARTICIPANT_LIMIT]
    ids = [row[0] for row in rows]
    counters = await stats_for(session, ids, start, now, admin_ids=frozenset(admins))
    practice = practice_query()
    last = (
        dict(
            (
                await session.execute(
                    select(
                        practice.c.user_id,
                        func.max(practice.c.input_at),
                    )
                    .where(practice.c.user_id.in_(ids), practice.c.input_at <= now)
                    .group_by(practice.c.user_id)
                )
            ).all()
        )
        if ids
        else {}
    )
    result = []
    for row in rows:
        (
            uid,
            username,
            level,
            language,
            mode,
            status,
            requested,
            admitted,
            trial,
            note,
            version,
            updated,
        ) = row
        result.append(
            {
                "id": uid,
                "username": username,
                "language_level": level,
                "interface_language": language,
                "response_mode": mode,
                "is_admin": uid in admins,
                "access_status": "trusted" if uid in trusted else (status or "pending"),
                "requested_at": iso(requested),
                "admitted_at": iso(admitted),
                "trial_started_at": iso(trial),
                "last_activity_at": iso(last.get(uid)),
                "stats": counters[uid],
                "note": {"text": note or "", "version": version or 0, "updated_at": iso(updated)},
            }
        )
    return result, truncated


async def feeds(
    session: AsyncSession,
    excluded: set[int],
    start: datetime,
    now: datetime,
    *,
    user_id: int | None = None,
) -> dict:
    reports_filter = [eligible(LearnerReport.user_id, excluded)]
    feedback_filter = [eligible(GeneralFeedback.user_id, excluded)]
    incident_filter = [
        or_(BetaIncident.user_id.is_(None), eligible(BetaIncident.user_id, excluded)),
        BetaIncident.created_at >= start,
        BetaIncident.created_at <= now,
    ]
    if user_id is not None:
        reports_filter.append(LearnerReport.user_id == user_id)
        feedback_filter.append(GeneralFeedback.user_id == user_id)
        incident_filter.append(BetaIncident.user_id == user_id)
    report_rows = (
        await session.execute(
            select(LearnerReport, BetaReportReview)
            .outerjoin(
                BetaReportReview,
                BetaReportReview.report_id == LearnerReport.id,
            )
            .where(*reports_filter)
            .order_by(LearnerReport.created_at.desc(), LearnerReport.id.desc())
            .limit(FEED_LIMIT + 1)
        )
    ).all()
    feedback_rows = (
        await session.execute(
            select(
                GeneralFeedback.id,
                GeneralFeedback.user_id,
                GeneralFeedback.value,
                GeneralFeedback.comment,
                GeneralFeedback.created_at,
            )
            .where(*feedback_filter)
            .order_by(GeneralFeedback.created_at.desc(), GeneralFeedback.id.desc())
            .limit(FEED_LIMIT + 1)
        )
    ).all()
    incidents = (
        (
            await session.execute(
                select(BetaIncident)
                .where(*incident_filter)
                .order_by(BetaIncident.created_at.desc(), BetaIncident.id.desc())
                .limit(FEED_LIMIT + 1)
            )
        )
        .scalars()
        .all()
    )
    return {
        "reports": [report_snapshot(report, review) for report, review in report_rows[:FEED_LIMIT]],
        "reports_truncated": len(report_rows) > FEED_LIMIT,
        "feedback": [
            dict(
                id=row.id,
                user_id=row.user_id,
                value=row.value,
                comment=row.comment,
                created_at=iso(row.created_at),
            )
            for row in feedback_rows[:FEED_LIMIT]
        ],
        "feedback_truncated": len(feedback_rows) > FEED_LIMIT,
        "incidents": [
            {
                name: getattr(row, name)
                for name in (
                    "id",
                    "user_id",
                    "category",
                    "code",
                    "severity",
                    "outcome",
                    "reply_id",
                    "job_id",
                    "telegram_message_id",
                )
            }
            | {"created_at": iso(row.created_at)}
            for row in incidents[:FEED_LIMIT]
        ],
        "incidents_truncated": len(incidents) > FEED_LIMIT,
    }


async def overview(
    session: AsyncSession,
    access_service: "AccessService",
    excluded: set[int],
    start: datetime,
    now: datetime,
) -> dict:
    seat_excluded = excluded | set(access_service.admin_user_ids)
    trusted = set(access_service.allowed_user_ids) - seat_excluded
    admitted = select(AccessRequest.user_id).where(
        eligible(AccessRequest.user_id, seat_excluded),
        AccessRequest.admitted_at.is_not(None),
    )
    # Count before any presentation limits. Trusted IDs need not have opened the bot yet.
    occupied = (
        await session.execute(select(func.count()).select_from(admitted.subquery()))
    ).scalar_one()
    already_trusted = (
        await session.execute(
            select(func.count()).select_from(
                admitted.where(AccessRequest.user_id.in_(trusted)).subquery()
            )
        )
    ).scalar_one()
    approved = (
        await session.execute(
            select(func.count())
            .select_from(AccessRequest)
            .where(
                eligible(AccessRequest.user_id, seat_excluded),
                AccessRequest.status == "approved",
            )
        )
    ).scalar_one()
    pending = (
        await session.execute(
            select(func.count())
            .select_from(AccessRequest)
            .where(
                eligible(AccessRequest.user_id, seat_excluded),
                AccessRequest.status == "pending",
                AccessRequest.user_id.not_in(trusted),
            )
        )
    ).scalar_one()
    practice = practice_query()
    active = (
        await session.execute(
            select(func.count(func.distinct(practice.c.user_id))).where(
                eligible(practice.c.user_id, excluded),
                practice.c.input_at >= start,
                practice.c.input_at <= now,
            )
        )
    ).scalar_one()
    open_reports = (
        await session.execute(
            select(func.count())
            .select_from(LearnerReport)
            .outerjoin(
                BetaReportReview,
                BetaReportReview.report_id == LearnerReport.id,
            )
            .where(
                eligible(LearnerReport.user_id, seat_excluded),
                or_(
                    BetaReportReview.status.is_(None),
                    BetaReportReview.status != "done",
                ),
            )
        )
    ).scalar_one()
    return {
        "capacity": access_service.max_users,
        "occupied": occupied + len(trusted) - already_trusted,
        "approved": approved,
        "pending": pending,
        "active_users": active,
        "open_reports": open_reports,
    }


async def costs(
    session: AsyncSession,
    guard: "UsageGuard",
    snapshot: "UsageSnapshot",
    now: datetime,
) -> dict:
    day = now.astimezone(PRAGUE).date()
    month = day.strftime("%Y-%m")
    known = func.coalesce(func.sum(UsageOperation.actual_micro), 0)
    unresolved = func.coalesce(
        func.sum(UsageOperation.reserve_micro).filter(
            UsageOperation.actual_micro.is_(None), UsageOperation.state != "cancelled"
        ),
        0,
    )
    daily = (
        await session.execute(select(known, unresolved).where(UsageOperation.budget_day == day))
    ).one()
    monthly = (
        await session.execute(select(known, unresolved).where(UsageOperation.budget_month == month))
    ).one()
    resource_rows = (
        await session.execute(
            select(UsageOperation.resource, known, unresolved)
            .where(UsageOperation.budget_month == month)
            .group_by(UsageOperation.resource)
        )
    ).all()
    return {
        "daily": {
            "limit_micro": guard.policy.daily_budget_micro,
            "remaining_micro": snapshot.daily_budget_remaining_micro,
            "known_actual_micro": daily[0],
            "reserved_micro": daily[1],
        },
        "monthly": {
            "limit_micro": guard.policy.monthly_budget_micro,
            "remaining_micro": snapshot.monthly_budget_remaining_micro,
            "known_actual_micro": monthly[0],
            "reserved_micro": monthly[1],
        },
        "by_resource": [
            {"resource": resource, "known_actual_micro": actual, "reserved_micro": reserved}
            for resource, actual, reserved in resource_rows
        ],
    }


async def tracking_since(session: AsyncSession) -> str:
    tracking = (
        await session.execute(select(BetaTrackingState.started_at).where(BetaTrackingState.id == 1))
    ).scalar_one_or_none()
    if tracking is None:
        raise TrackingUnavailable
    return iso(tracking)


async def timeline(
    session: AsyncSession,
    user_id: int,
    start: datetime,
    now: datetime,
) -> tuple[list[dict], bool]:
    # Events contain identifiers only. No raw vendor errors or lesson data is selected.
    rows = (
        await session.execute(
            select(
                ProductEvent.name,
                ProductEvent.created_at,
                ProductEvent.reply_id,
            )
            .where(
                ProductEvent.user_id == user_id,
                ProductEvent.created_at >= start,
                ProductEvent.created_at <= now,
            )
            .order_by(ProductEvent.created_at.desc(), ProductEvent.id.desc())
            .limit(FEED_LIMIT + 1)
        )
    ).all()
    return (
        [
            {
                "name": row.name,
                "created_at": iso(row.created_at),
                **({"reply_id": row.reply_id} if row.reply_id is not None else {}),
            }
            for row in rows[:FEED_LIMIT]
        ],
        len(rows) > FEED_LIMIT,
    )
