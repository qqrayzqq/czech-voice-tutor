"""Recognize only bounded reflexive constructions, retaining the actual evidence span."""

import re

MODAL = r"(?:chci|chceš|chce|chceme|chcete|chtějí|musím|můžu|budu)"


def reflexive_span(text: str, phrase: str) -> str | None:
    parts = phrase.casefold().split()
    if len(parts) == 3 and re.fullmatch(MODAL, parts[1]):
        parts.pop(1)
    if len(parts) != 2 or not all(word.isalpha() for word in parts):
        return None
    if parts[1] in {"si", "se"}:
        parts.reverse()
    particle, verb = parts
    if particle not in {"se", "si"} or len(verb) < 3:
        return None
    if verb.endswith("nout") and len(verb) > 6:
        verb = verb[:-4] + r"(?:nout|nu|neš|ne|neme|nete|nou)"
    aux = r"(?:jsem|jsi|jsme|jste)"
    match = re.search(
        rf"\b(?:{particle}\s+(?:{MODAL}\s+)?{verb}|{verb}\s+(?:{aux}\s+)?{particle})\b",
        text,
        re.I,
    )
    if not match or re.search(r"\b(?:se|si)\s+(?:se|si)\b", text, re.I):
        return None
    return match[0]
