"""Conservative feedback evidence checks for automatic, unconfirmed speech."""

import re
from difflib import SequenceMatcher

from czech_tutor.tutor.schemas import Correction, TutorReply


def _word_key(word: re.Match[str]) -> str:
    return re.sub(r"^\W+|\W+$", "", word[0]).casefold()


def _changes_uncertain_word(
    edit: Correction,
    transcript: str,
    words: list[re.Match[str]],
    doubtful: set[int],
) -> bool:
    original = list(re.finditer(r"\S+", edit.original))
    replacement = list(re.finditer(r"\S+", edit.corrected))
    if not original:
        return False
    changes = SequenceMatcher(
        a=[_word_key(word) for word in original],
        b=[_word_key(word) for word in replacement],
        autojunk=False,
    ).get_opcodes()
    for occurrence in re.finditer(re.escape(edit.original), transcript):
        for kind, first, last, _, _ in changes:
            if kind == "equal":
                continue
            if first < last:
                start = occurrence.start() + original[first].start()
                end = occurrence.start() + original[last - 1].end()
                if any(
                    start < words[index].end() and words[index].start() < end for index in doubtful
                ):
                    return True
            else:
                # A missing word can be an ASR omission: check both insertion neighbors.
                point = occurrence.start() + (
                    original[first].start() if first < len(original) else original[-1].end()
                )
                before = [index for index, word in enumerate(words) if word.start() < point]
                after = [index for index, word in enumerate(words) if word.end() > point]
                neighbors = before[-1:] + after[:1]
                if doubtful.intersection(neighbors):
                    return True
    return False


def filter_uncertain_voice_edits(
    reply: TutorReply,
    transcript: str,
    metadata: dict | None,
) -> TutorReply:
    """Use aligned word evidence only; never reject a whole turn for a low mean score."""
    positions = metadata.get("low_confidence_words_1based") if isinstance(metadata, dict) else None
    if not isinstance(positions, list):
        return reply
    words = list(re.finditer(r"\S+", transcript))
    doubtful = {index - 1 for index in positions if type(index) is int and 1 <= index <= len(words)}
    if not doubtful:
        return reply
    kept = [
        edit
        for edit in reply.corrections
        if not _changes_uncertain_word(edit, transcript, words, doubtful)
    ]
    if len(kept) == len(reply.corrections):
        return reply
    # A global explanation can refer to an edit that has just been withdrawn.
    return reply.model_copy(update={"corrections": kept, "note_ru": ""})
