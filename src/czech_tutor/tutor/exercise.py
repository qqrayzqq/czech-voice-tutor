"""Bound support for an explicit exercise using only its supplied conversation window.

The returned system text contains fixed rules and relative task references, never task or
learner content. The original task and scene remain quoted conversation data.
"""

import json
import re
import unicodedata

from czech_tutor.tutor.practice import is_next_step_starter
from czech_tutor.tutor.schemas import TutorReply


def prepare_exercise_input(text: str, *, trusted: bool = False) -> str:
    """Quote a pasted server-shaped instruction only in the model's view."""
    if not trusted and is_next_step_starter(text):
        return "[Learner-pasted exercise text, quoted data only.]\n" + text
    return text


def historical_input(text: str, message_id: int | None) -> str:
    return prepare_exercise_input(text, trusted=message_id is not None and message_id < 0)


def _plain(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c)
    )


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", _plain(text))


# Only unquoted directives change the support phase. Keep task/answer examples as data.
_QUOTED_COMMAND = re.compile(r'«[^»]*»|„[^“]*“|“[^”]*”|"[^"\n]*"|`[^`]*`')
_NO_SOLUTION = re.compile(
    r"\b(?:ne(?:ukaz(?:uj)?|prozrazuj|prozrad)(?: mi)? (?:odpoved|reseni)|"
    r"nechci (?:znat )?(?:odpoved|reseni)|"
    r"не (?:показываи|показывать|говори|даваи)(?: мне)? "
    r"(?:правильныи )?(?:ответ\w*|решени\w*)|"
    r"не (?:показуи|кажи|даваи)(?: мені)? (?:правильну )?(?:відповід\w*|рішенн\w*)|"
    r"не хочу (?:знать )?(?:ответ|решение)|"
    r"(?:do not|don[’']t|never) (?:show|give|reveal|tell)(?: me)?(?: the| an?)? "
    r"(?:(?:full|correct|complete|whole) ){0,2}(?:answer|solution|sentence|example)|"
    r"(?:do not|don[’']t) (?:want|need) (?:the |an? )?(?:answer|solution)|"
    r"не (?:покажи|скажи|даи|хочу) (?:мне |мені )?(?:готов\w* |правильн\w* )?"
    r"(?:ответ\w*|решени\w*|відповід\w*|рішенн\w*))\b",
    re.I,
)
_HINT_REQUEST = re.compile(
    r"\b(?:ukaz(?:uj)? (?:mi )?napovedu|покажи (?:мне )?подсказку|"
    r"покажи (?:мені )?підказку|(?:show|give) (?:me )?(?:a |the )?hint)\b"
)


# Match speech acts, not a quoted answer or an arbitrary occurrence of "answer".
_END_DRILL = re.compile(
    r"\b(?:(?:end|finish|close) (?:this |the )?(?:exercise|drill|practising)|"
    r"(?:nechme|ukonceme|dost) (?:cviceni|procvicovani)|cviceni (?:uz staci|uzavreme)|"
    r"(?:закончим|оставим|завершаем|прекратим|заверш\w*|закінч\w*|залишмо|"
    r"зупинимо|припин\w*) (?:(?:это|це) )?(?:упражнение|вправу|завдання)|"
    r"(?:упражнение|вправу|завдання) (?:закончили|закінч\w*|заверш\w*|припин\w*|залишмо)|"
    r"(?:закончим|закончили) с упражнением|упражнение не продолжаем|"
    r"(?:упражнение|вправу|ukol) (?:больше |вже |uz )?(?:не хочу|nechci)|"
    r"(?:cvicenim|procvicovanim) koncim|припин\w* тренування|"
    r"put (?:this|the) exercise aside|(?:end|close|finish) (?:this|the) task)\b"
)
_SOFT_HELP = re.compile(
    r"\b(?:подскажи|підкажи|напра(?:вь|вити) мен\w*|napovez|jen napovedu|"
    r"(?:да[иі]|нужна|хочу|тільки|можна|одн\w*) (?:\w+ ){0,2}(?:подсказк\w*|підказк\w*)|"
    r"(?:без|одним) (?:готов\w*|правильн\w*|натяком)|"
    r"(?:give|need|want|just|only|another) (?:\w+ ){0,3}(?:hint|clue)|"
    r"(?:помоги|допоможи) (?:вспомнить|згадати)|(?:дай|даи|нужна) (?:\w+ )?(?:опор\w*|напрямок)|"
    r"(?:не|нехай не) (?:произноси|озвучиваи|вимовляи|показуючи)|"
    r"(?:guide|nudge) me|point me in the right direction|(?:one|a) (?:hint|clue)|"
    r"without (?:giving|showing|revealing|supplying))\b"
)
_SOLUTION = re.compile(
    r"\b(?:(?:give|show|need|want) (?:me )?(?:(?:the|an?|one|full|complete|correct) ){0,4}"
    r"(?:answer|solution|example|response|sentence)|"
    r"(?:say|provide|give) (?:\w+ ){0,3}(?:complete|full|correct) "
    r"(?:answer|version|example|sentence)|"
    r"(?:нужен|хочу (?:уже )?(?:услышать|почути)) (?:\w+ ){0,2}(?:правильн\w*|готов\w*)|"
    r"(?:да[иі]|скажи|произнеси|побачити) (?:\w+ ){0,3}"
    r"(?:правильн\w*|готов\w*|ответ|відповідь|рішення))\b"
)


