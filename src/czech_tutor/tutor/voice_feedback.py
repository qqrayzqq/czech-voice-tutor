"""Conservative feedback evidence checks for automatic, unconfirmed speech."""

import re
import unicodedata
from difflib import SequenceMatcher

from czech_tutor.tutor.schemas import Correction, TutorReply


def _word_key(word: re.Match[str]) -> str:
    return re.sub(r"^\W+|\W+$", "", word[0]).casefold()


def _name_spelling_only(edit: Correction, transcript: str) -> bool:
    """ASR confidence does not establish a name's spelling, even with clear audio.

    Restrict this to internal spelling changes with the inflection preserved,
    capitalised words and an explicit name/location context. Case endings,
    prepositions, insertions and mixed grammar edits remain assessable.
    """
    before = list(re.finditer(r"\w+", edit.original))
    after = list(re.finditer(r"\w+", edit.corrected))
    changes = SequenceMatcher(
        a=[word[0] for word in before], b=[word[0] for word in after], autojunk=False
    ).get_opcodes()
    changed = False
    for kind, first, last, start, end in changes:
        if kind == "equal":
            continue
        if kind != "replace" or last - first != end - start:
            return False
        for old, new in zip(before[first:last], after[start:end], strict=True):
            if not (old[0][0].isupper() and new[0][0].isupper()):
                return False
            old_plain, new_plain = (
                "".join(c for c in unicodedata.normalize("NFD", word[0].casefold())
                        if not unicodedata.combining(c))
                for word in (old, new)
            )
            if min(len(old_plain), len(new_plain)) < 4 or old_plain[-2:] != new_plain[-2:]:
                return False
            occurrences = list(re.finditer(re.escape(edit.original), transcript))
            if not occurrences:
                return False
            for occurrence in occurrences:
                preceding = re.findall(r"\w+", transcript[:occurrence.start() + old.start()])
                tail = [word.casefold() for word in preceding[-3:]]
                if not tail or not (
                    tail[-1] in {"do", "v", "ve", "z", "ze", "nad", "pod", "u", "s", "se",
                                 "od", "jménem", "pan", "paní"}
                    or tail[-2:] in (["jmenuje", "se"], ["jmenuju", "se"], ["jmenuji", "se"],
                                     ["se", "jmenuje"], ["se", "jmenuju"], ["se", "jmenuji"])
                ):
                    return False
            changed = True
    return changed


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
    words = list(re.finditer(r"\S+", transcript))
    aligned = not isinstance(metadata, dict) or metadata.get("uncertainty_alignment") != "unaligned"
    valid = (isinstance(positions, list) and aligned
             and all(type(index) is int and 1 <= index <= len(words) for index in positions)
             and len(set(positions)) == len(positions))
    doubtful = {index - 1 for index in positions} if valid else set()
    kept = [
        edit
        for edit in reply.corrections
        if not _name_spelling_only(edit, transcript)
        and not (doubtful and _changes_uncertain_word(edit, transcript, words, doubtful))
    ]
    if len(kept) == len(reply.corrections):
        return reply
    # A global explanation can refer to an edit that has just been withdrawn.
    return reply.model_copy(update={"corrections": kept, "note_ru": ""})
