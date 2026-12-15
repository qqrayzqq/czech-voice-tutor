"""Conservative extra evidence for one Czech predicate in a verbatim drill quote."""

import re
from functools import cache

from czech_tutor.learning.czech_forms import infinitive, matches, object_modifier, plain, tokens

# Only closed-class material can float freely. A content word must be part of a
# bounded nominal group. Never infer the referent of a name or replace an object.
_PARTICLES = frozenset(
    "jsem jsi jsme jste bych bys by bychom byste budu budeš bude budeme budete budou "
    "mi ti mu jí nám vám jim ho ji si už ještě tedy také taky prosím nakonec dnes dneska "
    "včera zítra teď hned opravdu radši tentokrát potom tím bohužel jednou "
    "rád ráda rádi rády".split()
)
_DETERMINERS = frozenset(
    "ten ta to tu té ty tý téhle této těch tenhle náš naši našem vaši mou svou tvou jeho "
    "její jejich mém svém tvém tom mých tvých našich vašich svých".split()
)
_PREPOSITIONS = frozenset(
    "na do v ve s se k ke o pro za u od z ze po před kvůli bez mezi pod nad při".split()
)
_BOUNDARY = re.compile(r"[,;.!?…:\n–—-]+")
_BAD_NOUN = frozenset(
    "a ale nebo že však ani ne než já ty on ona oni ony my vy kdo kde co jak už když "
    "jen pouze místo nikoli nechci chce chceš chci má mám musí můžu musím mohl".split()
)


def clitics(terms: list[str]) -> set[str]:
    # In "mluvit se synem" se is part of the complement, not a movable slot.
    return {
        term
        for i, term in enumerate(terms)
        if term == "si"
        or (
            term == "se"
            and (
                i + 1 == len(terms)
                or terms[i + 1] in _PREPOSITIONS
                or not terms[i + 1].endswith(("ou", "em", "ými", "ím", "mi", "icí"))
            )
        )
    }


def only_prepositional_se(quote: list[str], following: list[str]) -> bool:
    """Do not count the preposition in e.g. 'objednám se šlehačkou' as a clitic."""
    for i, word in enumerate(quote):
        if word in {"ses", "se"}:
            tail = quote[i + 1 :] + following
            if not i or word == "ses" or not tail:
                return False
            nxt = tail[0]
            if nxt in {"začátkem", "závěrem", "středem"}:
                return False
            if nxt in {"mnou", "sebou", "dvěma", "třemi", "čtyřmi"}:
                continue
            if nxt.startswith(("s", "š", "z", "ž")) and nxt.endswith(("ou", "em", "ými")):
                continue
            if nxt.startswith(("s", "š", "z", "ž")) and nxt.endswith("icí"):
                continue
            return False
    return "se" in quote


def _nominal_group(gap: list[str], start: int) -> int:
    """Consume one preposition + optional attributes + one nominal complement."""
    prep = gap[start]
    pos = start + 1
    if pos < len(gap) and gap[pos] in _DETERMINERS:
        pos += 1
    if (
        pos + 1 < len(gap)
        and gap[pos + 1] not in _PARTICLES
        and gap[pos].endswith(("ou", "ým", "ými", "ém", "ím", "ého", "é", "ní", "ší", "ých"))
    ):
        pos += 1
    if pos >= len(gap):
        return start
    noun = gap[pos]
    if (
        len(noun) < 3
        or noun in _BAD_NOUN | _PARTICLES | _PREPOSITIONS
        or noun.endswith(("ám", "áš", "ím", "íš", "al", "ala", "ili", "ily", "ila", "ovat"))
    ):
        return start
    if prep in {"s", "se"} and not noun.endswith(("em", "ou", "í", "mi", "ím", "ým")):
        return start
    pos += 1
    if (
        pos + 1 < len(gap)
        and gap[pos].endswith(("u", "ů"))
        and gap[pos + 1] in {"jsem", "jsme", "jste", "bych", "byste"}
    ):
        pos += 1
    return pos


def _bridge(gap: list[str], after_object: bool) -> bool:
    if len(gap) > 8:
        return False
    pos = 0
    # A genitive attribute next to the fronted noun. A lone noun is accepted
    # only before an auxiliary, without another actor or lexical verb.
    if after_object and len(gap) >= 2:
        if gap[0] in _DETERMINERS:
            if gap[1].endswith(("ých", "ích", "y", "u", "a")):
                pos = 2
            elif len(gap) >= 3 and gap[1].endswith("é") and gap[2].endswith(("y", "e")):
                pos = 3
        elif gap[0].endswith(("u", "ů")) and gap[1] in {"jsem", "jsme", "jste", "bych", "byste"}:
            pos = 1
    while pos < len(gap):
        if gap[pos] in _PARTICLES:
            pos += 1
        elif gap[pos] in _PREPOSITIONS:
            end = _nominal_group(gap, pos)
            if end == pos:
                return False
            pos = end
        else:
            return False
    return True