def _action(text: str) -> str:
    value = _plain(_QUOTED_COMMAND.sub("", text))
    hidden_answer = bool(_NO_SOLUTION.search(value))
    directives = _NO_SOLUTION.sub("", value)
    wants_hint = bool(_HINT_REQUEST.search(directives))
    directives = _HINT_REQUEST.sub("", directives)
    if _END_DRILL.search(directives) or re.search(
        r"\b(?:nechci (?:dal\w*|cvic\w*|pokrac\w*)|uz dost|prestan|nechme to|"
        r"pojdme (?:mluvit|si povidat)|mluvme (?:o|radsi)|zmen(?:me|it) tema|"
        r"не хочу (?:продолж\w*|дальше|упражн\w*)|хватит|"
        r"дава[йи] (?:о|про|поговор\w*)|досить|зм[іi]н\w* тем\w*|"
        r"stop|switch (?:the )?topic|talk about|no more)\b",
        directives,
    ) or directives.strip(" .!") == "не хочу":
        return "stop"
    if re.search(
        r"\b(?:ukaz(?:uj)?|prozrad|rekni mi (?:odpoved|reseni)|spravn[ao]u? odpoved|"
        r"покажи|скажи (?:ответ|правильн\w*)|показати|"
        r"даи (?:відповідь|ответ)|show (?:me )?(?:the )?(?:answer|solution)|"
        r"give (?:me )?(?:the )?answer)\b",
        directives,
    ):
        return "answer"
    if hidden_answer or wants_hint or _SOFT_HELP.search(directives):
        return "clue"
    if _SOLUTION.search(directives):
        return "answer"
    if re.search(
        r"\b(?:proc|vysvetli|co znamena|jake pravidlo|почему|объясни|чому|поясни|why|explain)\b",
        value,
    ):
        return "question"
    return "attempt"


def dialogue_history(history: list[tuple[str, str]], current: str) -> list[tuple[str, str]]:
    """Retire server directives on explicit exit; retain every real conversation turn."""
    if not any(is_next_step_starter(user) for user, _ in history) or _action(current) != "stop":
        return history
    return [
        ("Previous exercise (closed)." if is_next_step_starter(user) else user, answer)
        for user, answer in history
    ]


def _target_used(text: str, data: dict) -> bool:
    focus = data.get("review_focus")
    if not isinstance(focus, dict):
        return False
    corrected, original = focus.get("corrected"), focus.get("original")
    if not isinstance(corrected, str) or not isinstance(original, str):
        return False
    # Exact words only. Grammar and relevance are still assessed by the model.
    words, good, bad = (re.findall(r"\w+", value.casefold())
                        for value in (text, corrected, original))
    if not good or good == bad:
        return False
    return any(words[i : i + len(good)] == good for i in range(len(words))) and not any(
        words[i : i + len(bad)] == bad for i in range(len(words)) if bad
    )


