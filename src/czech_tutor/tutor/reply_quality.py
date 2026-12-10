"""Conservative deterministic safeguards after structural response cleanup.

This is neither a grammar corrector nor a Russian/Ukrainian classifier. When
sentence boundaries or the learner's task are ambiguous, preserve the text.
"""

import re
import unicodedata

from czech_tutor.tutor.repair_intent import explicitly_disputes_previous
from czech_tutor.tutor.schemas import Correction, TutorReply

_QUOTED = re.compile(r'«[^»]*»|„[^“]*“|“[^”]*”|"[^"\n]*"|`[^`]*`|\'[^\'\n]*\'')
# Match the tutor's stock UI direction only at a sentence boundary.
_REVIEW_NOTICE = re.compile(
    r'(?:^|(?<=[.!?“”»"])\s+)(?:oprav[uy] najdeš v (?:přehledu|rozboru)|'
    r"v (?:přehledu|rozboru) najdeš oprav[uy])(?:[.!](?=\s|$)|$)",
    re.IGNORECASE,
)
_COUNT_INTRO = re.compile(
    r"^(?:Našel|Našla) jsem (?P<count>\d+|jednu|dvě|tři|čtyři|pět|šest|sedm|osm|devět|deset) "
    r"(?:gramatick(?:ou|é|ých) )?chyb(?:u|y)?\.(?=\s|$)"
)
_NUMBERS = dict(
    zip(
        ("jednu", "dvě", "tři", "čtyři", "pět", "šest", "sedm", "osm", "devět", "deset"),
        range(1, 11),
        strict=True,
    )
)
_ABBREVIATIONS = frozenset(
    (
        "ing",
        "mgr",
        "bc",
        "dr",
        "mudr",
        "phdr",
        "doc",
        "prof",
        "např",
        "tzn",
        "tj",
        "tzv",
        "č",
        "str",
        "odst",
        "ul",
        "hod",
        "min",
        "resp",
        "atd",
        "apod",
    )
)
_SPECIAL_TASK = re.compile(
    r"přelož|překlad|перевед|перевести|переклад|переклади|\btranslat|"
    r"цитир|цитат|процит|\bcituj\b|\bcitaci\b|\bquot|\bkód|\bkódu\b|\bcode\b|код[ау]?\b",
    re.IGNORECASE,
)
_LENGTH_OVERRIDE = re.compile(
    r"delší|podrobn|stručně|krátce|подробн|коротко|кратко|детальн|коротше|"
    r"\bin detail\b|\bbriefly\b|\blonger\b",
    re.IGNORECASE,
)
_SENTENCE_REQUEST = re.compile(
    r"\b(?:\d+|jednu|dvě|tři|čtyři|pět|šest|sedm|osm|devět|deset|"
    r"jedné|dvou|třech|čtyřech|pěti|šesti|sedmi|osmi|devíti|deseti|"
    r"одн[оуе]|дв[аеі]|три|четыре|чотири|пять|п['’]ять|шесть|шість|"
    r"семь|сім|восемь|вісім|девять|дев['’]ять|десять|"
    r"двух|трех|трёх|четырех|четырёх|пяти|шести|семи|восьми|девяти|десяти|"
    r"двох|трьох|чотирьох|п['’]яти|семи|восьми|дев['’]яти|"
    r"one|two|three|four|five|six|seven|eight|nine|ten)\s*"
    r"(?:(?:jednoduch\w*|stručn\w*|krátk\w*|prost\w*|прост\w*|корот\w*|simple|short|brief)\s+){0,2}"
    r"(?:vět\w*|otáz\w*|příklad\w*|bod\w*|предложени\w*|вопрос\w*|пример\w*|пункт\w*|"
    r"речен\w*|запитан\w*|приклад\w*|sentences?|questions?|examples?|points?)\b",
    re.IGNORECASE,
)
_REQUEST_VERB = re.compile(
    r"napiš|napište|odpověz|odpovězte|vysvětli|prosím|chci|dej mi|"
    r"ответь|отвечай|напиши|объясни|поясни|пожалуйста|хочу|відповідай|будь ласка|"
    r"\banswer\b|\bwrite\b|\bexplain\b|\bplease\b",
    re.IGNORECASE,
)
_DEPENDENT_TAIL = re.compile(
    r"\b(?:ale|avšak|však|jen|pouze|pokud|když|jestli|bez|nicméně|pozor|"
    r"nikdy|ne\w*|závisí|záleží|podmín\w*|výjim\w*)\b",
    re.IGNORECASE,
)
_NON_NEGATIVE_NE = frozenset(
    (
        "nebo",
        "než",
        "nejlépe",
        "nejlepší",
        "nejsnazší",
        "nejvíc",
        "nejvíce",
        "nejméně",
        "nejbližší",
        "největší",
        "nejmenší",
        "nejdřív",
        "nejdříve",
    )
)
_ASSESSMENT_REQUEST = re.compile(
    r"zkontroluj|oprav|gramatik|chyby|проверь|исправь|перевір|помил|\bcheck\b|\bcorrect\b",
    re.IGNORECASE,
)
_UNQUALIFIED_PRAISE = re.compile(
    r"(?:Dobře, přesně takovou větu můžeš použít|(?:Věta|To) je správn(?:ě|á))[.!]?",
    re.IGNORECASE,
)