def _orders(terms: list[str]):
    # Move a single complement block, keeping any preposition with its noun,
    # and keep the order of the finite head and a dependent infinitive.
    movable = clitics(terms)
    core = [t for t in terms if t not in movable]
    if len(core) < 2:
        return
    orders = [core]
    for cut in range(2, len(core) + 1):
        if core[cut - 1] not in _PREPOSITIONS and not infinitive(core[1]):
            orders.append(core[1:cut] + [core[0]] + core[cut:])
    if len(core) >= 3 and core[-2] not in _PREPOSITIONS:
        orders.append([core[-1]] + core[:-1])
    reflexive = [t for t in terms if t in movable]
    for order in orders:
        if not reflexive:
            yield order
        elif len(reflexive) == 1:
            for i in range(len(order) + 1):
                yield order[:i] + reflexive + order[i:]


def linked_phrase(target: str, quote: str) -> bool:
    """Require all target tokens in a single clause, with a bounded path between them."""
    terms = tokens(target)
    if not 2 <= len(terms) <= 6 or not infinitive(terms[0]):
        return False
    head = terms[0]

    @cache
    def fits(term: str, word: str) -> bool:
        if term == head:
            return matches(term, word) and not (word.startswith("ne") and matches(term, word[2:]))
        # Keep the requested case and prepositions; no fuzzy noun-stem matching.
        return plain(term) == plain(word) and matches(term, word)

    def linked(order, clause):
        @cache
        def walk(index, pos):
            if index == len(order):
                return True
            prev = order[index - 1]
            limit = pos if prev in _PREPOSITIONS - {"se"} else pos + 8
            for j in range(pos, min(len(clause), limit + 1)):
                if (
                    fits(order[index], clause[j])
                    and _bridge(
                        clause[pos : j - 1]
                        if j > pos
                        and clause[j - 1] in _DETERMINERS
                        and order[index] not in {head, "si", "se"}
                        else clause[pos:j],
                        prev not in {head, "si", "se"},
                    )
                    and walk(index + 1, j + 1)
                ):
                    return True
            return False

        return any(fits(order[0], w) and walk(1, i + 1) for i, w in enumerate(clause))

    return any(
        linked(order, clause)
        for part in _BOUNDARY.split(quote)
        if len(clause := tokens(part)) >= len(terms)
        for order in _orders(terms)
    )


_DENIAL = frozenset(
    "nechci nechceš nechce nechceme nechcete nechtějí nehodlám odmítám odmítl odmítla "
    "nebudu nebudeš nebude nebudeme nebudete nebudou".split()
)
_WITHDRAWAL = re.compile(
    r"\b(?:(?:vlastně|nakonec|přece jen|já(?: rozhodně| určitě)?) ne|"
    r"(?:to )?beru zpět|to (?:už )?neplatí)$"
)


def _embedded_object(obj: str, clause: list[str]) -> bool:
    # A direct object in the target can be a modifier of another noun in the
    # actual utterance ("pozvánku na schůzku"). Inspect beyond the model quote.
    positions = [i for i, w in enumerate(clause) if plain(w) == plain(obj)]
    for i in positions:
        while i and (clause[i - 1] in _DETERMINERS or object_modifier(clause[i - 1], obj)):
            i -= 1
        if not i or clause[i - 1] not in _PREPOSITIONS - {"se"}:
            return False
    return bool(positions)


def conflicting_context(target: str, own: str, example: str) -> bool:
    """Veto obvious contradictions, never use a polarity guess as proof of success."""
    terms = tokens(target)
    if not terms or not infinitive(terms[0]):
        return False
    head = terms[0]
    if head.startswith("ne") and infinitive(head[2:]):
        return False

    def negated(word):
        return word.startswith("ne") and matches(head, word[2:])

    rest = [t for t in terms[1:] if t not in {"se", "si"}]
    obj = (
        rest[0]
        if len(rest) == 1 and rest[0] not in _PREPOSITIONS and not infinitive(rest[0])
        else None
    )
    explicit = obj and plain(obj) in tokens(plain(own))
    # A refusal can itself be the requested action.
    negative_goal = any(
        any(negated(w) for w in clause) or (head in clause and _DENIAL.intersection(clause))
        for part in _BOUNDARY.split(example)
        if (clause := tokens(part))
    )
    # A proposal alone is not consent. The following explicit rejection
    # may omit both the proposed action and its object.
    if not negative_goal and re.search(r"\bnavrh(?:l|la|li|uje|ují)\b", own, re.I):
        rejected = re.search(r"\bto\s+(?:(?:ale|však)\s+)?odmít(?:ám|l|la|li|áme)\b", own, re.I)
        if rejected and not any(matches(head, w) for w in tokens(own[rejected.end() :])):
            return True
    # Prefer the last predicate with this object, respecting explicit repairs.
    # An unrelated question cannot turn a refusal into a polite request.
    parts = re.split(f"({_BOUNDARY.pattern})", own)
    for i in reversed(range(0, len(parts), 2)):
        clause = tokens(parts[i])
        if _WITHDRAWAL.search(" ".join(clause)):
            return True
        # A standalone correction can omit the object. A different noun
        # alongside the verb cannot silently replace the original object.
        if (
            explicit
            and plain(obj) not in map(plain, clause)
            and not {"ji", "ho", "je", "to"}.intersection(clause)
            and not (
                clause
                and all(
                    w in _PARTICLES or w in {"oprava", "vlastně", "já"} or matches(head, w)
                    for w in clause
                )
            )
        ):
            continue
        for word in reversed(clause):
            if not matches(head, word):
                continue
            if obj and _embedded_object(obj, clause):
                return True
            if negative_goal:
                return False
            if negated(word):
                polite = (
                    i + 1 < len(parts)
                    and "?" in parts[i + 1]
                    and (
                        plain(word).endswith(("te", "me", "s"))
                        or any(w in {"by", "bys", "byste", "bychom", "bych"} for w in clause)
                    )
                )
                return not polite
            return plain(word) == plain(head) and bool(_DENIAL.intersection(clause))
    return False


