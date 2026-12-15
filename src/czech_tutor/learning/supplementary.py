"""Static vocabulary shared with the Mini App. Never execute JavaScript here."""

import ast
from functools import lru_cache

from czech_tutor.learning.recordings import ASSETS

# Published meanings before the editorial corrections. These identify old manual
# imports without guessing from the Czech spelling or rewriting learner content.
LEGACY_TRANSLATIONS = {
    "starter.2.6": ("днём, после обеда", "після обіду"),
    "topic.basic-verbs.9": (
        "быть знакомым с кем-то или чем-то",
        "бути знайомим із кимось або чимось",
    ),
    "topic.tickets.6": ("отправление", "відправлення"),
    "topic.utilities.8": (
        "самостоятельная передача показаний",
        "самостійне подання показників",
    ),
    "topic.tact-and-subtext-c1.9": ("не иметь что добавить (часто: всё уже ясно)",),
    "topic.tact-and-subtext-c1.11": (
        "не накликать беду, не предрекать худшее",
        "не накликати лиха, не пророкувати найгірше",
    ),
}


@lru_cache(maxsize=1)
def vocabulary():
    result = {}
    for name in ("a1", "extra", "focus", "everyday", "career", "speech"):
        module = (ASSETS.parent / f"learning-{name}.mjs").read_text(encoding="utf-8")
        groups = ast.literal_eval(module.split(" = ", 1)[1].strip().removesuffix(";"))
        for index, group in enumerate(groups):
            if isinstance(group, dict):
                prefix = "topic." + group["key"]
                rows = group["rows"]
            else:
                prefix = f"{'starter' if name == 'a1' else name}.{index}"
                rows = group
            for i, (term, ru, uk, en, example) in enumerate(rows):
                result[f"{prefix}.{i}"] = (term, (ru, uk, en), example)
    return result
