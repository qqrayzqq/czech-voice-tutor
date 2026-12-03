"""Validated contracts for optional goals and evidence-backed practice recaps."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

PracticeGoal = Literal["general", "work", "daily", "health", "confidence"]
PracticeRating = Literal["yes", "partly", "no"]


class GoalPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: PracticeGoal


class FinishPractice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class RatePractice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    session_id: int = Field(gt=0, le=2**63 - 1)
    value: PracticeRating
    comment: str | None = Field(default=None, max_length=500)


class RepeatedPhrase(BaseModel):
    phrase: str
    correction_message_id: int
    reuse_message_id: int


class PracticeSummary(BaseModel):
    session_id: int | None = None
    exchange_count: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    source_message_ids: list[int] = Field(default_factory=list)
    repeated_phrases: list[RepeatedPhrase] = Field(default_factory=list)
    last_user_excerpt: str | None = None
    can_resume: bool = False
    rating_requested: bool = False
    rating: PracticeRating | None = None


class PracticeResume(BaseModel):
    can_resume: bool = False
    excerpt: str | None = None
    source_message_id: int | None = None
