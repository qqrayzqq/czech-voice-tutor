"""Draft content and conservative grading. Never send text to a provider."""

import json
import re
import unicodedata
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from czech_tutor.tutor.feedback_service import translation_texts
from czech_tutor.tutor.schemas import ReplyFeedback
from czech_tutor.tutor.translation import TranslationSelection, resolve_selection, sentence_ranges

TOPICS = json.loads(Path(__file__).with_name("catalog.json").read_text())
ENTRIES = {e["id"]: e for t in TOPICS for e in t["entries"]}
PRAGUE = ZoneInfo("Europe/Prague")
LANGS = ("ru", "uk", "en")
FIRST = "A2.01.1"
# Only explicit editorial aliases. Two identical spellings can have different senses.
ALIASES = {
    "A1.08.w": "A1.08.1",
    "A1.11.e": "A1.08.4",
    "A2.01.p": FIRST,
    "B1.01.p": "B1.01.2",
    "B2.01.w": "B2.01.1",
    "B2.01.p": "B2.01.2",
    "C2.01.w": "C2.01.1",
    "C2.01.p": "C2.01.2",
}
SAMPLE = ENTRIES[FIRST]["example_cs"]
LEXICON = {
    "vlakem": ("поездом", "поїздом", "by train"),
    "dvě a půl hodiny": ("два с половиной часа", "дві з половиною години", "two and a half hours"),
    "přesunout schůzku": ("перенести встречу", "перенести зустріч", "reschedule a meeting"),
    "dvě jízdenky": ("два билета", "два квитки", "two tickets"),
    "potřebuji": ("мне нужно", "мені потрібно", "I need"),
    "se": ("возвратная частица", "зворотна частка", "reflexive particle"),
    "lékaři": ("врачу", "лікарю", "doctor"),
    "lékař": ("врач", "лікар", "doctor"),
    "k lékaři": ("к врачу", "до лікаря", "to the doctor"),
    "objednat": ("записать", "записати", "book"),
    "se objednat": tuple(ENTRIES[FIRST]["translation"][k] for k in LANGS),
    "objednat se": tuple(ENTRIES[FIRST]["translation"][k] for k in LANGS),
    "potřebuji se objednat k lékaři": tuple(
        ENTRIES[FIRST]["example_translation"][k] for k in LANGS
    ),
    "potřebuji se objednat": ("мне нужно записаться", "мені потрібно записатися", "I need to book"),
    "se objednat k lékaři": (
        "записаться к врачу",
        "записатися до лікаря",
        "make a doctor's appointment",
    ),
    "přijdu 12. ledna": ("приду 12 января", "прийду 12 січня", "I will come on 12 January"),
    "12. ledna": ("12 января", "12 січня", "12 January"),
}