_STYLE_ONLY_REASON = re.compile(
    r"(?:(?:в этом (?:значении|контексте) )?естественнее сказать|"
    r"(?:у цьому (?:значенні|контексті) )?природніше сказати|"
    r"так звучит естественнее|так звучить природніше|"
    r"оба варианта (?:допустимы|правильные|правильны)|"
    r"обидва варіанти (?:допустимі|правильні)|"
    r"both (?:variants|forms|options) are (?:acceptable|correct|valid)|"
    r"(?:this|that|it) sounds more natural|(?:in this (?:context|meaning),? )?"
    r"(?:it is|it[’']s) more natural to say)\s*:?[.!]?"
)


def _style_only_advice(correction: Correction) -> Correction:
    # This checks the model's stated reason, not Czech grammar or preferred synonyms.
    reason = " ".join(_QUOTED.sub(" ", correction.explanation_ru).casefold().split())
    if correction.kind == "error" and _STYLE_ONLY_REASON.fullmatch(reason):
        return correction.model_copy(update={"kind": "advice"})
    return correction


def _clearly_latin_prose(text: str, examples: tuple[str, ...] = ()) -> bool:
    """Detect only Latin prose outside examples, retaining uncertain languages."""
    prose = _QUOTED.sub(" ", text)
    for example in examples:
        if example:
            prose = prose.replace(example, " ")
    letters = [char for char in prose if char.isalpha()]
    if not letters or any("LATIN" not in unicodedata.name(char, "") for char in letters):
        return False
    return len(re.findall(r"[^\W\d_]+", prose)) >= 2


def _has_explicit_task(latest_text: str) -> bool:
    if _SPECIAL_TASK.search(latest_text) or _LENGTH_OVERRIDE.search(latest_text):
        return True
    count = _SENTENCE_REQUEST.search(latest_text)
    return bool(count and (_REQUEST_VERB.search(latest_text) or count.start() == 0))


def _sentence_ends(text: str) -> list[int] | None:
    """Find unambiguous complete prose sentences without splitting examples."""
    if any(marker in text for marker in ("`", "...", "…", "'", "’", "‚", "‘")):
        return None
    if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s", text):
        return None
    stack: list[str] = []
    opening = {"«": "»", "„": "“", "“": "”", '"': '"', "(": ")", "[": "]"}
    ends: list[int] = []
    for index, char in enumerate(text):
        if stack and char == stack[-1]:
            stack.pop()
            continue
        if char in opening:
            stack.append(opening[char])
            continue
        if stack or char not in ".!?":
            continue
        if char == ".":
            if (
                index
                and index + 1 < len(text)
                and text[index - 1].isdigit()
                and text[index + 1].isdigit()
            ):
                continue
            previous = re.search(r"([^\W\d_]+)$", text[:index])
            if previous:
                token = previous.group()
                if token.lower() in _ABBREVIATIONS or (len(token) == 1 and token.isupper()):
                    continue
        end = index + 1
        while end < len(text) and text[end] in "!?":
            end += 1
        if end < len(text) and not text[end].isspace():
            continue
        following = text[end:].lstrip()
        if not following or following[0].isupper():
            if not ends or end != ends[-1]:
                ends.append(end)
    if stack or not ends or text[ends[-1] :].strip():
        return None
    return ends


