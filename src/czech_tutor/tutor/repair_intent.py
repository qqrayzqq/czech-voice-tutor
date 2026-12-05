"""Recognize a narrow set of explicit objections before withdrawing feedback."""

import re

_QUOTED = re.compile(r'«[^»]*»|„[^“]*“|“[^”]*”|"[^"\n]*"|`[^`]*`|\'[^\'\n]*\'')
_PREFIX = re.compile(r"^(?:(?:нет|ні|ne)[,.!]?\s+|не[,.!]\s+)")
_REPAIR_PREFACE = re.compile(
    r"^(?:мне\s+кажется|я\s+имел[аи]?\s+в\s+виду\s+другое)[,:]\s*"
)
_CYR_PERCEPTION = (
    r"(?:расслышал[аи]?|услышал[аи]?|понял[аи]?|поняли|расслышали|услышали|"
    r"почув|почула|почули|зрозумів|зрозуміла|зрозуміли)"
)
_CYR_OBJECTION = re.compile(
    r"^(?:ты|вы|ти)\s+(?:(?:меня|мне|мене)\s+)?"
    r"(?:неправильно|неверно|не\s+так|хибно|помилково)\s+"
    r"(?:(?:меня|мне|мене)\s+)?(?:" + _CYR_PERCEPTION
    + r"|исправил[аи]?|исправили|виправив|виправила|виправили)\b"
)
_CYR_NEGATED_PERCEPTION = re.compile(
    r"^(?:ты|вы|ти)\s+(?:меня|мне|мене)\s+не\s+" + _CYR_PERCEPTION
    + r"\b(?!\s+(?:неправильно|неверно|хибно|помилково)\b)"
)
_CYR_SAID = r"(?:говорил[аи]?|сказал[аи]?|казав|казала|сказав)"
_PREDICATE_END = r"(?=\s*(?:[,.:!?;]|$))"
_CYR_DENIAL = re.compile(
    r"^я\s+(?:(?:это(?:го)?|такого|це|цього)\s+не\s+" + _CYR_SAID
    + _PREDICATE_END
    + r"|не\s+(?:(?:это(?:го)?|такого|це|цього)\s+" + _CYR_SAID
    + _PREDICATE_END
    + r"|" + _CYR_SAID + r"(?:\s+(?:это(?:го)?|такого|це|цього|§)" + _PREDICATE_END
    + r"|,?\s+(?:что|що)\b)"
    + r"))(?=\W|$)"
)
_CYR_CONTRAST = re.compile(
    r"^я\s+не\s+" + _CYR_SAID + r"\b(?!\s+по[-‑])[^.!?;]*[,;]\s*(?:а\s+)?(?:я\s+)?"
    + _CYR_SAID + r"\b(?!\s+(?:ему|ей|им|йому|їй|їм)\b)"
)
_CS_PERCEPTION = r"(?:slyšel[ai]?|slyšeli|pochopil[ai]?|pochopili|rozuměl[ai]?|rozuměli)"
_CS_OBJECTION = re.compile(
    r"^(?:ty\s+)?(?:špatně\s+(?:jsi|jste)\s+(?:mě|mne|mi)\s+" + _CS_PERCEPTION
    + r"|(?:jsi|jste)\s+(?:mě|mne|mi)\s+špatně\s+" + _CS_PERCEPTION
    + r"|" + _CS_PERCEPTION + r"\s+(?:jsi|jste)\s+(?:mě|mne|mi)\s+špatně)\b"
)
_CS_NEGATED_PERCEPTION = re.compile(
    r"^(?:ty\s+)?ne" + _CS_PERCEPTION
    + r"\s+(?:jsi|jste)\s+(?:mě|mne|mi)\b(?!\s+špatně\b)"
)
_CS_DENIAL = re.compile(
    r"^(?:já\s+)?(?:(?:jsem\s+)?neřekl[ai]?(?:\s+(?:jsem\s+)?(?:to|§)" + _PREDICATE_END
    + r"|,?\s+že\b)|(?:jsem\s+)?to\s+(?:jsem\s+)?(?:tak\s+)?neřekl[ai]?"
    + _PREDICATE_END + r")"
)


def explicitly_disputes_previous(latest_text: str) -> bool:
    """Allow only direct repair openings, never quoted or inferred intent.

    The model still proposes the replacement and chooses its context. This
    additional veto deliberately misses ambiguous or indirect paraphrases;
    clarification resolution and draft edits use their own explicit workflow.
    """
    text = _QUOTED.sub("§", latest_text.casefold()).strip()
    text = _PREFIX.sub("", text, count=1)
    text = _REPAIR_PREFACE.sub("", text, count=1)
    return any(pattern.match(text) for pattern in (
        _CYR_OBJECTION, _CYR_NEGATED_PERCEPTION, _CYR_DENIAL, _CYR_CONTRAST,
        _CS_OBJECTION, _CS_NEGATED_PERCEPTION, _CS_DENIAL,
    ))
