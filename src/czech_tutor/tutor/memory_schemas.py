"""Bounded conversation data with explicit source provenance."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SourceId = Annotated[int, Field(strict=True, gt=0)]


class MemoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str = Field(min_length=1, max_length=300)
    source_ids: list[SourceId] = Field(min_length=1, max_length=32)


class ConversationMemory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    facts: list[MemoryItem] = Field(default_factory=list, max_length=12)
    topic: MemoryItem | None = None
    open_threads: list[MemoryItem] = Field(default_factory=list, max_length=6)
    practice: list[MemoryItem] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def bounded_serialization(self) -> Self:
        if len(self.model_dump_json()) > 2500:
            raise ValueError("Serialized conversation memory exceeds 2500 characters")
        return self

    @property
    def source_ids(self) -> set[int]:
        return {
            source_id
            for item in (
                *self.facts,
                *self.open_threads,
                *self.practice,
                *((self.topic,) if self.topic else ()),
            )
            for source_id in item.source_ids
        }
