"""Read the same static, individually encoded MP3 ranges as the card player."""

import json
import re
from functools import lru_cache
from pathlib import Path

from czech_tutor.learning.content import key

ASSETS = Path(__file__).resolve().parents[1] / "api/static/assets"


@lru_cache(maxsize=1)
def _nadine_clips() -> dict[str, bytes]:
    # Fixed public examples only. Never write learner text or generated audio here.
    result = {}
    for term, name in (("zet", "zet"), ("rezervovat stůl pro dva", "rezervovat-stul-pro-dva")):
        try:
            data = (ASSETS / f"cs-nadine-{name}.mp3").read_bytes()
        except OSError:
            continue
        if data:
            result[term] = data
    return result


def card_recording(text: str, voice: str) -> bytes | memoryview | None:
    term = key(text)
    if voice == "nadine":
        if clip := _nadine_clips().get(term):
            return clip
    return recordings().get(term)


@lru_cache(maxsize=1)
def recordings():
    try:
        index = (ASSETS / "cs-clips.mjs").read_text()
        name = re.search(r"collection = '\./assets/(cs-[a-f0-9]+\.mp3)'", index)
        if not name:
            return {}
        blob = (ASSETS / name[1]).read_bytes()
        rows = json.loads(index.split("export const clips = ", 1)[1].replace(",\n};", "\n}"))
        result = {}
        for term, offsets in rows.items():
            if not isinstance(offsets, list) or len(offsets) not in (2, 3):
                continue
            if not all(type(offset) is int for offset in offsets):
                continue
            lo, hi = offsets[:2]
            stop = offsets[-1]  # Third offset trims the same trailing breath as the Mini App.
            if 0 <= lo < stop <= hi <= len(blob):
                result[key(term)] = memoryview(blob)[lo:stop]
        return result
    except (OSError, ValueError, IndexError, TypeError):
        return {}
