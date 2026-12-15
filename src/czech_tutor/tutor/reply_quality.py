"""Conservative deterministic safeguards after structural response cleanup.

This is neither a grammar corrector nor a Russian/Ukrainian classifier. When
sentence boundaries or the learner's task are ambiguous, preserve the text.
"""

import re
import unicodedata

from czech_tutor.tutor.grammar_guard import guard_agreement
from czech_tutor.tutor.repair_intent import explicitly_disputes_previous
from czech_tutor.tutor.schemas import Correction, ShortEdit, TutorReply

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


_REGISTER_ONLY_REASON = re.compile(
    r"(?:the original (?:is|uses) (?:an? )?(?:acceptable |valid )?(?:colloquial|informal) "
    r"(?:form|variant|agreement)|"
    r"исходный вариант (?:допустим в разговорной речи|разговорный)|"
    r"початковий варіант (?:допустимий у розмовному мовленні|розмовний))"
    r"[.;,]? (?:the (?:replacement|corrected form) is (?:the )?standard (?:form|equivalent)|"
    r"исправленный вариант литературный|виправлений варіант літературний)[.!]?|"
    r"(?:is )?the standard form; the original uses informal agreement[.!]?"
)
_FORMAL_REQUEST = re.compile(
    r"spisovn|\bformáln|литературн|літературн|\bформальн|\bformal\b|\bstandard Czech\b", re.I
)


def _style_only_advice(
    correction: Correction, latest_text: str = "", language: str = "ru",
) -> Correction:
    # Common Czech adjective ending before an unchanged plural. A concurrent
    # noun/case repair or an explicit standard-language task is not this contrast.
    if (re.search(r"\b\w{2,}ý\s+\w+[yeě]\b", correction.original, re.I)
            and (re.search(r"ý\s+\w+y\b", correction.original)
                 or re.search(r"множественн|множин|\bplural\b", correction.explanation_ru, re.I))
            and re.sub(r"ý(?=\s+\w+[yeě]\b)", "é", correction.original, count=1)
            == correction.corrected
            and not _FORMAL_REQUEST.search(latest_text)):
        reason = {
            "ru": "В разговорной речи здесь встречается -ý. В литературной форме пишут -é.",
            "uk": "У розмовній мові тут трапляється -ý. У літературній формі пишуть -é.",
            "en": "You may hear -ý in everyday speech. The standard form here ends in -é.",
        }[language]
        return correction.model_copy(update={"kind": "advice", "explanation_ru": reason})
    # This checks the model's stated reason, not Czech grammar or preferred synonyms.
    reason = " ".join(_QUOTED.sub(" ", correction.explanation_ru).casefold().split())
    if correction.kind == "error" and (
        # Code switching can be translated helpfully without making it a
        # Czech grammar error or feeding it into error-based practice.
        (re.fullmatch(r"[а-яіїєґё\s,.'’!?-]+", correction.original, re.I)
         and re.search(r"[а-яіїєґё]{2}", correction.original, re.I)
         and re.search(r"[a-záčďéěíňóřšťúůýž]", correction.corrected, re.I))
        or _STYLE_ONLY_REASON.fullmatch(reason)
        or (_REGISTER_ONLY_REASON.fullmatch(reason) and not _FORMAL_REQUEST.search(latest_text))
    ):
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


def _wrong_explanation_language(text: str, language: str, examples: tuple[str, ...] = ()) -> bool:
    prose = _QUOTED.sub(" ", text)
    for example in examples:
        if example:
            prose = prose.replace(example, " ")
    # Script evidence is intentionally narrow. RU and UK cannot safely be
    # separated this way, and unquoted Czech examples can resemble prose.
    latin = re.findall(r"[^\W\d_]+", prose)
    latin = [word for word in latin if all("LATIN" in unicodedata.name(c, "") for c in word)]
    cyrillic = re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]+", prose)
    if language == "en":
        return len(cyrillic) >= 2 or bool(re.search(
            r"\b(?:použij|používá|protože|potřebuje|předložka|předložce|správn[ýáé]|"
            r"množné|jednotné|vyjádřit|koncovku|podstatné|sloveso)\b", prose, re.I
        ))
    return _clearly_latin_prose(text, examples) or (
        bool(cyrillic) and len(latin) >= 2
        and (bool(re.search(r"[čřěůČŘĚŮ]", prose))
             or bool(re.search(r"\b(?:use|the|because|must|should|form|requires)\b", prose, re.I)))
    )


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