def conflicting_address(scene: str, example: str, own: str) -> bool:
    """A direct conditional question can contradict an explicit register instruction."""
    required = set(tokens(scene))
    formal = bool(required & {"vykej", "vykejte"})
    informal = bool(required & {"tykej", "tykejte"})
    if formal == informal or not own.rstrip().endswith("?"):
        return False
    expected = "byste" if formal else "bys"
    if expected not in tokens(example):
        return False
    last = tokens(re.split(r"[.?!;]", own.rstrip().rstrip("?"))[-1])
    if set(last) & {"že", "kdyby", "když", "jestli", "zda"}:
        return False
    return next((w for w in reversed(last) if w in {"bys", "byste"}), expected) != expected


_INTERRUPT = frozenset("ale ani místo vlastně oprava já on ona ty vy my odmítám".split())
_DAYS = frozenset("pondělí úterý středu čtvrtek pátek sobotu neděli".split())


def interrupted_phrase(
    target: str, quote: str, answer: str, example: str, *, start: int = 0, scene: str = ""
) -> bool:
    """Bridge a single bounded aside only inside an already verified quote."""
    if quote.count(",") < 2:
        return False
    terms = tokens(target)
    if not terms or not infinitive(terms[0]):
        return False
    incoming = set(tokens(answer))
    reference = set(tokens(example))
    # With a discontinuous quote require consistency of explicit simple
    # recipient and date information if available in the reference.
    if reference & {"ti", "vám"} and "mi" in incoming and not incoming & {"ti", "vám"}:
        return False
    days = _DAYS & reference & set(tokens(scene))
    if len(days) == 1 and _DAYS & incoming and not days & incoming:
        return False
    for match in re.finditer(r"[^.;:!?…–—\n]+", quote):
        sentence = match.group()
        if sentence.count(",") not in {2, 3}:
            continue
        left, part, right, *tail = sentence.split(",")
        # A trailing apposition is outside the match. Do not span it or
        # silently cut away a subsequent correction.
        if tail and not set(tokens(tail[0])[:1]) & {"ten", "ta", "to", "tu", "ty"}:
            continue
        aside = tokens(part)
        if not 1 <= len(aside) <= 6 or any(
            (w.startswith("ne") and w != "než") or w in _INTERRUPT or matches(terms[0], w)
            for w in aside
        ):
            continue
        # A time/condition clause or short locative phrase, never an
        # arbitrary pair of commas enclosing an alternative answer.
        # "I want to return" and "return it to me" are opposite directions.
        if (
            "mi" in incoming
            and "chci" in reference
            and any(
                w.endswith(("te", "š")) and matches(terms[0], w) for w in tokens(left + " " + right)
            )
        ):
            continue
        agreement = len(aside) >= 3 and aside[0] == "jak" and aside[1] in {"jsme", "jsem", "jste"}
        if len(aside) == 1:
            if aside != ["prosím"]:
                continue
        elif not agreement and aside[0] not in {"až", "než", "jakmile", "pokud", "jestli", "když"}:
            loc = aside[1:] if aside[0] in {"tady", "tam", "zde"} else aside
            if (
                len(loc) not in {2, 3}
                or loc[0] not in {"u", "po", "vedle", "v", "ve", "na", "před", "za", "pod", "nad"}
                or not loc[-1].endswith(("u", "ů", "em", "ě", "í", "ou", "ch", "mi"))
            ):
                continue
        if linked_phrase(target, left + " " + right):
            # Apply the same veto to the uninterrupted predicate, retaining
            # context outside the model span (e.g. "nechci" or "pozvánku na").
            at = start + match.start() + len(left)
            joined = answer[:at] + " " + answer[at + len(part) + 2 :]
            if not conflicting_context(target, joined, example):
                return True
    return False
