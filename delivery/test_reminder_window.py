from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from czech_tutor.tutor.reminder_schemas import ReminderSettings, UpdateReminders
from czech_tutor.tutor.reminders import due_local_date


def test_full_day():
    start = datetime(2026, 12, 21, tzinfo=ZoneInfo("Europe/Prague"))
    for index in range(96):
        at = start + timedelta(minutes=15 * index)
        value = at.strftime("%H:%M")
        assert UpdateReminders(time=value).time == value
        prefs = ReminderSettings(enabled=True, time=value, days=[0])
        assert due_local_date(prefs, at - timedelta(seconds=1)) is None
        assert due_local_date(prefs, at + timedelta(seconds=15)) == at.date()
        assert due_local_date(prefs, at + timedelta(hours=1)) is None
        assert due_local_date(prefs, at + timedelta(days=1)) is None
        assert due_local_date(prefs.model_copy(update={"enabled": False}), at) is None
    assert (
        due_local_date(prefs.model_copy(update={"days": [0, 1]}), start + timedelta(days=1)) is None
    )


def test_skipped_and_repeated_hour():
    prefs = ReminderSettings(enabled=True, time="02:30", days=[6])
    assert due_local_date(prefs, datetime(2026, 3, 29, 1, 30, tzinfo=UTC)) is None
    assert due_local_date(prefs, datetime(2026, 10, 25, 0, 30, tzinfo=UTC)) is not None
    assert due_local_date(prefs, datetime(2026, 10, 25, 1, 30, tzinfo=UTC)) is None
