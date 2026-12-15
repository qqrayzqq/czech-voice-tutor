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


def _speech_only_change(
    edit: Correction, words: list[re.Match[str]], weak: set[int],
) -> bool:
    """An unconfirmed transcript cannot establish homophone spelling or a stutter."""
    before, after = (re.findall(r"\w+", s.casefold()) for s in (edit.original, edit.corrected))
    changes = [
        (before[a:b], after[c:d])
        for kind, a, b, c, d in SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes()
        if kind != "equal"
    ]
    if len(changes) != 1:
        return False
    old, new = changes[0]
    if len(old) != 1:
        return False
    if not new:
        # A clipped particle immediately before a possessive can sound like an
        # extra finite verb. Deleting it would assign an error to a false start.
        return old == ["je"] and bool(re.search(
            r"\bje\s+(?:sv[ůoéáí]\w*|můj|tvoje?|moje?|jeho|její|naš\w*|vaš\w*)\b",
            edit.original, re.I,
        ))
    if len(new) != 1:
        return False
    pair = {old[0], new[0]}
    if pair in ({"s", "z"}, {"se", "ze"}, {"mě", "mně"}):
        return True
    if old == ["její"] and new == ["jí"]:
        # A weak fragment in another sentence is not evidence against this case.
        for i, word in enumerate(words):
            if _word_key(word) != "její":
                continue
            for j in weak:
                if not any(w[0].endswith((".", "!", "?")) for w in words[min(i, j):max(i, j)]):
                    return True
        return False
    # A repeated syllable inside a word can be a hesitation. A different
    # inflection of a real repeated form (toto -> tuto) is not a stutter.
    for match in re.finditer(r"(?=(\w{2,4})\1)", old[0]):
        pos = match.start()
        unit = len(match[1])
        shorter = old[0][:pos] + old[0][pos + unit:]
        if shorter == new[0]:
            return True
    return False


def _broken_report(
    words: list[re.Match[str]], weak: set[int],
) -> tuple[set[int], str, tuple[int, int]] | None:
    """A fragment introduced by 'že' can depend on a lost speaker across ASR stops."""
    if len(weak) < 2:
        return None
    stops = [i + 1 for i, w in enumerate(words) if re.search(r"[.!?;]$", w[0])]
    # A missing quote boundary can lose the speaker without any conjunction.
    # Require aligned weakness in the personal reference and adjacent words;
    # an unrelated low-confidence name is not enough to invalidate a report.
    for pos, word in enumerate(words[:-1]):
        if not re.fullmatch(r"(?:řekl|říkal|napsal|povídal)[aiy]?", _word_key(word)):
            continue
        end = next((i for i in stops if i > pos), len(words))
        start = max((i for i in stops if i <= pos), default=0)
        references = {
            i for i in range(pos + 1, min(pos + 4, end))
            if _word_key(words[i]) in {"já", "ty", "on", "ona", "my", "vy", "oni", "ony"}
        }
        if (references.intersection(weak)
                and len(weak.intersection(range(pos + 1, end))) >= 2):
            return set(range(pos + 1, end)), "", (
                words[start].start(), words[end - 1].end(),
            )
    for start in range(1, len(words)):
        if _word_key(words[start]) not in {"že", "aby", "jestli"}:
            continue
        left = max((i for i in stops if i < start), default=0)
        if start - left > 12 or len(weak.intersection(range(left, start))) < 2:
            continue
        if not weak.intersection(range(max(left, start - 3), start)):
            continue
        end = next((i for i in stops if i > start), len(words))
        # A fronted clause may already have its own reporting predicate
        # after a comma. A pause followed by negation is not such a predicate.
        if any(words[i][0].endswith(",") and _word_key(words[i + 1]) not in {"ne", "a", "ale"}
               for i in range(start, end - 1)):
            continue
        # Only dependent pronouns need the lost antecedent. Agreement with an
        # explicit subject and separate errors in this clause remain assessable.
        dependent = {
            i for i in range(start, end)
            if _word_key(words[i]) in {
                "jí", "ji", "její", "jeho", "jemu", "mu", "ho", "jim", "mi", "mě",
                "mně", "tobě", "tebe", "ti", "nám", "nás", "vás", "vám", "ní", "němu",
            }
        }
        if not dependent:
            continue
        # Do not let a noisy speaker overwrite a previously clear report. Quote
        # only an intact, short sentence, never the missing or reconstructed link.
        prior = max((i for i in stops if i < left), default=0)
        known = ""
        if left and not weak.intersection(range(prior, left)):
            clause = " ".join(w[0] for w in words[prior:left])
            if len(clause) <= 120 and re.fullmatch(r"[A-Za-zÀ-ž0-9 ,:-]+[.]", clause):
                known = f'Rozumím části „{clause[:-1]}“. '
        return dependent, known, (words[left].start(), words[end - 1].end())
    return None


