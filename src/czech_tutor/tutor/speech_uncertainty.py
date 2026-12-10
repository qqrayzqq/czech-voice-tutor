"""Known recognition uncertainty, never a learner error or proof of complete coverage."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UncertainWord(BaseModel):
    model_config = ConfigDict(frozen=True)
    position: int = Field(gt=0)
    text: str


class SpeechUncertainty(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: Literal["uncertain", "unmapped", "unavailable", "not_flagged", "confirmed"]
    words: list[UncertainWord] = Field(default_factory=list)
    list_truncated: bool | None = None

    @property
    def needs_notice(self) -> bool:
        return self.status in {"uncertain", "unmapped"}


def describe_speech_uncertainty(
    source_text: str,
    transcript: str | None,
    confirmed_text: str | None,
    metadata: dict | None,
    job_status: str,
) -> SpeechUncertainty:
    unavailable = SpeechUncertainty(status="unavailable")
    if not source_text or not isinstance(transcript, str):
        return unavailable
    if confirmed_text is not None:
        if job_status == "confirmed" and confirmed_text.strip() == source_text:
            return SpeechUncertainty(status="confirmed")
        return unavailable
    if job_status not in {"confirmed", "awaiting_edit", "awaiting_confirmation"}:
        return unavailable
    if transcript.strip() != source_text or not isinstance(metadata, dict):
        return unavailable
    if metadata.get("uncertainty_alignment") == "unaligned":
        return SpeechUncertainty(status="unmapped")
    positions = metadata.get("low_confidence_words_1based")
    if positions is None:
        return (
            SpeechUncertainty(status="not_flagged")
            if metadata.get("uncertainty_alignment") == "aligned"
            else unavailable
        )
    words = re.findall(r"\S+", source_text)
    if (
        not isinstance(positions, list)
        or len(positions) > 12
        or any(type(p) is not int or not 1 <= p <= len(words) for p in positions)
        or len(set(positions)) != len(positions)
    ):
        return unavailable
    if not positions:
        return SpeechUncertainty(status="not_flagged")
    truncated = metadata.get("low_confidence_words_truncated")
    return SpeechUncertainty(
        status="uncertain",
        words=[UncertainWord(position=p, text=words[p - 1]) for p in sorted(positions)],
        list_truncated=truncated if type(truncated) is bool else None,
    )


def uncertainty_notice(language: str) -> str:
    if language == "en":
        return "Some words were unclear. The review may be incomplete in these places."
    return (
        "Не все вдалося розчути. У цих місцях розбір може бути неповним."
        if language == "uk"
        else "Не всё удалось расслышать. В этих местах разбор может быть неполным."
    )
