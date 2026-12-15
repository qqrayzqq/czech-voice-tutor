"""Protect Czech agreement and explanations from known ambiguous rules."""

import re
from difflib import SequenceMatcher

from czech_tutor.tutor.schemas import Correction, TutorReply

_BAD = re.compile(r"\b(\w+ými|vlastními|čtyřmi|třemi|oběmi)\s+(očima|ušima|rukama|nohama)\b", re.I)
_CHECK = re.compile(r"\b(zkontroluj|oprav|проверь|исправь|перевір|виправ|check|correct)\b", re.I)


# Restrict explicit case rules to a locally identifiable complement. In other
# word orders the corrected fragment remains useful without guessing its role.
_ASK = re.compile(
    r"\b(?:zeptat|ptát|zeptám|zeptáš|zeptá|zeptáme|zeptáte|zeptají|"
    r"ptám|ptáš|ptá|ptáme|ptáte|ptají|zeptal[aiy]?|ptal[aiy]?)\b", re.I
)
_RULE = re.compile(
    r"падеж|відмін|винител|знахідн|родител|родов|давальн|дательн|местн|місцев|"
    r"accusative|genitive|dative|locative|akuzativ|genitiv|pád|"
    r"kdyby|byste|koho", re.I
)
_CALL = re.compile(r"\b(?:za)?vol(?:at|ám|áš|á|áme|áte|ají|al[aiy]?)\b", re.I)
_CYRILLIC = re.compile(r"[а-яіїєґ]", re.I)
_CYRILLIC_EXAMPLE = re.compile(r"[«„\"]\s*[асекорхуі]\s*[»“\"]", re.I)
_CATEGORICAL = re.compile(
    r"always|never|must|only|requir|всегда|только|невозмож|требу|"
    r"завжди|лише|неможлив|вимага|vždy|pouze|nikdy|vyžadu", re.I
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def mixed_scripts(text: str) -> bool:
    return any(
        re.search(r"[a-záčďéěíňóřšťúůýž]", word, re.I)
        and re.search(r"[а-яіїєґ]", word, re.I)
        for word in _WORD.findall(text)
    )


def _sample(edit: Correction, language: str) -> str:
    if mixed_scripts(edit.original) or len(edit.original) + len(edit.corrected) > 240:
        return {
            "ru": "Используй исправленный вариант из разбора.",
            "uk": "Використай виправлений варіант із розбору.",
            "en": "Use the corrected version shown in the feedback.",
        }.get(language, "")
    return {
        "ru": f"Используй форму «{edit.corrected}» вместо «{edit.original}».",
        "uk": f"Використай форму «{edit.corrected}» замість «{edit.original}».",
        "en": f"Use «{edit.corrected}» instead of «{edit.original}».",
    }.get(language, f"«{edit.original}» → «{edit.corrected}».")


def suspect_rule(text: str, source: str) -> bool:
    """Optional generated recap fields must not reintroduce risky grammar labels."""
    return mixed_scripts(text) or bool(
        (_CALL.search(source) and _CALL.search(text) and _RULE.search(text))
        or (_ASK.search(source) and _RULE.search(text))
        or ("kdyby" in source.casefold() and re.search(r"\bkdyby\b.*\bbyste\b", text, re.I))
    )


def _local_call(source: str, original: str) -> bool:
    """An implicit case claim needs a unique, local source complement."""
    if not original or source.count(original) != 1:
        return False
    start = source.index(original)
    end = start + len(original)
    for match in _CALL.finditer(source):
        if match.start() < end and start < match.end():
            return True
        if match.end() <= start:
            gap = source[match.end():start]
            if (len(gap.split()) <= 3
                    and not re.search(r"[.!?;,:]|\b(?:a|ale|že|jestli|potom)\b", gap, re.I)):
                return True
    return False


def safe_explanation(source: str, edit: Correction, language: str) -> str:
    """Keep the supplied edit; replace risky rationale with a verified rule/sample.

    This is deliberately not a Czech parser and does not invent corrections.
    Reversed/complex syntax falls back to the exact replacement only.
    """
    sample = _sample(edit, language)
    # Feminine adjectives can have the same accusative and instrumental.
    # With an elided complement of začít/začínat the ending alone does not
    # tell us which role the speaker meant. Retain the form without a label.
    if (re.search(r"винител|знахідн|accusative|akuzativ", edit.explanation_ru, re.I)
            and re.search(r"\b\w+ou[.!?]?$", edit.corrected, re.I)
            and edit.original and source.count(edit.original) == 1):
        left, _, right = source.partition(edit.original)
        if (re.match(r"\s*(?:$|[.!?,;])", right)
                and re.search(r"\b(?:začít|začal[aiy]?|začn\w+|začín\w+)\s+\w+ou[.!?]?$",
                              left + edit.corrected, re.I)):
            return sample
    context = edit.original
    if edit.original.casefold() == "vím" and source.count(edit.original) == 1:
        context += source.partition(edit.original)[2][:4]
    if (re.search(r"\bvím (?:ho|ji)\b", context, re.I)
            and re.search(r"\bznám\b", edit.corrected, re.I)
            and re.search(r"местоим|займен|pronoun|\b(?:ho|ji)\b", edit.explanation_ru, re.I)):
        # The verb changed. A pronoun can still be valid with znát.
        return sample
    if (re.search(r"\bkdybyste\b", edit.corrected, re.I)
            and not re.search(r"\bkdybyste\b", edit.original, re.I)):
        return {
            "ru": "Форма «kdybyste» пишется слитно. " + sample,
            "uk": "Форма «kdybyste» пишеться разом. " + sample,
            "en": "The form «kdybyste» is written as one word. " + sample,
        }.get(language, sample)
    if mixed_scripts(edit.explanation_ru) or _CYRILLIC_EXAMPLE.search(edit.explanation_ru):
        return sample
    phone = re.search(r"phone|telephone|телефон|telefon", edit.explanation_ru, re.I)
    call_rule = (_CALL.search(edit.explanation_ru)
                 or (phone and _local_call(source, edit.original)))
    if call_rule and _RULE.search(edit.explanation_ru):
        # Calling someone over (koho) and making a phone call (komu) are not
        # interchangeable meanings. Keep scoped phone-call guidance, never
        # manufacture a mandatory case from the verb alone.
        dative = re.search(r"dative|дательн|давальн|dativ", edit.explanation_ru, re.I)
        if _CATEGORICAL.search(edit.explanation_ru) or not (phone and dative):
            return sample
    # Time expressions with v/ve must not inherit the static location rule.
    if edit.original and _RULE.search(edit.explanation_ru) and source.count(edit.original) == 1:
        repaired = source.partition(edit.original)[0] + edit.corrected
        if re.search(r"\b(?:v|ve) (?:pondělí|úterý|středu|čtvrtek|pátek|sobotu|neděli)$",
                     repaired, re.I):
            return sample
    matches = list(_ASK.finditer(source))
    if not matches:
        return edit.explanation_ru
    # An unrelated question elsewhere in a monologue must not strip rules
    # governing a different edit. Explicit mentions of asking remain checked.
    if not _ASK.search(edit.explanation_ru) and edit.original and source.count(edit.original) == 1:
        start = source.index(edit.original)
        end = start + len(edit.original)
        overlapping = any(m.start() < end and start < m.end() for m in matches)
        # Word order and coordinated complements are flexible: a fronted
        # addressee can precede the verb, and "a" need not introduce a new
        # predicate. Distance alone therefore cannot prove independence.
        local = []
        for match in matches:
            gap = (source[match.end():start] if match.end() <= start
                   else source[end:match.start()])
            if not re.search(r"[.!?;,:]|\b(?:ale|že|jestli)\b", gap, re.I):
                local.append(match)
        if not local and not overlapping:
            return edit.explanation_ru
    if not (_RULE.search(edit.explanation_ru) or _ASK.search(edit.explanation_ru)):
        return edit.explanation_ru
    if edit.original and source.count(edit.original) == 1:
        start = source.index(edit.original)
        before = [m for m in matches if m.end() <= start]
        if before:
            prefix = source[before[-1].end():start]
            # Only a single clause, and only the immediate complement or an
            # explicit na phrase. Other prepositions make the role uncertain.
            if not re.search(r"[.!?;,:]", prefix) and len(prefix.split()) <= 7:
                # A preposition may belong to the edited span itself.
                prefix += re.match(r"(?:(?:se|na|o|s|k|v|do|od|pro|před|po)\s+)*",
                                   edit.corrected, re.I)[0]
                role = None
                if (re.fullmatch(r"\s*(?:se\s+)?", prefix, re.I)
                        and edit.corrected.isalpha()
                        and re.search(r"(?:[aeyěiíů]|ho|ch)$", edit.corrected, re.I)):
                    role = "person"
                elif re.fullmatch(r"\s*(?:se\s+)?(?:\w+\s+)?na\s+", prefix, re.I):
                    role = "topic"
                if role:
                    rules = {
                        "person": {
                            "ru": ("Адресат вопроса при «zeptat se / ptát se» — "
                                   "в родительном падеже."),
                            "uk": ("З «zeptat se / ptát se» особа, яку запитують, — "
                                   "у родовому відмінку."),
                            "en": "The person asked with «zeptat se / ptát se» takes the genitive.",
                        },
                        "topic": {
                            "ru": ("Тема после «zeptat se / ptát se na» — "
                                   "в винительном падеже."),
                            "uk": ("Тема після «zeptat se / ptát se na» — "
                                   "у знахідному відмінку."),
                            "en": "The topic after «zeptat se / ptát se na» takes the accusative.",
                        },
                    }
                    return rules[role].get(language, "") + " " + sample
    return sample


def _bind_asked_person(source: str, edit: Correction) -> Correction:
    """Preserve the governing verb when identical words serve different roles."""
    if (not edit.original or source.count(edit.original) < 2
            or not re.fullmatch(r"(?:\w+ ){0,2}\w+", edit.original)
            or not re.fullmatch(r"(?:\w+ ){0,2}\w+", edit.corrected)
            or not _ASK.search(edit.explanation_ru)):
        return edit
    # Bind only an explicitly explained edit just before the topic. Do not
    # guess between two people or shift the edit to the topic after na.
    anchors = []
    for verb in _ASK.finditer(source):
        gap = re.match(r"\s+(?:se\s+)?", source[verb.end():])
        if not gap:
            continue
        start = verb.end() + gap.end()
        if (source.startswith(edit.original, start)
                and re.match(r"\s+na\b", source[start + len(edit.original):], re.I)):
            preceding = re.search(r"\bse\s+$", source[:verb.start()], re.I)
            if preceding or gap[0].strip():
                anchors.append(source[preceding.start() if preceding else verb.start():start])
    if len(anchors) != 1 or source.count(anchors[0] + edit.original) != 1:
        return edit
    return edit.model_copy(update={
        "original": anchors[0] + edit.original, "corrected": anchors[0] + edit.corrected,
        "explanation_ru": "",
    })


def checked_edit(source: str, edit: Correction, language: str) -> Correction:
    """Check substitution boundaries as well as the model's isolated fragment."""
    bound = _bind_asked_person(source, edit)
    if bound is not edit:
        edit = bound.model_copy(update={"explanation_ru": _sample(bound, language)})
    if edit.original and source.count(edit.original) == 1:
        left = source.partition(edit.original)[0]
        # A proposed repair may repeat the auxiliary immediately outside
        # the edited span. Strip it only across this exact token boundary.
        aux = re.search(r"\b(jsem|jsi|jsme|jste)\s+$", left, re.I)
        if (aux and re.match(r"^(?:se|si)\b", edit.original, re.I)
                and edit.corrected.casefold().startswith(aux[1].casefold() + " ")
                and re.match(r"^(?:se|si)\b", edit.corrected[len(aux[1])+1:], re.I)):
            edit = edit.model_copy(update={"corrected": edit.corrected[len(aux[1])+1:]})
        # Reuse an adjacent clitic only when its infinitive is the same in
        # both fragments. Do not steal se from a different finite predicate
        # ("rozhodla se naučit se") or across a clause boundary.
        modal = (r"chci|chceš|chce|chceme|chcete|chtějí|chtěl[aiy]?|"
                 r"budu|budeš|bude|budeme|budete|budou|musím|musíš|musí|"
                 r"můžu|můžeš|může|mohu|mohou|mohl[aiy]?|musel[aiy]?")
        conditional = r"(?:\s+(?:bych|bys|by|bychom|byste))?"
        adverb = r"(?:dnes|zítra|ještě|teď|opravdu|znovu|raději|hned|také|už|pořád)"
        owner = re.search(
            rf"\b(?:(?:{modal}){conditional}\s+(?P<after>(?:se|si)s?)|"
            rf"(?P<before>(?:se|si)s?)\s+(?:{modal}){conditional})"
            rf"(?:\s+{adverb})*\s+$", left, re.I,
        )
        added = re.match(r"([^\W\d_]+)\s+(se|si)(?:\s+|$)", edit.corrected, re.I)
        old = re.match(r"([^\W\d_]+)(?:\s+|$)", edit.original, re.I)
        if (owner and added and old
                and old[1].casefold() == added[1].casefold()
                and (owner["after"] or owner["before"])[:2].casefold() == added[2].casefold()
                and not re.match(r"[^\W\d_]+\s+(?:se|si)\b", edit.original, re.I)):
            clitic_start = owner.start("after" if owner["after"] else "before")
            prefix = left[clitic_start:]
            tail = edit.corrected[added.end():]
            corrected = added[1] + (" " + tail if tail else "")
            edit = edit.model_copy(update={
                "original": prefix + edit.original,
                "corrected": prefix + corrected,
            })
    return edit.model_copy(update={"explanation_ru": safe_explanation(source, edit, language)})


def saved_correction(source: str, row, language: str) -> Correction:
    """Re-check older rows for display and practice without mutating their stored evidence."""
    edit = Correction(original=row.original, corrected=row.corrected,
                      explanation_ru=row.explanation_ru or "", kind=row.kind or "error")
    return checked_edit(source, edit, language)


def safe_note(source: str, edits: list[Correction], language: str, note: str) -> str:
    if not note:
        return ""
    for edit in edits:
        checked = safe_explanation(
            source, edit.model_copy(update={"explanation_ru": note}), language,
        )
        if checked != note:
            return "" if checked == edit.explanation_ru else checked
    return "" if mixed_scripts(note) else note


def _nonoverlapping(source: str, edits: list[Correction]) -> list[Correction]:
    """Keep compatible enclosing edits; reject conflicts, never pick an occurrence.

    This checks the actual replacement of nested spans, not string containment
    in the proposed answer. Independent spans retain their original ordering.
    """
    spans = []
    for edit in edits:
        if edit.original and source.count(edit.original) == 1:
            start = source.index(edit.original)
            spans.append((start, start + len(edit.original)))
        else:
            spans.append(None)
    redundant, conflicting = set(), set()
    for i, first in enumerate(spans):
        if first is None:
            continue
        for j in range(i + 1, len(spans)):
            second = spans[j]
            if second is None or max(first[0], second[0]) >= min(first[1], second[1]):
                continue
            outer, inner = (i, j) if first[0] <= second[0] and first[1] >= second[1] else (j, i)
            a, b = spans[outer], spans[inner]
            if a[0] <= b[0] and b[1] <= a[1]:
                offset = b[0] - a[0]
                applied = (edits[outer].original[:offset] + edits[inner].corrected
                           + edits[outer].original[offset + len(edits[inner].original):])
                # Map both inner boundaries through the outer edit. A broad
                # edit may also fix an independent preposition elsewhere.
                boundaries = {offset: set(), offset + len(edits[inner].original): set()}
                for tag, i1, i2, j1, j2 in SequenceMatcher(
                    None, edits[outer].original, edits[outer].corrected, autojunk=False
                ).get_opcodes():
                    for point, mapped in boundaries.items():
                        if point == i1:
                            mapped.add(j1)
                        if point == i2:
                            mapped.add(j2)
                        if tag == "equal" and i1 < point < i2:
                            mapped.add(j1 + point - i1)
                        # A single changed ending can share a diff block with
                        # an inserted word (u -> y na). Permit only token
                        # boundaries, never a partial word or a multiword
                        # source replacement whose alignment is unknown.
                        if (tag == "replace" and i1 <= point <= i2
                                and not re.search(r"\s", edits[outer].original[i1:i2])):
                            for boundary in range(j1, j2 + 1):
                                target = edits[outer].corrected
                                if (point == i2 and (boundary == len(target)
                                                     or target[boundary].isspace())):
                                    mapped.add(boundary)
                                if point == i1 and (
                                    boundary == 0 or target[boundary - 1].isspace()
                                ):
                                    mapped.add(boundary)
                starts, ends = boundaries[offset], boundaries[offset + len(edits[inner].original)]
                if applied == edits[outer].corrected or any(
                    edits[outer].corrected[start:end] == edits[inner].corrected
                    for start in starts for end in ends if start <= end
                ):
                    redundant.add(inner)
                    continue
            conflicting.update((i, j))
    return [edit for i, edit in enumerate(edits) if i not in redundant | conflicting]


def _safe_surfaces(reply: TutorReply, source: str) -> TutorReply:
    edits = [checked_edit(source, c, reply.feedback_language) for c in reply.corrections
             if not _CYRILLIC.search(c.corrected)]
    edits = _nonoverlapping(source, [c for c in edits if c.original != c.corrected])
    changed = edits != reply.corrections
    note, answer = reply.note_ru, reply.reply_cs
    # Notes are another independent model surface: an empty edit explanation
    # does not make a false rule in the note safe.
    note = safe_note(source, edits, reply.feedback_language, note)
    if changed or _ASK.search(source) or _CALL.search(source) or any(
        re.search(r"\bkdybyste\b", c.corrected, re.I) for c in edits
    ):
        # Keep conversational content, replace only sentences repeating the
        # suspect rule. Czech output remains Czech even for UK/RU feedback.
        sentences = re.split(r"(?<=[.!?])\s+", answer)
        for index, sentence in enumerate(sentences):
            if (((_ASK.search(sentence) or _CALL.search(sentence))
                 and re.search(r"pád|genitiv|akuzativ|dativ", sentence, re.I))
                    or (re.search(r"\bkdyby\b", sentence, re.I)
                        and re.search(r"\bbyste\b", sentence, re.I)
                        and re.search(r"spoj|připoj|dohromady|přidej|\+", sentence, re.I))
                    or mixed_scripts(sentence)):
                samples = " ".join(f"Správný tvar: „{c.corrected}“."
                                   for c in edits if len(c.corrected) <= 160)
                if samples:
                    sentences[index] = samples
        answer = " ".join(sentences)
    return reply.model_copy(update={"corrections": edits, "note_ru": note, "reply_cs": answer})


def invalid_change(source: str, original: str, corrected: str) -> bool:
    if _BAD.search(corrected):
        return True
    if not original or source.count(original) != 1:
        return False
    return len(_BAD.findall(source.replace(original, corrected))) > len(_BAD.findall(source))


def _case_feedback(edit: Correction, source: str, reply: TutorReply) -> Correction:
    before, after = edit.original.casefold(), edit.corrected.casefold()
    if before.startswith("pod ") and re.fullmatch(r"pod [^\W\d_]+em", after):
        # Static pod + instrumental. A direction (pod stůl) takes another case.
        if re.search(r"местн\w* падеж|місцев\w* відмін|locative", edit.explanation_ru, re.I):
            explanation = {
                "ru": "Здесь «pod» обозначает место и требует творительного падежа.",
                "uk": "Тут «pod» вказує на місце й вимагає орудного відмінка.",
                "en": "Here «pod» describes location and takes the instrumental.",
            }
            return edit.model_copy(update={"explanation_ru": explanation[reply.feedback_language]})
    # Preserve the accusative only where the tutor explicitly supplied the
    # corresponding phrase. Changing only na to k would leave a broken phrase.
    if (
        before == "vzhledem na" and after == "vzhledem k"
        and source.count(edit.original) == 1 and len(reply.corrections) == 1
    ):
        tail = source.split(edit.original, 1)[1]
        group = re.match(r" (\w+é \w+)(?=[.,!?]|$)", tail)
        if group and ("s ohledem na " + group[1]).casefold() in reply.reply_cs.casefold():
            explanation = {
                "ru": "Сохрани винительный падеж после «s ohledem na».",
                "uk": "Збережи знахідний відмінок після «s ohledem na».",
                "en": "Use «s ohledem na» with the accusative.",
            }
            phrase = "S ohledem na" if edit.original[0].isupper() else "s ohledem na"
            return edit.model_copy(update={
                "corrected": phrase, "explanation_ru": explanation[reply.feedback_language]
            })
    return edit


# Restrict this fallback to explicit repair objects. With a person or no
# object the learner could be asking to be corrected (nechal jsem se opravit).
_OBJECT_REPAIR = re.compile(
    r"\b(?:jsem se nechala?|nechala? jsem se) (?:u \w+ )?(?:opravit|spravit) "
    r"(?:auto|kolo|telefon|počítač|notebook|pračku|boty|hodinky|brýle|televizi|zámek)"
    r"(?=[.!]|$)", re.I,
)


def _missing_local_edit(reply: TutorReply, source: str) -> Correction | None:
    if (reply.feedback_status != "evaluated" or reply.corrections or reply.note_ru
            or re.search(r'[„“"«»?]|neoprav|bez oprav|без исправ|без виправ|do not correct',
                         source, re.I)):
        return None
    # Singular feminine person before an explicit topic, only in a simple
    # statement. Do not extrapolate to the topic itself or an unknown ending.
    person = re.fullmatch(
        r"(?:[Zz]eptám|[Pp]tám) se ([a-záčďéěíňóřšťúůýž]+nici) na [\w ]+[.!]?",
        source.strip(),
    )
    if person and source.count(person[1]) == 1:
        edit = Correction(original=person[1], corrected=person[1][:-1] + "e")
        return edit.model_copy(update={"explanation_ru": _sample(edit, reply.feedback_language)})
    match = _OBJECT_REPAIR.search(source)
    if not match or "jsem se" not in match[0] or source.count("jsem se") != 1:
        return None
    reason = {
        "ru": "Здесь чинят вещь для тебя. Подходит «nechat si něco opravit».",
        "uk": "Тут лагодять річ для тебе. Підходить «nechat si něco opravit».",
        "en": "You are having an object repaired for you. Use «nechat si něco opravit».",
    }
    # "se" alone would match inside "jsem" in literal replacement consumers.
    return Correction(original="jsem se", corrected="jsem si",
                      explanation_ru=reason[reply.feedback_language])


def guard_agreement(reply: TutorReply, source: str, *, voice: bool = False) -> TutorReply:
    if not voice and (edit := _missing_local_edit(reply, source)):
        answer = re.sub(
            r"^(?:To je (?:dobrá|správná) věta|Věta je správná|To je správně)[.!]\s*",
            "", reply.reply_cs, count=1, flags=re.I,
        )
        if not answer.strip():
            answer = f"Tady použij „{edit.corrected}“."
        reply = reply.model_copy(update={"corrections": [edit], "reply_cs": answer})
    reply = _safe_surfaces(reply, source)
    edits = [c for c in reply.corrections if not invalid_change(source, c.original, c.corrected)]
    edits = [_case_feedback(c, source, reply) for c in edits]
    # The case of the complement is not the case of the internal noun.
    if re.search(r"\bv důsledků\b", source, re.I):
        fixed = {
            "ru": "Используй сочетание «v důsledku». После него нужен родительный падеж.",
            "uk": "Використай сталий вираз «v důsledku». Після нього потрібен родовий відмінок.",
            "en": "Use the fixed expression «v důsledku». Its complement takes the genitive.",
        }
        edits = [
            c.model_copy(update={"explanation_ru": fixed[reply.feedback_language]})
            if (c.original.casefold(), c.corrected.casefold())
            in {("důsledků", "důsledku"), ("v důsledků", "v důsledku")}
            else c
            for c in edits
        ]
    if re.search(r"\bna rozdíl s\b", source, re.I):
        frame = {
            "ru": "Используй сочетание «na rozdíl od» с родительным падежом.",
            "uk": "Використай сполучення «na rozdíl od» з родовим відмінком.",
            "en": "Use the expression «na rozdíl od» with the genitive.",
        }
        edits = [
            c.model_copy(update={"explanation_ru": frame[reply.feedback_language]})
            if c.original.casefold() == "na rozdíl s" and c.corrected.casefold() == "na rozdíl od"
            else c
            for c in edits
        ]
    removed = len(edits) != len(reply.corrections)
    answer = reply.reply_cs
    # Recover an omitted edit only when the tutor has actually supplied the
    # matching genitive, and the adjective disambiguates the intended noun.
    governed = re.search(r"\bprostřednictvím (\w+ého) (\w+)ímu\b", source, re.I)
    if (
        governed
        and not voice
        and not reply.corrections
        and reply.feedback_status == "evaluated"
        and not re.search(r'[„“"«»?]|neoprav|без исправ|без виправ|do not correct', source, re.I)
    ):
        noun = governed[2]
        fixed_noun = noun + "ího"
        if f"{governed[1]} {fixed_noun}".casefold() in answer.casefold():
            explanation = {
                "ru": "После «prostřednictvím» нужен родительный падеж всей группы.",
                "uk": "Після «prostřednictvím» уся група має стояти в родовому відмінку.",
                "en": "The whole noun phrase after «prostřednictvím» takes the genitive.",
            }
            edits.append(
                Correction(
                    original=noun + "ímu",
                    corrected=fixed_noun,
                    explanation_ru=explanation[reply.feedback_language],
                )
            )
    # Only supply an edit for an explicit, unquoted, single-target check.
    if (
        not voice
        and reply.feedback_status == "evaluated"
        and not reply.corrections
        and not edits
        and _CHECK.search(source)
        and source.count("mezi čtyřmi očima") == 1
        and not re.search(r'[„“"«»?]|\b(ne|не|not|don.t)\b|čtyřma', source, re.I)
        and len(source.split()) <= 12
    ):
        explanation = {
            "ru": "В этом выражении числительное согласуется с формой «očima».",
            "uk": "У цьому виразі числівник узгоджується з формою «očima».",
            "en": "The numeral agrees with the paired form ‘očima’ in this expression.",
        }
        edits.append(
            Correction(
                original="čtyřmi očima",
                corrected="čtyřma očima",
                explanation_ru=explanation[reply.feedback_language],
            )
        )
        answer = "V tomto spojení se říká „mezi čtyřma očima“."
    elif removed and (_BAD.search(answer) or "čtyřmi" in answer):
        match = re.search(
            r"\b(\w+[ýí]ma|čtyřma|třema|oběma) (očima|ušima|rukama|nohama)\b", source, re.I
        )
        if match:
            answer = f"Tvar „{match[0]}“ je v tomto spojení správně."
    if not removed and answer == reply.reply_cs:
        return reply.model_copy(update={"corrections": edits})
    return reply.model_copy(update={"corrections": edits, "reply_cs": answer, "note_ru": ""})


def bad_recap(text: str, ids: list[int], turns: list[dict]) -> bool:
    return bool(_BAD.search(text)) or (
        "čtyřmi" in text.casefold()
        and any(
            t["source_message_id"] in ids and "mezi čtyřma očima" in t["user_text"].casefold()
            for t in turns
        )
    )