class Problem(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


def require(ok, status=422, code="invalid_input"):
    if not ok:
        raise Problem(status, code)


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def key(text: str) -> str:
    return normalized(text).rstrip(".?!…").strip()


def entry(id, lang, audio):
    item = ENTRIES.get(id)
    require(item, 404, "not_found")
    language = lang if lang in item["translation"] else "ru"
    return dict(
        id=id,
        language=language,
        full=item["full"],
        target_cs=item["target_cs"],
        translation=item["translation"][language],
        example_cs=item["example_cs"],
        example_translation=item["example_translation"][language],
        prompt=item.get("prompt", item["translation"])[language],
        grammar=item["grammar"],
        audio_available=item["target_cs"] in audio,
        draft=True,
    )


def catalog(lang, audio):
    return {
        "topics": [
            dict(
                id=t["id"],
                level=t["id"][:2],
                draft=True,
                name=t["name"].get(lang, t["name"]["ru"]),
                entries=[entry(e["id"], lang, audio) for e in t["entries"]],
            )
            for t in TOPICS
        ]
    }


def card_example(text: str, start: int, end: int, context: str | None) -> str:
    """Use a complete quoted sentence only when it contains the whole selection."""
    for match in re.finditer(r'„[^“”]*[“”]|“[^”]*”|«[^»]*»|"[^"\n]*"', text):
        if match.start() < start and end < match.end():
            quote = match.group()[1:-1]
            for sentence in sentence_ranges(quote):
                left = match.start() + 1 + sentence.start
                right = match.start() + 1 + sentence.end
                candidate = quote[sentence.start:sentence.end]
                # A quoted word or fragment is not a standalone usage example.
                if (left <= start < end <= right and re.search(r"[.!?]$", candidate)
                        and len(candidate.split()) >= 2):
                    return candidate
    return context or text


def draft(
    feedback: ReplyFeedback,
    selection: TranslationSelection,
    lang: str,
    audio: dict[str, bytes],
    *,
    dictionary_form: bool = True,
):
    text = translation_texts(feedback).get(selection.source)
    usable = feedback.feedback_status == "evaluated" or (
        selection.source == "reply" and feedback.feedback_status == "not_evaluated"
    )
    require(text and usable, 404, "not_found")
    try:
        start, end, context = resolve_selection(text, selection)
    except ValueError:
        raise Problem(422, "invalid_selection") from None
    fragment = text[start:end]
    token = key(fragment)
    canonical = token in ("se objednat", "objednat se") and (
        "k lékaři" in text or selection.source.endswith(".corrected")
    )
    target = "objednat se" if canonical else fragment
    if dictionary_form and token == "lékaři" and text[:start].endswith("k "):
        target = token = "lékař"
    meaning = LEXICON.get(token, ("", "", ""))[LANGS.index(lang)]
    return dict(
        fragment=fragment,
        target_cs=target,
        translation=meaning,
        language=lang,
        example_cs=card_example(text, start, end, context),
        entry_id=FIRST if canonical else None,
        audio_available=canonical and "objednat se" in audio,
    )


# Only alternatives that express the same sense. Keep unrelated homographs distinct.
_QUIZ_VARIANTS = (
    ("děkuju", "děkuji"),
    ("moct", "moci"),
    ("jinými slovy", "jinak řečeno"),
    ("náplň práce", "pracovní náplň"),
)


def quiz_prompt(card):
    # Old supplementary imports are personal cards. Clarify a published ambiguous
    # cue at question time without modifying the saved translation or its history.
    cue = card["translation"]
    return {
        ("odjezd", "отправление"): "отправление поезда",
        ("odjezd", "відправлення"): "відправлення поїзда",
        ("zásilka", "отправление"): "почтовое отправление",
        ("zásilka", "відправлення"): "поштове відправлення",
        ("odpoledne", "після обіду"): "у другій половині дня",
        ("po obědě", "після обіду"): "після обіду (після їжі)",
    }.get((key(card["target_cs"]), key(cue)), cue)


def check_word(answer, target):
    actual, expected = key(answer), key(target)
    accepted = next((pair for pair in _QUIZ_VARIANTS if expected in pair), (expected,))
    if actual and actual in accepted:
        return "correct"
    if {actual, expected} == {"byt", "být"}:
        return "incorrect"

    def basic(value):
        return "".join(
            c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c)
        )

    if actual and any(basic(actual) == basic(form) for form in accepted):
        return "diacritics"
    return "incorrect"


def scene_result(answer, card):
    actual = key(answer)
    if actual in ("", "nevím", "nevim", "?"):
        return "miss"
    if key(card["target_cs"]) == "objednat se":
        if re.fullmatch(
            r"(?:dobrý den[, ]+)?(?:(?:potřebuji|potřebuju|chci|"
            r"(?:chtěl|chtěla) bych|můžu) se objednat|"
            r"rád bych se objednal|ráda bych se objednala)"
            r"(?: k (?:lékaři|lékařce|zubaři|zubařce|vám))?"
            r"(?: na (?:pondělí|úterý|středu|čtvrtek|pátek|kontrolu))?",
            actual,
        ):
            return "target_unassisted"
        if re.fullmatch(r"máte (?:v úterý |v pátek )?(?:volno|místo|volný termín)", actual):
            return "alternative_ok"
        if actual in ("chci objednat k lékaři", "potřebuji objednat k lékaři"):
            return "miss"
        return "needs_review"
    # For uncurated patterns we can only offer comparison with the saved example.
    return "needs_review"


def schedule(card, grade: str, now: datetime):
    local = now.astimezone(PRAGUE).date()
    failures = card["failures"] if card["failure_day"] == str(local) else 0
    if grade == "again":
        phase = "learning" if card["phase"] in ("new", "learning") else "relearning"
        step = -1
        failures += 1
        days = 1 if failures > 1 else 0
    else:
        phase = "review"
        step = max(0, min(4, card["step"] + {"hard": 0, "good": 1, "easy": 2}[grade]))
        days = (1, 3, 7, 14, 30)[step]
    due = (
        datetime.combine(local + timedelta(days=days), time(8), PRAGUE).astimezone(UTC)
        if days
        else now + timedelta(minutes=10)
    )
    return dict(
        phase=phase,
        step=step,
        failures=failures,
        failure_day=str(local),
        due_at=due.isoformat(),
        last_grade=grade,
    )
