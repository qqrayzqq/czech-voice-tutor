"""Validated reminder preferences; omission leaves an independent setting unchanged."""

from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

Day = Annotated[StrictInt, Field(ge=0, le=6)]


class ReminderFields(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("days", check_fields=False)
    @classmethod
    def normalized_days(cls, value):
        return sorted(set(value))

    @field_validator("time", check_fields=False)
    @classmethod
    def daytime(cls, value: str) -> str:
        if (
            len(value) != 5
            or value[2] != ":"
            or not (
                value[:2].isascii()
                and value[:2].isdigit()
                and value[3:].isascii()
                and value[3:].isdigit()
            )
        ):
            raise ValueError("Time must use HH:MM.")
        hour, minute = int(value[:2]), int(value[3:])
        if not (8 <= hour <= 20 and 0 <= minute <= 59) or (hour == 20 and minute > 30):
            raise ValueError("Reminders are available between 08:00 and 20:30.")
        return value

    @field_validator("timezone", check_fields=False)
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Unknown timezone.") from None
        return value


class ReminderSettings(ReminderFields):
    enabled: StrictBool = False
    days: list[Day] = Field(default_factory=lambda: [0, 1, 2, 3, 4], max_length=7)
    time: str = "19:00"
    timezone: str = Field(default="Europe/Prague", max_length=64)
    snoozed_until: datetime | None = None
    available: bool = True
    permission_version: str | None = None
    permission_notice: str | None = None
    permission_language: str | None = None
    permission_granted: bool = False
    revision: int = 0

    @model_validator(mode="after")
    def active_days(self):
        if self.enabled and not self.days:
            raise ValueError("Enabled reminders need at least one day.")
        return self


class UpdateReminders(ReminderFields):
    expected_revision: Annotated[StrictInt, Field(ge=0)] | None = None
    permission_language: Literal["ru", "uk", "en"] | None = None
    permission_version: str | None = Field(default=None, max_length=80)
    # Defaults support omitted keys, while explicit null remains invalid.
    enabled: StrictBool = False
    days: list[Day] = Field(default_factory=list, max_length=7)
    time: str = "19:00"
    timezone: str = Field(default="Europe/Prague", max_length=64)


class SnoozeReminders(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    days: Literal[1, 7]

    @field_validator("days", mode="before")
    @classmethod
    def numeric_days(cls, value):
        if type(value) is not int:
            raise ValueError("Snooze days must be an integer.")
        return value
