"""Manual pilot access; no provider calls and no trial activation."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence import access
from czech_tutor.persistence.models.access import AccessRequest
from czech_tutor.persistence.users import upsert_user


class AccessService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        allowed_user_ids: frozenset[int],
        admin_user_ids: frozenset[int],
        max_users: int = 15,
        max_trials: int = 15,
    ):
        self.session_factory = session_factory
        self.allowed_user_ids = allowed_user_ids
        self.admin_user_ids = admin_user_ids
        self.max_users = max_users
        self.max_trials = max_trials

    async def is_allowed(self, user_id: int) -> bool:
        if user_id in self.allowed_user_ids or user_id in self.admin_user_ids:
            return True
        async with self.session_factory.begin() as session:
            row = await access.get_access(session, user_id)
            return row is not None and row.status == "approved"

    async def request(self, user_id: int, username: str | None, *, language: str = "ru") -> str:
        status = await self.register_request(user_id, username, language=language)
        return "pending" if status == "created" else status

    async def register_request(
        self, user_id: int, username: str | None, *, language: str = "ru",
        update_language: bool = False,
    ) -> str:
        if user_id in self.allowed_user_ids or user_id in self.admin_user_ids:
            return "approved"
        async with self.session_factory.begin() as session:
            user = await upsert_user(session, user_id, username, initial_language=language)
            if update_language:
                user.interface_language = language
            inserted = await session.execute(
                insert(AccessRequest)
                .values(user_id=user_id)
                .on_conflict_do_nothing(index_elements=["user_id"])
                .returning(AccessRequest.user_id)
            )
            if inserted.scalar_one_or_none() is not None:
                return "created"
            return (await access.get_access(session, user_id)).status

    async def approve(self, admin_id: int, target: int) -> str:
        status = await self.review_request(admin_id, target, allow_readmission=True)
        return "approved" if status == "already_approved" else status

    async def review_request(
        self, admin_id: int, target: int, *, allow_readmission: bool = False
    ) -> str:
        if admin_id not in self.admin_user_ids:
            return "forbidden"
        async with self.session_factory.begin() as session:
            return await self.review_in_session(
                session, target, allow_readmission=allow_readmission
            )

    async def review_in_session(
        self,
        session: AsyncSession,
        target: int,
        *,
        allow_readmission: bool = False,
    ) -> str:
        """Transaction-local admission; caller must authorize the actor before calling."""
        if target in self.allowed_user_ids or target in self.admin_user_ids:
            return "trusted"
        await access.lock_admissions(session)
        row = await access.get_access(session, target)
        if row is None:
            return "not_found"
        if row.status == "approved":
            return "already_approved"
        if row.status == "revoked" and not allow_readmission:
            return "revoked"
        trusted = set(self.allowed_user_ids) - set(self.admin_user_ids)
        admitted = await access.admitted_ids(session)
        if (
            target not in admitted
            and len((admitted | trusted) - set(self.admin_user_ids)) >= self.max_users
        ):
            return "user_capacity"
        active = (await access.approved_ids(session) | trusted) - set(self.admin_user_ids)
        now = datetime.now(ZoneInfo("Europe/Prague"))
        if (
            await access.active_trial_count(
                session,
                (admitted | trusted | {target}) - set(self.admin_user_ids),
                now,
                active | {target},
            )
            > self.max_trials
        ):
            return "trial_capacity"
        row.status = "approved"
        row.admitted_at = row.admitted_at or now
        return "approved"

    async def revoke(self, admin_id: int, target: int) -> str:
        if admin_id not in self.admin_user_ids:
            return "forbidden"
        async with self.session_factory.begin() as session:
            return await self.revoke_in_session(session, target)

    async def revoke_in_session(self, session: AsyncSession, target: int) -> str:
        """Transaction-local revocation; caller must authorize the actor before calling."""
        if target in self.allowed_user_ids or target in self.admin_user_ids:
            return "trusted"
        await access.lock_admissions(session)
        row = await access.get_access(session, target)
        if row is None:
            return "not_found"
        row.status = "revoked"
        return "revoked"

    async def list_requests(self, admin_id: int) -> list[tuple[int, str, str | None]]:
        if admin_id not in self.admin_user_ids:
            return []
        async with self.session_factory.begin() as session:
            return await access.request_rows(session)

    async def make_delete_confirmation(self, user_id: int) -> str | None:
        from datetime import timedelta
        from secrets import token_hex

        from czech_tutor.persistence.models.access import DeleteConfirmation
        from czech_tutor.persistence.users import get_user

        token = token_hex(12)
        expires_at = datetime.now(ZoneInfo("Europe/Prague")).astimezone(UTC) + timedelta(minutes=10)
        async with self.session_factory.begin() as session:
            if await get_user(session, user_id) is None:
                return None
            await session.execute(
                insert(DeleteConfirmation)
                .values(user_id=user_id, token=token, expires_at=expires_at)
                .on_conflict_do_update(
                    index_elements=["user_id"], set_={"token": token, "expires_at": expires_at}
                )
            )
        return token

    async def delete_history(self, user_id: int, token: str) -> str:
        async with self.session_factory.begin() as session:
            return await access.erase_history(
                session, user_id, datetime.now(ZoneInfo("Europe/Prague")), token
            )
