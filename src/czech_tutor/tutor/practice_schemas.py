"""Validated contracts for optional goals and evidence-backed practice recaps."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

PracticeGoal = Literal["general", "work", "daily", "health", "confidence"]
PracticeRating = Literal["yes", "partly", "no"]


class GoalPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: PracticeGoal


class FinishPractice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    offer_reply_id: Annotated[StrictInt, Field(gt=0, le=2**63 - 1)] | None = None


class RatePractice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    session_id: int = Field(gt=0, le=2**63 - 1)
    value: PracticeRating
    comment: str | None = Field(default=None, max_length=500)


class RepeatedPhrase(BaseModel):
    phrase: str
    correction_message_id: int
    reuse_message_id: int


SourceId = Annotated[StrictInt, Field(gt=0)]


class RecapTopic(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=160)
    source_ids: list[SourceId] = Field(min_length=1, max_length=16)

    @field_validator("source_ids")
    @classmethod
    def unique_sources(cls, value: list[int]) -> list[int]:
        return sorted(set(value))


class RecapSuccess(RecapTopic):
    quote_cs: str = Field(min_length=1, max_length=400)


class RecapPhrase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phrase_cs: str = Field(min_length=1, max_length=100)
    meaning: str = Field(min_length=1, max_length=160)
    source_ids: list[SourceId] = Field(min_length=1, max_length=16)


class PracticeRecapContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topics: list[RecapTopic] = Field(min_length=1, max_length=3)
    successes: list[RecapSuccess] = Field(max_length=3)
    phrases: list[RecapPhrase] = Field(max_length=3)
    next_step: str = Field(min_length=1, max_length=240)


class PracticePoint(BaseModel):
    original: str
    corrected: str
    explanation: str
    source_message_id: int


class ProgressObservation(BaseModel):
    kind: Literal["participation", "reuse"]
    text: str
    original: str = ""
    corrected: str = ""
    before: str = ""
    after: str = ""
    source_ids: list[int] = Field(default_factory=list)


class ReviewFocus(BaseModel):
    original: str
    corrected: str
    explanation: str = ""
    occurrences: int = Field(ge=1)
    source_ids: list[int] = Field(default_factory=list)
    used_later: bool = False


class PracticeSummary(BaseModel):
    current_exchange_count: int = 0
    can_finish_current: bool = False
    session_id: int | None = None
    exchange_count: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    source_message_ids: list[int] = Field(default_factory=list)
    repeated_phrases: list[RepeatedPhrase] = Field(default_factory=list)
    progress_observations: list[ProgressObservation] = Field(default_factory=list)
    review_focus: list[ReviewFocus] = Field(default_factory=list)
    resume_reply: str = ""
    resume_question: str = ""
    last_user_excerpt: str | None = None
    can_resume: bool = False
    rating_requested: bool = False
    general_feedback_requested: bool = False
    rating: PracticeRating | None = None
    recap_status: Literal[
        "not_requested",
        "generating",
        "ready",
        "unavailable",
        "too_short",
    ] = "not_requested"
    recap_language: Literal["ru", "uk", "en"] | None = None
    recap_topics: list[RecapTopic] = Field(default_factory=list)
    recap_successes: list[RecapSuccess] = Field(default_factory=list)
    recap_phrases: list[RecapPhrase] = Field(default_factory=list)
    recap_next_step: str = ""
    practice_points: list[PracticePoint] = Field(default_factory=list)
    recap_partial: bool = False
    recap_source_message_ids: list[int] = Field(default_factory=list)


class PracticeResume(BaseModel):
    can_resume: bool = False
    excerpt: str | None = None
    source_message_id: int | None = None
    assistant_excerpt: str = ""
    question: str = ""
