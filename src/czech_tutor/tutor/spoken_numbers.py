"""Handle cardinal numbers rendered as digits in Czech speech transcripts."""

import re

from czech_tutor.tutor.schemas import Correction

_CARDINALS = {
    "1": "jeden jedna jedno jednu jednoho jedné jednomu jednom jedním jednou",
    "2": "dva dvě dvou dvěma",
    "3": "tři tří třech třem třemi",
    "4": "čtyři čtyř čtyřech čtyřem čtyřmi",
    "5": "pět pěti", "6": "šest šesti", "7": "sedm sedmi",
    "8": "osm osmi", "9": "devět devíti", "10": "deset deseti",
}
_DIGIT = {word: digit for digit, forms in _CARDINALS.items() for word in forms.split()}

# Common nominative/accusative plurals in travel conversations. Other counts and
# cases are left to the contextual correction from the model.
_TWO = {
    "jízdenky": "dvě", "vstupenky": "dvě", "zastávky": "dvě", "hodiny": "dvě",
    "místa": "dvě", "lístky": "dva", "vlaky": "dva", "dny": "dva",
}


def count_words_as_digits(text: str) -> str:
    return re.sub(r"\b\w+\b", lambda m: _DIGIT.get(m[0], m[0]), text.casefold())


def _genitive_count(edit: Correction) -> re.Match[str] | None:
    # The ASR digit hides grammatical case. Only the changed noun is evidence.
    count = re.fullmatch(r"(do|od|bez|z) (\d+) (\w+)", edit.original, re.I)
    if count and re.fullmatch(
        re.escape(count[1] + " " + count[2]) + r" \w+", count_words_as_digits(edit.corrected), re.I,
    ) and count[3].casefold() != edit.corrected.split()[-1].casefold():
        return count
    return None


def blames_hidden_numeral(text: str, edit: Correction) -> bool:
    return bool(_genitive_count(edit) and re.search(
        r"\b(?:(?:změň|oprav|změnit|opravit) (?:i |také |ještě )?(?:tvar )?číslovk\w+|"
        r"(?:špatn|nesprávn)\w+ číslovk\w+|číslovk\w+ je (?:špatně|chybná))\b", text, re.I,
    ))


def spoken_count_edit(
    edit: Correction, transcript: str, language: str = "ru",
) -> Correction | None:
    original, corrected = edit.original, edit.corrected
    if re.search(r"\d", original) and count_words_as_digits(corrected) == original.casefold():
        return None

    if count := _genitive_count(edit):
        noun = corrected.split()[-1]
        why = {
            "ru": f"После «{count[1]}» нужен родительный падеж. Здесь — «{noun}».",
            "uk": f"Після «{count[1]}» потрібен родовий відмінок. Тут — «{noun}».",
            "en": f"Use the genitive after “{count[1]}”. Here the noun is “{noun}”.",
        }[language]
        return edit.model_copy(update={"explanation_ru": why})

    # The model can select the noun alone or leave the ASR digit in its edit.
    noun_edit = re.fullmatch(r"(?:2\s+)?(\w+)", original)
    replacement = re.fullmatch(r"(?:(?:2|dva|dvě)\s+)?(\w+)", corrected)
    if not noun_edit or not replacement:
        return edit
    plural = replacement[1].casefold()
    if plural not in _TWO:
        return edit
    noun = noun_edit[1]
    matches = list(re.finditer(r"(?<![\w.,:/+−-])2\s+" + re.escape(noun) + r"\b", transcript))
    if len(matches) != 1 or (original == noun and transcript.count(noun) != 1):
        return edit
    if noun.casefold() == plural:
        return None
    return edit.model_copy(update={
        "original": matches[0][0], "corrected": f"{_TWO[plural]} {plural}",
    })
