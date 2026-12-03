"""Server-owned practice intents, stored as ordinary learner inputs."""

from typing import Literal

PracticeTopic = Literal["intro", "work", "everyday", "daily", "health", "confidence"]

PRACTICE_STARTERS: dict[PracticeTopic, str] = {
    "intro": "Ahoj! Pojďme se seznámit. Jak se máš?",
    "work": ("Pojďme si procvičit rozhovor s kolegou. Zeptej se mě, jak se mi dnes daří v práci."),
    "everyday": "Zahrajme si situaci v kavárně. Chci si objednat kávu a něco k jídlu.",
    "daily": (
        "Procvičme si běžnou situaci v Česku. Potřebuji se domluvit na termínu opravy v bytě. "
        "Budeš správce domu a já se zeptám na termín. Začni krátkou otázkou."
    ),
    "health": (
        "Procvičme si češtinu při návštěvě lékaře. Jde o jazykovou scénku, "
        "ne o zdravotní radu. Začni krátkou otázkou, na kterou můžu odpovědět."
    ),
    "confidence": (
        "Chci získat jistotu v krátkých běžných rozhovorech. "
        "Povídejme si po jedné otázce o mém dni a nech mě hledat vlastní slova."
    ),
}