def _limit_ordinary_reply(text: str, latest_text: str, answer_length: str) -> str:
    limit = {"short": 2, "medium": 5, "long": 6}.get(answer_length)
    if limit is None or _has_explicit_task(latest_text):
        return text
    ends = _sentence_ends(text)
    if ends is None or len(ends) <= limit:
        return text
    if (
        len(ends) == limit + 1
        and text.rstrip().endswith("?")
        and text[: ends[0]].strip().casefold().rstrip(".!") in {"ahoj", "dobrý den", "dobrý večer"}
    ):
        return text[ends[0] :].lstrip()
    for index in range(limit, len(ends)):
        qualifiers = _DEPENDENT_TAIL.finditer(text[ends[index - 1] : ends[index]])
        if any(match.group().casefold() not in _NON_NEGATIVE_NE for match in qualifiers):
            return text
    return text[: ends[limit - 1]].rstrip()


def enforce_reply_quality(
    reply: TutorReply,
    latest_text: str,
    *,
    answer_length: str,
    language_level: str | None = None,
) -> TutorReply:
    """Normalize clearly invalid feedback without generating linguistic claims."""
    hint = (
        "Порівняй початковий і виправлений варіанти."
        if reply.feedback_language == "uk"
        else "Сравни исходный и исправленный варианты."
    )
    corrections = [
        correction.model_copy(update={"explanation_ru": hint})
        if reply.feedback_language != "en"
        and _clearly_latin_prose(
            correction.explanation_ru, (correction.original, correction.corrected)
        )
        else correction
        for correction in map(_style_only_advice, reply.corrections)
    ]
    note = (
        ""
        if reply.feedback_language != "en" and _clearly_latin_prose(reply.note_ru)
        else reply.note_ru
    )
    text = reply.reply_cs
    error = next((item for item in corrections if item.kind == "error"), None)
    if (
        error is not None
        and not _SPECIAL_TASK.search(latest_text)
        and _UNQUALIFIED_PRAISE.fullmatch(text.strip())
    ):
        text = f"Můžeš říct „{error.corrected}“."
    if (
        reply.feedback_status == "evaluated"
        and not _SPECIAL_TASK.search(latest_text)
        and (corrections or _ASSESSMENT_REQUEST.search(latest_text))
        and (intro := _COUNT_INTRO.match(text))
    ):
        count_text = intro.group("count")
        count = (
            (count_text.lstrip("0") or "0") if count_text.isdigit() else str(_NUMBERS[count_text])
        )
        errors = sum(correction.kind == "error" for correction in corrections)
        if count != str(errors):
            text = text[intro.end() :].lstrip()
    if _REVIEW_NOTICE.search(text):
        quotes = [quote.span() for quote in _QUOTED.finditer(text)]
        cleaned = _REVIEW_NOTICE.sub(
            lambda match: (
                match[0] if any(start <= match.start() < end for start, end in quotes) else ""
            ),
            text,
        ).strip()
        if cleaned or not _SPECIAL_TASK.search(latest_text):
            text = cleaned
    if not text:
        if corrections:
            text = f"Můžeš říct „{corrections[0].corrected}“."
        else:
            proofreading = _ASSESSMENT_REQUEST.search(latest_text)
            text = "Podívejme se na text." if proofreading else "Rozumím."
    # CEFR complexity cannot be safely repaired by slicing words or clauses.
    # language_level is accepted for the common profile-aware service API.
    text = _limit_ordinary_reply(text, latest_text, answer_length)
    return reply.model_copy(
        update={
            "reply_cs": text,
            "note_ru": note,
            "corrections": corrections,
            "replaces_previous": reply.replaces_previous
            and explicitly_disputes_previous(latest_text),
        }
    )
