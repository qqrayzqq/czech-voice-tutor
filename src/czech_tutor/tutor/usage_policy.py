"""Pilot limits, expressed in request units and millionths of a US dollar."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Resource = Literal["asr", "llm", "tts"]
UsagePurpose = Literal["reply", "compaction", "recap"]
MAX_VOICE_SECONDS = 90


@dataclass(frozen=True)
class UsagePolicy:
    trial_asr: int = 15
    trial_seconds: int = 1200
    trial_llm: int = 25
    trial_tts: int = 25
    practice_asr: int = 6
    practice_seconds: int = 480
    practice_llm: int = 10
    practice_tts: int = 10
    daily_asr: int = 6
    daily_seconds: int = 480
    daily_llm: int = 8
    daily_tts: int = 8
    daily_budget_micro: int = 2_000_000
    monthly_budget_micro: int = 12_000_000
    llm_reserve_micro: int = 10_000
    asr_reserve_micro: int = 5_000
    tts_reserve_micro: int = 0
    concurrency: int = 4
    slot_seconds: int = 300
    tts_window_seconds: int = 60
    tts_window_limit: int = 20

    def __post_init__(self):
        if any(value < 0 for value in vars(self).values()):
            raise ValueError("Usage policy values must be non-negative")
        if self.slot_seconds == 0 or self.tts_window_seconds == 0:
            raise ValueError("Usage lease and window must be positive")


@dataclass(frozen=True)
class UsageRequest:
    key: str
    kind: Resource
    units: int = 1
    purpose: UsagePurpose = "reply"

    def __post_init__(self):
        if not self.key or self.kind not in ("asr", "llm", "tts"):
            raise ValueError("Invalid usage request")
        if self.purpose not in ("reply", "compaction", "recap") or (
            self.purpose in ("compaction", "recap") and self.kind != "llm"
        ):
            raise ValueError("Invalid usage purpose")
        if self.kind == "asr":
            if not isinstance(self.units, int) or not 1 <= self.units <= MAX_VOICE_SECONDS:
                raise ValueError(f"ASR units must be between 1 and {MAX_VOICE_SECONDS} seconds")
        elif self.units != 1:
            raise ValueError("LLM and TTS requests consume one unit")


class UsageLimitError(Exception):
    def __init__(self, reason: str, retry_at: datetime | None = None):
        self.reason = reason
        self.retry_at = retry_at
        super().__init__(reason)


@dataclass(frozen=True)
class UsageSnapshot:
    period: Literal["trial", "daily", "admin"]
    reset_at: datetime | None
    asr_remaining: int | None
    asr_seconds_remaining: int | None
    llm_remaining: int | None
    tts_remaining: int | None
    daily_budget_remaining_micro: int
    monthly_budget_remaining_micro: int
    practice_day: bool = False


@dataclass(frozen=True)
class BudgetWarning:
    scope: Literal["daily", "monthly"]
    threshold: int
    spent_micro: int
    limit_micro: int
    reset_at: datetime
