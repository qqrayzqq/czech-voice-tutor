"""One local SQLite ledger. Successful translations and provider attempts are distinct."""

from datetime import UTC, timedelta

from czech_tutor.learning.content import PRAGUE, require
from czech_tutor.learning.storage import transaction

DAILY_TRANSLATIONS = 2
DAILY_EXAMPLES = 10
MONTH_UNITS = 10_000
SPEECH_MONTH_CALLS = 1500
PER_MINUTE = 10
DAILY_ATTEMPTS = {"word": 60, "translate": 6, "speech": 30, "example": 20}


def example_blocked_until(lib):
    today = lib.now.astimezone(PRAGUE).replace(hour=0, minute=0, second=0, microsecond=0)
    count = lib.execute(
        "SELECT count(*) FROM receipt WHERE user_id=? AND digest LIKE 'example:%:ok' AND at>=?",
        today.astimezone(UTC).isoformat(),
    ).fetchone()[0]
    if count >= DAILY_EXAMPLES:
        return (today + timedelta(days=1)).astimezone(UTC).isoformat()
    return None


def reserve(lib, request_id, kind, digest, units, *, pending_code="stale"):
    """BEGIN IMMEDIATE is held by the endpoint. Old kind:units:hash rows are attempts only."""
    now = lib.now
    today = now.astimezone(PRAGUE).replace(hour=0, minute=0, second=0, microsecond=0)
    day = today.astimezone(UTC).isoformat()
    month = today.replace(day=1).astimezone(UTC).isoformat()
    minute = (now - timedelta(seconds=60)).isoformat()
    attempts = successful = pending = spent = recent = 0
    for row in lib.db.execute(
        "SELECT user_id, at, digest FROM receipt WHERE digest LIKE ? AND at >= ?",
        (kind + ":%", min(month, minute)),
    ):
        at = row["at"]
        _, size, fingerprint, *state = row["digest"].split(":")
        if at >= month:
            spent += int(size) if kind == "translate" else 1
        if at >= minute:
            recent += kind != "example" or row["user_id"] == lib.uid
            require(fingerprint != digest or state != ["pending"], 409, pending_code)
        if at >= day and row["user_id"] == lib.uid:
            attempts += 1
            # The absolute provider timeout is shorter than this lease. An interrupted
            # attempt still counts against cost, but cannot occupy a daily slot forever.
            successful += state == ["ok"]
            pending += at >= minute and state == ["pending"]
    if kind == "translate":
        require(successful < DAILY_TRANSLATIONS, 429, "translation_daily_limit")
        require(successful + pending < DAILY_TRANSLATIONS, 429, "limit")
        require(spent + units <= MONTH_UNITS, 429, "translation_budget")
    elif kind == "word":
        require(spent < 1500, 429, "limit")
    elif kind == "example":
        require(successful < DAILY_EXAMPLES, 429, "example_daily_limit")
        require(successful + pending < DAILY_EXAMPLES, 429, "limit")
    else:
        require(spent < SPEECH_MONTH_CALLS, 429, "limit")
    require(recent < PER_MINUTE and attempts < DAILY_ATTEMPTS[kind], 429, "limit")
    prefix = f"{kind}:{units}:{digest}"
    lib.execute(
        "INSERT INTO receipt VALUES(?,?,?,?,?)", request_id, prefix + ":pending", None, lib.at
    )
    return prefix


def finish(api, request_id, prefix, success):
    # Also close the attempt if consent was withdrawn while the request was in flight.
    with transaction(api.app.database) as db:
        db.execute(
            "UPDATE receipt SET digest=? WHERE user_id=? AND request_id=? AND digest=?",
            (prefix + (":ok" if success else ":failed"), api.uid, request_id, prefix + ":pending"),
        )