def _separate_spelling(reply: TutorReply) -> TutorReply:
    """Only reclassify explicit accent explanations, never infer from spelling alone."""
    edits = []
    marks = list(reply.diacritics)
    for edit in reply.corrections:
        if (
            edit.kind == "error"
            and edit.original.isalpha()
            and all("LATIN" in unicodedata.name(c, "") for c in edit.original)
            and all("LATIN" in unicodedata.name(c, "") for c in edit.corrected)
            and edit.original.casefold() != "rada"
            and len(edit.original) > 3
            and edit.corrected != edit.original
            and "".join(
                c for c in unicodedata.normalize("NFD", edit.corrected)
                if not unicodedata.combining(c)
            ) == "".join(
                c for c in unicodedata.normalize("NFD", edit.original)
                if not unicodedata.combining(c)
            )
            and re.search(
                r"диакрит|діакрит|diacritic|accent mark|spelled with [áčďéěíňóřšťúůýž]\b",
                edit.explanation_ru,
                re.I,
            )
            and not re.search(
                r"падеж|відмін|склон|узгод|согласован|\bcase\b|родов|множеств|множин|"
                r"plural|singular|gender|agreement|declension|genitive|dative|accusative|"
                r"instrumental|locative|nominative|vocative|tense|pronoun|займен|местоимен|"
                r"лексич|значени|значенн|meaning|lexical",
                edit.explanation_ru, re.I,
            )
        ):
            mark = ShortEdit(original=edit.original, corrected=edit.corrected)
            if mark not in marks:
                marks.append(mark)
        else:
            edits.append(edit)
    return reply.model_copy(update={"corrections": edits, "diacritics": marks})


def _unrequested_informal_address(edit: Correction, source: str) -> bool:
    """A standalone polite question does not require switching to singular ty."""
    if not edit.original.endswith("?") or re.search(
        r"\b(?:tyk\w*|vyk\w*|neformáln\w*|неформальн\w*|informal\w*)\b", source, re.I,
    ):
        return False
    if source.count(edit.original) != 1:
        return False
    question = re.split(r"[.!?]", source.partition(edit.original)[0])[-1] + edit.original
    if re.search(r"\bty\b", question, re.I):
        return False
    if not re.search(r"\b(?:ты|ти|ty|tykání|informal)\b", edit.explanation_ru, re.I):
        return False
    informal = re.sub(r"\b(\w+[íá])te\b", r"\1š", edit.original, count=1, flags=re.I)
    return informal != edit.original and informal == edit.corrected


def _changes_deadline(edit: Correction, source: str) -> bool:
    """An object to be confirmed by a deadline need not start a date range."""
    if not edit.original or source.count(edit.original) != 1:
        return False
    before, _, after = source.partition(edit.original)
    old = before + edit.original + after
    new = before + edit.corrected + after
    match = re.search(r"\b(?:potvrzení|schválení|rezervaci|objednání|domluvení)\s+(\w+)\s+do\s+\w+",
                      old, re.I)
    return bool(match and old[:match.start(1)] + "od " + old[match.start(1):] == new)


def _withdrawn(original: str, text: str) -> bool:
    """Only unambiguous edits directly followed by a spoken retraction."""
    if not original or text.count(original) != 1:
        return False
    suffix = text.partition(original)[2]
    return bool(re.match(r"\s*[,–—]\s*(?:vlastně ne|teda ne|tedy ne)\s*[,–—]\s*\w", suffix, re.I))


def enforce_reply_quality(
    reply: TutorReply,
    latest_text: str,
    *,
    answer_length: str,
    language_level: str | None = None,
    voice: bool = False,
) -> TutorReply:
    """Normalize clearly invalid feedback without generating linguistic claims."""
    if not voice:
        reply = _separate_spelling(reply)
    reply = guard_agreement(reply, latest_text, voice=voice)
    supported = [
        c for c in reply.corrections if not _changes_deadline(c, latest_text)
        and not _unrequested_informal_address(c, latest_text)
        and not _withdrawn(c.original, latest_text)
        and not (", " in c.original and not _ASSESSMENT_REQUEST.search(latest_text)
                 and c.original.replace(", ", ". ", 1).casefold() == c.corrected.casefold())
    ]
    if len(supported) != len(reply.corrections):
        reply = reply.model_copy(update={"corrections": supported, "note_ru": ""})
    hint = {"uk": "Порівняй початковий і виправлений варіанти.",
            "en": "Compare the original and corrected versions.",
            "ru": "Сравни исходный и исправленный варианты."}[reply.feedback_language]
    corrections = [
        correction.model_copy(update={"explanation_ru": hint})
        if _wrong_explanation_language(
            correction.explanation_ru, reply.feedback_language,
            (correction.original, correction.corrected)
        )
        else correction
        for correction in (_style_only_advice(c, latest_text, reply.feedback_language)
                           for c in reply.corrections)
    ]
    note = (
        ""
        if _wrong_explanation_language(reply.note_ru, reply.feedback_language)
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