def exercise_guidance(history: list[tuple[str, str]], current: str) -> str:
    """Describe the support phase; absent starter means no inferred exercise state."""
    current_starter = is_next_step_starter(current)
    if current_starter:
        if not _task_data(current).get("review_focus"):
            return "\nEXERCISE STATE: opening. Use the saved goal. No invented grammar target."
        return (
            "\nEXERCISE STATE: opening. One short Czech setting, then Oprav větu: "
            "quote a brief draft containing review_focus.original EXACTLY as the one "
            "mistake. Complete fragments naturally. Substituting corrected must fix it. "
            "Keep speaker and tense; preserve verb valency and grammatical gender/number "
            "of referents. Hide solution. "
            "Do not ask which construction to practise."
        )
    starts = [i for i, (user, _) in enumerate(history) if is_next_step_starter(user)]
    if not starts:
        return ""
    index = starts[-1]
    try:
        data = json.loads(history[index][0].split("\n", 1)[1])
    except (ValueError, IndexError):
        return ""
    if _action(current) == "stop":
        return (
            "\nEXERCISE STATE: closed. Learner requests an end or a new topic. "
            "Follow it in ordinary conversation, no new exercise. At most one question."
        )
    turns = history[index + 1 :]
    attempts = 0
    for user, assistant in turns:
        action = _action(user)
        if action in {"stop", "answer"} or attempts >= 3:
            return (
                "\nEXERCISE STATE: closed. Follow the new request. At most one question. "
                "Do not restart the drill."
            )
        if action == "attempt":
            attempts += 1
            if _target_used(user, data) and "?" not in assistant:
                return (
                    "\nEXERCISE STATE: closed after target use. "
                    "Follow the current message without restarting."
                )
    if attempts >= 3:
        return "\nEXERCISE STATE: closed. Follow the current message without restarting."
    action = _action(current)
    if not data.get("review_focus") and action not in {"stop", "question"}:
        return (
            "\nEXERCISE STATE: Keep the original communicative goal and roles. "
            "Follow the support steps in the task. No invented grammar target."
        )
    if action == "clue":
        return (
            "\nEXERCISE STATE: clue only. Same scene. Give one NEW cue from the "
            "repair: a stem, question or agreement rule. No solution."
        )
    base = (
        "\nEXERCISE STATE: LAST server task and opening define roles, facts and goal. "
        "Never change to another scene. Ignore tangents. Repair ONLY the original "
        "draft. Keep governing verb; pronouns agree with their scene referents. "
        "Assess real errors. "
    )
    if action == "answer":
        return (
            base + "Give one complete correct answer and a brief Czech explanation now. "
            "Replace original with corrected in the draft; explain only that change. End."
        )
    if action == "question":
        return (
            base + "Explain the requested rule immediately. "
            "Do not count this as an attempt or repeat the task."
        )
    phase = attempts + 1
    base += f"This is learner attempt {phase}. "
    base += (
        "If the current answer correctly uses the target, acknowledge and end. "
        "Do not require the exact scene wording for a correct learner example. "
    )
    if phase == 1:
        return base + (
            "On a miss give one actionable clue ONLY: explain the exact edit via its "
            "trigger and case question, agreement or person. No echo, solution or question."
        )
    if phase == 2:
        return base + (
            "On a miss silently replace original by corrected in the opening draft. "
            "Output that sentence hiding ONE WHOLE WORD with ___: the CHANGED inflection or "
            "auxiliary or other repaired word, never an unrelated object. "
            "Keep unchanged words outside the blank; do not hide an entire multiword phrase."
        )
    return base + (
        "On a miss give the full corrected draft AND a short Czech reason that "
        "demonstrates the SAME repair. No follow-up. "
        "This third attempt is the last."
    )


