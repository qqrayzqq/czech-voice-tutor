"""Aligned speech fragments for modest recap observations, never proof of mastery."""

import re

from czech_tutor.persistence.models import VoiceJob
from czech_tutor.tutor.schemas import Correction
from czech_tutor.tutor.voice_feedback import _changes_uncertain_word


def voice_evidence(text: str, job: VoiceJob) -> dict:
    final = job.confirmed_text if job.confirmed_text is not None else job.transcript
    if job.status != "confirmed" or not final or final.strip() != text:
        return {"aligned": False, "uncertain_spans": []}
    # confirmed_text is written by the owner-checked manual confirmation flow,
    # including when the learner approves the original transcript unchanged.
    if job.confirmed_text is not None:
        return {"aligned": True, "uncertain_spans": []}
    metadata = job.asr_metadata
    if (
        not isinstance(metadata, dict)
        or metadata.get("uncertainty_alignment") != "aligned"
        or metadata.get("low_confidence_words_truncated") is not False
    ):
        return {"aligned": False, "uncertain_spans": []}
    positions = metadata.get("low_confidence_words_1based", [])
    words = list(re.finditer(r"\S+", text))
    if (
        not isinstance(positions, list)
        or len(positions) > 12
        or any(type(index) is not int or not 1 <= index <= len(words) for index in positions)
        or len(set(positions)) != len(positions)
    ):
        return {"aligned": False, "uncertain_spans": []}
    return {
        "aligned": True,
        "uncertain_spans": [
            [words[index - 1].start(), words[index - 1].end()] for index in sorted(set(positions))
        ],
    }


def _spans(text: str, evidence: dict | None) -> list[list[int]] | None:
    if not isinstance(evidence, dict) or evidence.get("aligned") is not True:
        return None
    spans = evidence.get("uncertain_spans")
    if not isinstance(spans, list) or any(
        not isinstance(span, list)
        or len(span) != 2
        or any(type(value) is not int for value in span)
        or not 0 <= span[0] < span[1] <= len(text)
        for span in spans
    ):
        return None
    return spans


def clear_voice_fragment(
    text: str,
    fragment: str,
    evidence: dict | None,
    *,
    exact: bool = True,
) -> bool:
    spans = _spans(text, evidence)
    if spans is None or not fragment.strip():
        return False
    pattern = re.escape(fragment)
    if not exact:
        pattern = r"(?<!\w)" + pattern.replace(r"\ ", r"\s+") + r"(?!\w)"
    return any(
        not any(match.start() < end and start < match.end() for start, end in spans)
        for match in re.finditer(pattern, text, flags=0 if exact else re.I)
    )


def clear_voice_edit(text: str, original: str, corrected: str, evidence: dict | None) -> bool:
    spans = _spans(text, evidence)
    if spans is None or not original.strip() or original not in text:
        return False
    words = list(re.finditer(r"\S+", text))
    doubtful = {
        index
        for index, word in enumerate(words)
        if any(word.start() < end and start < word.end() for start, end in spans)
    }
    edit = Correction(original=original, corrected=corrected)
    return not _changes_uncertain_word(edit, text, words, doubtful)
