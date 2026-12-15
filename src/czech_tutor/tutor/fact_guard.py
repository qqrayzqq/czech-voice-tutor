"""Conservative contradictions between a claim and cited learner statements."""

import re

from czech_tutor.tutor.memory_schemas import ConversationMemory, MemoryItem
from czech_tutor.tutor.schemas import TutorReply

_DECISION = re.compile(
    r"\b(?:ne)?do(?:hod(?:l[aiy]?|nuto)|mluven[oaéiýy])\b|\b(?:ne)?domluvil[aiy]?\b|"
    r"\b(?:ne)?rozhodl[aiy]?\b|\b(?:не\s+)?(?:договорил\w*|домовил\w*)\b", re.I,
)
_ASSERTED = re.compile(
    r"\b(?:podle (?:vaší|naší|té) dohody|dohodli|dohodly|domluvili|domluvily|"
    r"je domluveno|je dohodnuto|договорились|домовилися|домовились|"
    r"по (?:вашей|нашей) договор[её]нности|"
    r"agreed|under (?:the|your) agreement)\b", re.I,
)
# Last possession alone cannot locate a subsequent disappearance.
_TRAVEL_LOSS = re.compile(
    r"\b(?:cestou|po cestě|někde|nevím kde)\b[^.!?]{0,80}"
    r"\b(?:nechal|ztratil|zapomněl|vytratil)\w*\b", re.I,
)
_POSSESSION = re.compile(
    r"\b(?:v|ve|na|u)\s+\w+[^.!?]{0,45}\b(?:měl[aiy]?|byl[aiy]? u mě)\b", re.I,
)
_LOSS_CLAIM = re.compile(
    r"\b(?:ztratil\w*|ztracen\w*|потеря\w*|загуб\w*|втрач\w*|lost)\b"
    r"[^.!?,;]{0,40}\b(?:v|ve|na|u|в|у|на|at|in)\s+\w+", re.I,
)


def _unresolved(sources: list[str]) -> bool:
    # A partial disagreement leaves other decisions intact. Only an explicit
    # global retraction can supersede an earlier positive statement.
    positive = negative = False
    for source in sources:
        for clause in re.split(r"(?<=[.!?])\s+", source.strip()):
            if clause.endswith("?"):
                continue
            for decision in _DECISION.finditer(clause):
                if decision[0].casefold().startswith(("ne", "не ")):
                    negative = True
                    if re.search(r"\bna ničem\b", clause, re.I):
                        positive = False
                else:
                    positive = True
    return negative and not positive


def unsupported_claim(text: str, sources: list[str]) -> bool:
    """Only observations contradicted by a source, never claims inferred from silence."""
    if _unresolved(sources) and _agreement_claim(text):
        return True
    if not _LOSS_CLAIM.search(text):
        return False
    return _uncertain_location(sources)


def _agreement_claim(text: str) -> bool:
    if re.search(r"\b(?:pokud|jestli|kdyby|kdybyste|если|якщо|if|whether)\b", text, re.I):
        return False
    return any(
        not re.search(r"\b(?:не|not|never)\s+$", text[:m.start()], re.I)
        for m in _ASSERTED.finditer(text)
    )


def _uncertain_location(sources: list[str]) -> bool:
    # Evidence may span turns. An explicit location update wins over
    # an earlier guess. Do not interpret a question as confirmation.
    text = ". ".join(
        clause for source in sources
        for clause in re.split(r"(?<=[.!?])\s+", source.strip()) if not clause.endswith("?")
    )
    return bool(_TRAVEL_LOSS.search(text) and _POSSESSION.search(text)
                and not _LOSS_CLAIM.search(text))


def grounded_memory(memory: ConversationMemory, sources: dict[int, str]) -> ConversationMemory:
    """Check only the current compaction window. Earlier citations may be unavailable."""
    def keep(item: MemoryItem) -> bool:
        evidence = [sources[i] for i in sorted(item.source_ids) if i in sources]
        return not unsupported_claim(item.text, evidence)

    return memory.model_copy(update={
        "facts": [item for item in memory.facts if keep(item)],
        "open_threads": [item for item in memory.open_threads if keep(item)],
        "practice": [item for item in memory.practice if keep(item)],
        "topic": memory.topic if memory.topic and keep(memory.topic) else None,
    })


def grounded_reply(
    reply: TutorReply, latest: str, history: list[tuple[str, str]],
) -> TutorReply:
    """Reject a false premise only for a direct follow-up to an unresolved decision."""
    if reply.feedback_status == "clarification" or not history:
        return reply
    if not latest.rstrip().endswith("?"):
        return reply
    if (re.search(r"\b(?:dohod\w*|domluv\w*|договор\w*|домов\w*|agreement)\b", latest, re.I)
            and _unresolved([u for u, _ in history] + [latest])):
        replacement = "Zatím k dohodě nedošlo."
        conflicts = _agreement_claim
    elif (re.search(r"\b(?:ztratil\w*|потерял\w*|загуб\w*|lost)\b", latest, re.I)
          and _uncertain_location([u for u, _ in history[-3:]] + [latest])):
        replacement = "Přesné místo ztráty zatím neznáme."
        conflicts = _LOSS_CLAIM.search
    else:
        return reply
    parts = re.split(r"(?<=[.!?])\s+", reply.reply_cs.strip())
    changed = False
    for i, part in enumerate(parts):
        if conflicts(part) and not re.search(r'[„«"]', part):
            parts[i] = "" if changed else replacement
            changed = True
    if not changed:
        return reply
    return reply.model_copy(update={"reply_cs": " ".join(filter(None, parts))})