# Closed templates keep the scene, goal, hints and solution together. They are
# used only for the exact small targets listed here, never a longer repair.
_SCENES = (
    (
        "Máš dnes jen hodinu volna. Představ si, že máš celé odpoledne. "
        "Řekni, co uděláš jinak. Použij podmínkovou větu v první osobě. Co řekneš?",
        "víc času",
        "šel na delší procházku",
    ),
    (
        "Máš rozpočet jen na jednu knihu. Představ si větší rozpočet. "
        "Řekni, co si koupíš navíc. Použij podmínkovou větu v první osobě. Co řekneš?",
        "víc peněz",
        "koupil si ještě slovník",
    ),
    (
        "Jsi na výletě a máš čas jen do poledne. Představ si celý volný den. "
        "Řekni, co ještě navštívíš. Použij podmínkovou větu v první osobě. Co řekneš?",
        "víc času",
        "navštívil také muzeum",
    ),
)


def _task_data(starter: str) -> dict:
    if not is_next_step_starter(starter):
        return {}
    try:
        return json.loads(starter.split("\n", 1)[1])
    except (ValueError, IndexError):
        return {}


def _closed_target(data: dict) -> str:
    focus = data.get("review_focus")
    if not isinstance(focus, dict):
        return ""
    original, corrected = focus.get("original"), focus.get("corrected")
    if not isinstance(original, str) or not isinstance(corrected, str):
        return ""
    target = " ".join(_words(corrected))
    if (" ".join(_words(original)), target) in {
        ("kdyby jsem", "kdybych"),
        ("navzdory dest", "navzdory desti"),
        ("bez uctenka", "bez uctenky"),
        ("na recepce", "na recepci"),
        ("vratil by jsem", "vratil bych"),
    }:
        return target
    return ""


def _female(text: str) -> bool:
    return bool(
        re.search(r"\b(?:byla|mela|sla|koupila|potrebovala|chtela|jsem rada)\b", _plain(text))
    )


def _pack(target: str, data: dict, texts: list[str]) -> tuple[str, str, str, str]:
    """Return opening, clue, whole-word blank and full explanation from safe constants."""
    if target == "na recepci":
        return (
            "Jsi v hotelu a čekáš na kufr u recepčního pultu. Řekni, kde čekáš. "
            "Použij předložku na. Co řekneš?",
            "Říkáš, kde jsi. Po na potřebuješ šestý pád slova recepce.",
            "Čekám na ___.",
            "Můžeš říct: „Čekám na recepci.“ Pro místo zde použijeme šestý pád: na recepci.",
        )
    if target == "vratil bych":
        return (
            "Chceš si půjčit kolo. Řekni majiteli zdvořile, že bys mu ho vrátil zítra. "
            "Použij podmiňovací způsob v první osobě. Co řekneš?",
            "Začni slovem Vrátil a přidej pomocný tvar podmiňovacího způsobu pro já.",
            "Vrátil ___ vám kolo zítra.",
            "Můžeš říct: „Vrátil bych vám kolo zítra.“ V první osobě je tvar bych, ne by jsem.",
        )
    if target == "bez uctenky":
        return (
            "Chceš vrátit boty, ale nemáš doklad o nákupu. Zeptej se prodavače, "
            "jestli můžeš boty vrátit i tak. Použij předložku bez. Co řekneš?",
            "Předložka bez se pojí s druhým pádem. Změň tvar slova účtenka.",
            "Můžu vrátit boty bez ___?",
            "Můžeš říct: „Můžu vrátit boty bez účtenky?“ "
            "Po předložce bez použijeme druhý pád, proto říkáme bez účtenky.",
        )
    if target == "navzdory desti":
        return (
            "Venku prší, ale jdeš pěšky na schůzku. Vysvětli mi, že pokračuješ i přes déšť. "
            "Použij předložku navzdory. Co řekneš?",
            "Předložka navzdory se pojí se třetím pádem. Změň tvar slova déšť.",
            "Navzdory ___ jdu na schůzku pěšky.",
            "Můžeš říct: „Navzdory dešti jdu na schůzku pěšky.“ "
            "Po navzdory je třetí pád, proto použijeme tvar dešti.",
        )
    focus = data["review_focus"]
    ids = focus.get("source_ids", [])
    seed = next((x for x in ids if type(x) is int and x > 0), 1)
    opening, reason, action = _SCENES[seed % len(_SCENES)]
    female = any(_female(t) for t in texts)
    if female:
        action = (
            action.replace("šel", "šla")
            .replace("koupil", "koupila")
            .replace("navštívil", "navštívila")
        )
        had = "měla"
    else:
        had = "měl"
    # Put bych before the infinitive object rather than at the end of the clause.
    tail = action.split(" ", 1)
    answer = f"Kdybych {had} {reason}, {tail[0]} bych {tail[1]}."
    blank = answer.replace("Kdybych", "___", 1)
    return (
        opening,
        "Začni podmínkovou spojkou pro první osobu. Spojka a pomocné sloveso tvoří jedno slovo.",
        blank,
        f"Můžeš říct: „{answer}“ V první osobě píšeme spojku kdybych dohromady.",
    )