def _grounded_question(answer: str, transcript: str) -> bool:
    """Keep a short open question without adding a speaker or a new event.

    This is a conservative lexical check, not a claim of semantic verification.
    It accepts inflected source words, but no new content word in a wh-question.
    """
    if not re.fullmatch(r"(?:Kdo|Komu|Co|Kter[áéý]|Na kter[áéý])\b[^.!?]+\?",
                        answer.strip(), re.I):
        return False
    source = re.findall(r"\w+", transcript.casefold())
    functional = {"kdo", "komu", "co", "která", "které", "který", "má", "mám", "máš",
                  "měl", "měla", "by", "a", "na", "to", "je", "se", "si", "pro"}
    content = [w for w in re.findall(r"\w+", answer.casefold()) if w not in functional]
    return bool(content) and all(
        any(w == s or (min(len(w), len(s)) >= 4 and w[:4] == s[:4]) for s in source)
        for w in content
    )


def _fragment_question(words: list[re.Match[str]], weak: set[int]) -> str:
    """Quote evidence as an uncertain fragment, never turn it into an assertion."""
    first = min(weak)
    last = first
    while last + 1 in weak:
        last += 1
    fragment = " ".join(w[0] for w in words[first:last + 1])
    if len(fragment) > 90:
        fragment = fragment[:87] + "…"
    known = ""
    start = 0
    for end, word in enumerate(words, 1):
        if not word[0].endswith((".", "!", "?")):
            continue
        sentence = " ".join(w[0] for w in words[start:end])
        if (not weak.intersection(range(start, end)) and len(sentence) <= 120
                and re.fullmatch(r"[A-Za-zÀ-ž0-9 ,:-]+[.]", sentence)):
            known = f'Rozumím části „{sentence[:-1]}“. '
            break
        start = end
    if last > first:
        return known + f'Jak přesně zněla část „{fragment}“?'
    # Anchor the gap in clear adjacent words from the same sentence. Never
    # repeat a disputed name, number or guessed replacement as a known fact.
    left, right = [], []
    for index in range(first - 1, max(-1, first - 4), -1):
        token = words[index][0]
        if index in weak or not re.fullmatch(r"[A-Za-zÀ-ž0-9-]{1,24}", token):
            break
        left.insert(0, token)
    for index in range(last + 1, min(len(words), last + 4)):
        if words[index - 1][0].endswith((".", "!", "?")) or index in weak:
            break
        token = words[index][0].rstrip(".,!?")
        if not re.fullmatch(r"[A-Za-zÀ-ž0-9-]{1,24}", token):
            break
        right.append(token)
    if left:
        return f'Můžeš prosím zopakovat slovo po „{" ".join(left)}“?'
    if right:
        return f'Můžeš prosím zopakovat slovo před „{" ".join(right)}“?'
    if len(words) > 1:
        return f'Můžeš prosím zopakovat slovo na pozici {first + 1}?'
    return "Můžeš tu krátkou část říct ještě jednou?"


def _spoken_repair(edit: Correction, transcript: str) -> bool:
    """The learner already supplied the very same repair after a hesitation."""
    if not edit.original or transcript.count(edit.original) != 1:
        return False
    old, new = (re.findall(r"\w+", s.casefold()) for s in (edit.original, edit.corrected))
    if not old or len(old) != len(new) or old[:-1] != new[:-1]:
        return False
    rest = transcript.partition(edit.original)[2]
    repair = re.match(r"\s*[,–—]?\s*(?:teda|tedy|vlastně|pardon|opravuji se)[, ]+(.+)", rest, re.I)
    if not repair:
        return False
    words = re.findall(r"\w+", repair[1].casefold())
    return words[:1] == new[-1:] or words[:len(new)] == new


def _past_homophones(edit: Correction) -> bool:
    before, after = (re.findall(r"\w+", s.casefold()) for s in (edit.original, edit.corrected))
    changed = [(a, b) for a, b in zip(before, after, strict=False) if a != b]
    return len(before) == len(after) and bool(changed) and all(
        a.endswith(("li", "ly")) and a[:-1] == b[:-1] and b.endswith(("li", "ly"))
        for a, b in changed
    )


def _possible_quote(edit: Correction, transcript: str) -> bool:
    # ASR may omit quotation marks. Inserting only že after a reporting verb
    # chooses indirect speech even when the learner may be quoting verbatim.
    old, new = (re.findall(r"\w+", t.casefold()) for t in (edit.original, edit.corrected))
    if new[:1] == ["že"] and edit.original and transcript.count(edit.original) == 1:
        prefix = transcript.partition(edit.original)[0]
        if verb := re.search(r"\b(\w+)[,:\s„“«]*$", prefix):
            old.insert(0, verb[1].casefold())
            new.insert(0, verb[1].casefold())
    return any(
        word == "že" and i and re.fullmatch(r"(?:řekl|říkal|slyšel|napsal)[aiy]?", new[i - 1])
        and old == new[:i] + new[i + 1:]
        for i, word in enumerate(new)
    )


