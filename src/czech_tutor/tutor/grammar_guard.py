"""Protect Czech paired instrumentals from over-regularization."""

import re

from czech_tutor.tutor.schemas import Correction, TutorReply

_BAD = re.compile(r"\b(\w+ými|vlastními|čtyřmi|třemi|oběmi)\s+(očima|ušima|rukama|nohama)\b", re.I)
_CHECK = re.compile(r"\b(zkontroluj|oprav|проверь|исправь|перевір|виправ|check|correct)\b", re.I)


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


def guard_agreement(reply: TutorReply, source: str, *, voice: bool = False) -> TutorReply:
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