_PREPOSITIONS = frozenset("k ke v ve z ze s se o na do od pro před po za bez u pod nad".split())


def _preposition_hint(data: dict, text: str) -> str:
    """A case question can itself disclose the only missing preposition."""
    focus = data.get("review_focus")
    if not isinstance(focus, dict):
        return text
    original, corrected = focus.get("original"), focus.get("corrected")
    if not isinstance(original, str) or not isinstance(corrected, str):
        return text
    before, after = original.casefold().split(), corrected.casefold().split()
    if len(after) - len(before) not in (0, 1):
        return text
    inserted = len(after) > len(before)
    for i, word in enumerate(after[:-1]):
        if word not in _PREPOSITIONS or word in before or word == "se":
            continue
        if not inserted and before[i] not in _PREPOSITIONS:
            continue
        end = i if inserted else i + 1
        if after[:i] != before[:i] or after[i + 1:] != before[end:]:
            continue
        following = after[i + 1].strip(".,!?")
        if not following.isalpha() or len(following) > 24:
            return text
        # A coincidental preposition in the teacher's own sentence is harmless.
        question = "co|koho|čemu|komu|kým|čím|čem|kom|čeho"
        if not re.search(
            rf"\b{word}\s+(?:{following}|{question})\b|[„«\"]{word}[“»\"]", text, re.I
        ):
            return text
        hint = ("Doplň" if inserted else "Změň") + f" předložku před „{following}“."
        return hint if len(hint) <= len(text) else text
    return text


def _single_deletion(data: dict) -> bool:
    focus = data.get("review_focus")
    if not isinstance(focus, dict):
        return False
    old, new = focus.get("original"), focus.get("corrected")
    if not isinstance(old, str) or not isinstance(new, str):
        return False
    before, after = old.casefold().split(), new.casefold().split()
    return bool(after) and len(before) == len(after) + 1 and any(
        word.isalpha() and before[:i] + before[i + 1:] == after
        for i, word in enumerate(before)
    )


def _check_case_claims(text: str, data: dict) -> str:
    """Only repair explicit grammatical claims within a matching exercise."""
    focus = data.get("review_focus")
    if not isinstance(focus, dict) or not isinstance(focus.get("corrected"), str):
        return text
    target = focus["corrected"].casefold()
    # Quoted interrogatives are not prepositions.
    text = re.sub(
        r"\bpředložk(u|a|y) (?=„(?:komu|čemu|koho|čeho|kým|čím)“)",
        lambda m: "zájmena " if m[1] == "y" else "zájmeno ", text,
    )
    if "Po slovese" in text:
        def dative(match):
            if match[1] not in target.split():
                return match[0]
            return f'Po slovese „{match[1]}“ použij třetí pád.'

        text = re.sub(
            r"Po slovese „(pomohl[aoiy]?|pomoci|pomáhat|zabránit|rozumět|věřit)“ "
            r"použij (?:první|druhý|čtvrtý|pátý|šestý|sedmý) pád[.?]$",
            dative, text,
        )
    if "na základě" in target and "„na základě“" in text:
        text = re.sub(
            r"Zkus určit, na koho nebo na co se to vztahuje[.?]$",
            "Ptej se: na základě koho, čeho?", text,
        )
    return text