def _separate_sentences(edit: Correction) -> Correction:
    """Remove whole unchanged sentences around a correction in a broken report."""
    before, after = (re.split(r"(?<=[.!?])\s+", t) for t in (edit.original, edit.corrected))
    for pos in (0, -1):
        while min(len(before), len(after)) > 1 and before[pos] == after[pos]:
            before.pop(pos)
            after.pop(pos)
    if len(before) == len(after) == 1 and before[0] != edit.original:
        return edit.model_copy(update={
            "original": before[0], "corrected": after[0], "explanation_ru": "",
        })
    return edit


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
    broken = _broken_report(words, doubtful)
    if broken:
        doubtful = doubtful | broken[0]
    kept = [
        _separate_sentences(edit) if broken else edit
        for edit in reply.corrections
        if not _name_spelling_only(edit, transcript)
        and not _possible_quote(edit, transcript)
        and not _past_homophones(edit)
        and not _spoken_repair(edit, transcript)
        and not re.search(
            r"\b(?:пишется|пишеться|правопис\w*|орфограф\w*|spelled|spelling)\b",
            edit.explanation_ru, re.I,
        )
        and not (doubtful and _speech_only_change(edit, words, doubtful))
        and not (doubtful and _changes_uncertain_word(edit, transcript, words, doubtful))
    ]
    if broken:
        question = "Kdo má co udělat a pro koho?"
        fragment = transcript[broken[2][0]:broken[2][1]]
        if not re.search(r"\b(?:že|aby|jestli)\b", fragment, re.I):
            question = "Kdo to říká a komu?"
        # Never bind a speaker from a damaged quote. Retain an open question
        # only when both roles are unknown and its verb occurs in that quote.
        last = re.split(r"(?<=[.!?])\s+", reply.reply_cs.strip())[-1]
        if (re.fullmatch(r"Kdo (?:má )?komu \w+\?", last, re.I)
                and _grounded_question(last, fragment)):
            question = last
        return reply.model_copy(update={
            "reply_cs": broken[1] + question,
            "feedback_status": "evaluated" if kept else "clarification",
            "corrections": kept, "note_ru": "", "diacritics": [],
        })
    # A model may correctly skip the edit yet build a story on the uncertain noun.
    # Require explicit alignment for this fallback. Preserve independent clear edits.
    if doubtful and metadata.get("uncertainty_alignment", "aligned") == "aligned":
        # A spoken instruction must not teach a correction just withdrawn from
        # the written feedback. The corrected words can differ from every ASR token.
        if any(
            edit not in kept and _changes_uncertain_word(edit, transcript, words, doubtful)
            and re.search(
                r"\b(?:řekni|zkus říct|správně je)\s+[„«\"]?"
                + re.escape(edit.corrected) + r"(?!\w)", reply.reply_cs, re.I,
            )
            for edit in reply.corrections
        ):
            return reply.model_copy(update={
                "reply_cs": _fragment_question(words, doubtful),
                "feedback_status": "evaluated" if kept else "clarification",
                "corrections": kept, "diacritics": [], "note_ru": "",
            })
        if reply.feedback_status == "clarification" and re.search(
            r"\b(?:zopak\w*|nejasn\w*|nerozuměl[ao]?|neslyšel[ao]?)\b", reply.reply_cs, re.I,
        ) and not _grounded_question(reply.reply_cs, transcript):
            return reply.model_copy(update={
                "reply_cs": _fragment_question(words, doubtful),
                "corrections": [], "diacritics": [], "note_ru": "",
            })
        uncertain = {_word_key(words[i]) for i in doubtful}
        clear = {_word_key(word) for i, word in enumerate(words) if i not in doubtful}
        repeated = {w for w in uncertain - clear if len(w) >= 4 and w.isalpha()}
        explicit_check = re.fullmatch(
            r"(?:Můžeš zopakovat|Můžete zopakovat)\b[^.!?]+\?",
            reply.reply_cs.strip(), re.I,
        ) or re.fullmatch(
            r"(?:Myslíš|Myslíte)\s+(?!že\b)[^,.!?]{1,45},?\s+nebo\s+[^,.!?]{1,45}\?",
            reply.reply_cs.strip(), re.I,
        ) or _grounded_question(reply.reply_cs, transcript)
        if (not explicit_check
                and repeated.intersection(re.findall(r"\w+", reply.reply_cs.casefold()))):
            return reply.model_copy(update={
                "reply_cs": _fragment_question(words, doubtful),
                "feedback_status": "evaluated" if kept else "clarification",
                "corrections": kept, "note_ru": "", "diacritics": [],
            })
    if len(kept) == len(reply.corrections):
        return reply
    # A global explanation can refer to an edit that has just been withdrawn.
    return reply.model_copy(update={"corrections": kept, "note_ru": ""})
