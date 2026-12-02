"""Server-owned practice intents, stored as ordinary learner inputs."""

from typing import Literal

PracticeTopic = Literal["intro", "work", "everyday"]

PRACTICE_STARTERS: dict[PracticeTopic, str] = {
    "intro": "Ahoj! Pojďme se seznámit. Jak se máš?",
    "work": ("Pojďme si procvičit rozhovor s kolegou. Zeptej se mě, jak se mi dnes daří v práci."),
    "everyday": "Zahrajme si situaci v kavárně. Chci si objednat kávu a něco k jídlu.",
}
