"""Authenticated request scope for the hosted learning API."""

from types import SimpleNamespace
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse

from czech_tutor.learning.content import Problem, require
from czech_tutor.tutor.feedback_service import load_reply_feedback
from czech_tutor.tutor.permissions import MINI_APP_VERSION, NOTICE_VERSION


def error(status, code):
    return JSONResponse(
        {"detail": {"code": code}},
        status_code=status,
        headers={"Cache-Control": "private, no-store"},
    )


async def prepare(request: Request, uid: int):
    from czech_tutor.learning.providers import for_user

    state = request.app.state
    path = request.url.path
    body = {}
    if request.method not in {"GET", "HEAD"} and "/dictate/" not in path:
        try:
            body = await request.json()
        except ValueError:
            raise Problem(422, "invalid_input") from None
        require(isinstance(body, dict))
    if path.endswith("/drafts/resolve") or (
        path.endswith("/cards") and body.get("origin") == "reply"
    ):
        rid = body.get("reply_id")
        require(type(rid) is int and 0 < rid < 2**63)
        async with state.session_factory() as session:
            feedback = await load_reply_feedback(session, rid, uid)
        require(feedback, 404, "not_found")
        request.state.owned_feedback = feedback

    identifier = body.get("request_id") or request.path_params.get("request_id")
    if identifier is not None:
        try:
            identifier = str(UUID(str(identifier)))
        except ValueError:
            raise Problem(422, "invalid_input") from None
    dialogue, tools = for_user(state, uid, request_id=identifier)
    request.state.learning = SimpleNamespace(
        dialogue=dialogue,
        card_tools=tools,
        database=state.learning_store,
        audio={},
        notice_version=MINI_APP_VERSION,
        enforced=state.permission_service.enforced,
    )


def sync_profile(db, uid, enforced):
    """Refresh permissions in the same transaction as the action, including after AI calls."""
    row = db.execute(
        """SELECT interface_language, language_level FROM public.users
           WHERE telegram_user_id=?""",
        (uid,),
    ).fetchone()
    require(row, 403, "forbidden")
    db.execute(
        """INSERT INTO profile(user_id,language,level) VALUES(?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET language=excluded.language, level=excluded.level
           WHERE profile.language<>excluded.language OR profile.level<>excluded.level""",
        (uid, row["interface_language"], row["language_level"] or "A2"),
    )
    states = {
        item["purpose"]: item
        for item in db.execute(
            "SELECT purpose, granted, version, revision FROM public.permission_states "
            "WHERE user_id=?",
            (uid,),
        )
    }
    for purpose in ("text_practice", "voice_processing"):
        source = states.get(purpose)
        allowed = (
            not enforced
            if source is None
            else source["granted"] and source["version"] == NOTICE_VERSION
        )
        db.execute(
            """INSERT INTO permission VALUES(?,?,?,?,?)
               ON CONFLICT(user_id,purpose) DO UPDATE SET granted=excluded.granted,
               revision=excluded.revision, version=excluded.version
               WHERE (permission.granted,permission.revision,permission.version)
               IS DISTINCT FROM (excluded.granted,excluded.revision,excluded.version)""",
            (uid, purpose, int(allowed), source["revision"] if source else 0, MINI_APP_VERSION),
        )
    # A separate, explicit withdrawal always wins over a later profile refresh.
    db.execute(
        """INSERT INTO permission VALUES(?, 'vocabulary_practice', 1, 0, ?)
           ON CONFLICT(user_id,purpose) DO NOTHING""",
        (uid, MINI_APP_VERSION),
    )


def install(app):
    from fastapi.exception_handlers import request_validation_exception_handler
    from fastapi.exceptions import RequestValidationError
    from psycopg import Error

    from czech_tutor.learning.dialogue import router as dialogue_router
    from czech_tutor.learning.routes import router

    app.include_router(router)
    app.include_router(dialogue_router)

    @app.exception_handler(Problem)
    async def learning_error(request, exc):
        return error(exc.status, exc.code)

    @app.exception_handler(Error)
    async def database_error(request, exc):
        return error(503, "database_unavailable")

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        if request.url.path.startswith("/api/learning/"):
            return error(422, "invalid_input")
        return await request_validation_exception_handler(request, exc)

    @app.middleware("http")
    async def guard(request, call_next):
        path = request.url.path
        if not path.startswith("/api/learning/"):
            return await call_next(request)
        if len(request.headers.getlist("X-Telegram-Init-Data")) != 1:
            return error(401, "unauthorized")
        if request.method not in {"GET", "HEAD"}:
            limit = 480000 if "/dictate/" in path else 65536
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 6 or int(size) > limit:
                return error(413, "too_large")
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response