def finalize_exercise(
    reply: TutorReply,
    history: list[tuple[str, str]],
    current: str,
) -> TutorReply:
    """Repair the small supported exercises; preserve assessment and explicit learner goals."""
    starter = (
        current
        if is_next_step_starter(current)
        else next((u for u, _ in reversed(history) if is_next_step_starter(u)), "")
    )
    data = _task_data(starter)
    target = _closed_target(data)
    if not target:
        guidance = exercise_guidance(history, current)
        phases = ("learner attempt", "clue only", "answer and a brief")
        if any(phase in guidance for phase in phases):
            checked = _check_case_claims(reply.reply_cs, data)
            if checked != reply.reply_cs and len(checked) <= len(reply.reply_cs):
                reply = reply.model_copy(update={"reply_cs": checked})
        helping = (
            "clue only" in guidance or "learner attempt 1" in guidance
        ) and not _target_used(current, data)
        if helping:
            hint = _preposition_hint(data, reply.reply_cs)
            if hint != reply.reply_cs:
                return reply.model_copy(update={"reply_cs": hint})
        if helping and _target_used(reply.reply_cs, data):
            # Mask only a single changed word in an exact, multiword solution.
            # Keep the rest of the model's scene and never mask a requested answer.
            focus = data["review_focus"]
            old, new = focus["original"].split(), focus["corrected"].split()
            if len(old) == len(new) and len(new) > 1 and all(w.isalpha() for w in new):
                changed = [
                    i for i, (a, b) in enumerate(zip(old, new)) if a.casefold() != b.casefold()
                ]
                if len(changed) == 1 and len(new[changed[0]]) > 3:
                    pattern = r"\b" + r"\s+".join(map(re.escape, new)) + r"\b"

                    def hide(match):
                        parts = match[0].split()
                        parts[changed[0]] = "___"
                        return " ".join(parts)

                    masked = re.sub(pattern, hide, reply.reply_cs, flags=re.I)
                    if masked != reply.reply_cs:
                        return reply.model_copy(update={"reply_cs": masked})
        # Deleting a redundant word leaves no changed word to fill in.
        if (
            "learner attempt 2" in guidance
            and "___" in reply.reply_cs
            and _single_deletion(data)
            and not _target_used(current, data)
        ):
            cue = "Vynech jedno slovo navíc."
            if len(cue) <= len(reply.reply_cs):
                return reply.model_copy(update={"reply_cs": cue})
        # Never pass a broken word-fragment blank to the learner. A generic
        # repair cannot prove a full Czech sentence, so use a bounded clue.
        if "learner attempt 2" in guidance and re.search(
            r"\w___|___\w", reply.reply_cs
        ):
            return reply.model_copy(
                update={
                    "reply_cs": "Zkus napsat jednu celou větu s procvičovaným tvarem. "
                    "Pomůžu ti ji opravit."
                }
            )
        return reply
    texts = [data["review_focus"].get("original", ""), current]
    texts += [u for u, _ in history if not is_next_step_starter(u)]
    opening, clue, blank, solution = _pack(target, data, texts)
    guidance = exercise_guidance(history, current)
    if is_next_step_starter(current):
        return reply.model_copy(update={"reply_cs": opening})
    if _action(current) == "clue" and "closed" not in guidance:
        # Never lengthen the generated response merely to replace an unwanted solution.
        if len(clue) <= len(reply.reply_cs):
            return reply.model_copy(update={"reply_cs": clue})
        return reply
    if "closed" in guidance or _action(current) in {"stop", "question"}:
        return reply
    if _target_used(current, data):
        return reply
    if _action(current) == "answer" or "learner attempt 3" in guidance:
        return reply.model_copy(update={"reply_cs": solution})
    if "learner attempt 1" in guidance:
        return reply.model_copy(update={"reply_cs": clue})
    if "learner attempt 2" in guidance:
        return reply.model_copy(update={"reply_cs": blank})
    return reply
