"""Translation ranges use Unicode code points in the immutable saved reply."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

_BREAK = re.compile(r"""[.!?…]+[”’“»"')\]]*(?=\s|$)|\n+""")
_ABBREVIATION = re.compile(r"\b(?:např|tj|tzv|resp|př|č|str|Ing|Mgr|MUDr|Bc|Dr)\.$", re.I)
_DATE = re.compile(
    r"\b(?:0?[1-9]|[12]\d|3[01])\.[ \t\u00a0]*(?:ledna|února|března|dubna|května|"
    r"června|července|srpna|září|října|listopadu|prosince|"
    r"(?:0?[1-9]|1[0-2])\.[ \t\u00a0]*\d{4})\b",
    re.I,
)


class SentenceRange(BaseModel):
    start: int
    end: int


class TranslationSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str = Field(
        default="reply",
        max_length=64,
        pattern=r"^(reply|note|correction\.\d+\.(original|corrected|explanation))$",
    )
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, gt=0)


class TranslatedReply(BaseModel):
    translation: str
    language: Literal["ru", "uk", "en"]


def sentence_ranges(text: str) -> list[SentenceRange]:
    ranges = []
    left = 0

    def append(right: int) -> None:
        raw = text[left:right]
        if raw.strip():
            ranges.append(
                SentenceRange(
                    start=left + len(raw) - len(raw.lstrip()), end=left + len(raw.rstrip())
                )
            )

    date_dots = {
        index + 1
        for match in _DATE.finditer(text)
        for index in range(match.start(), match.end())
        if text[index] == "."
    }
    for match in _BREAK.finditer(text):
        end = match.end()
        if match[0] == "." and (end in date_dots or _ABBREVIATION.search(text, left, end)):
            continue
        append(end)
        left = end
    append(len(text))
    return ranges


def resolve_selection(text: str, selection: TranslationSelection) -> tuple[int, int, str | None]:
    start, end = selection.start, selection.end
    if not text.strip():
        raise ValueError("Empty reply.")
    if start is None and end is None:
        return 0, len(text), None
    if start is None or end is None or not 0 <= start < end <= len(text):
        raise ValueError("Invalid selection.")
    fragment = text[start:end]
    start += len(fragment) - len(fragment.lstrip())
    end -= len(fragment) - len(fragment.rstrip())
    if not fragment.strip() or not any(c.isalnum() for c in fragment):
        raise ValueError("Empty selection.")
    for sentence in sentence_ranges(text):
        if sentence.start <= start < end <= sentence.end:
            context = text[sentence.start : sentence.end]
            return start, end, context if context != text[start:end] else None
    raise ValueError("Select within one sentence.")
