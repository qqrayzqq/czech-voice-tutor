"""Bounded lexical evidence, not a general Czech grammar or semantic grader."""

import re
import unicodedata


def tokens(value: str) -> list[str]:
    return re.findall(r"[^\W\d_]+|\d+", unicodedata.normalize("NFC", value.casefold()))


def plain(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


# Explicit irregular forms and short roots cannot be recognised by prefix matching.
_FAMILIES = (
    frozenset("lžíce lžíci lžící lžic lžícím lžících lžícemi".split()),
    frozenset("postel postele posteli postelí postelím postelích postelemi".split()),
    frozenset("dveře dveří dveřím dveřích dveřmi dveřma".split()),
    frozenset(
        "zapomenout zapomenu zapomeneš zapomene zapomeneme zapomenete zapomenou "
        "zapomněl zapomněla zapomnělo zapomněli zapomněly zapomeň zapomeňme zapomeňte".split()
    ),
    frozenset("lpět lpím lpíš lpí lpíme lpíte lpěl lpěla lpělo lpěli lpěly".split()),
    frozenset("k ke".split()),
    frozenset("účet účtu účtem účte účty účtů účtům účtech".split()),
    frozenset(
        (
            "dostát dostojím dostojíš dostojí dostojíme dostojíte dostojí "
            "dostál dostála dostálo dostáli dostály dostůj dostůjme dostůjte"
        ).split()
    ),
    frozenset(
        (
            "vést vedu vedeš vede vedeme vedete vedou vedl vedla vedlo vedli vedly "
            "veď veďme veďte povedu povedeš povede povedeme povedete povedou"
        ).split()
    ),
    frozenset(
        (
            "přijít přijdu přijdeš přijde přijdeme přijdete přijdou přišel přišla "
            "přišlo přišli přišly přijď přijďme přijďte nepřijdu nepřijdeš nepřijde "
            "nepřijdeme nepřijdete nepřijdou nepřišel nepřišla nepřišlo nepřišli nepřišly"
        ).split()
    ),
    frozenset(
        (
            "účastnit účastním účastníš účastní účastníme účastníte účastnil účastnila "
            "účastnili účastnily zúčastnit zúčastním zúčastníš zúčastní zúčastníme "
            "zúčastníte zúčastnil zúčastnila zúčastnilo zúčastnili zúčastnily"
        ).split()
    ),
    frozenset(
        (
            "přihlížet přihlížím přihlížíš přihlíží přihlížíme přihlížíte přihlížejí "
            "přihlížel přihlížela přihlíželi přihlížej přihlížejme přihlížejte "
            "přihlédnout přihlédnu přihlédneš přihlédne přihlédneme přihlédnete "
            "přihlédnou přihlédl přihlédla přihlédli přihlédni přihlédněme přihlédněte"
        ).split()
    ),
    frozenset("mít mám máš má máme máte mají měl měla měli měly mělo".split()),
    frozenset("chtít chci chceš chce chceme chcete chtějí chtěl chtěla chtěli".split()),
    frozenset("vzít vezmu vezmeš vezme vezmeme vezmete vezmou vzal vzala vzali".split()),
    frozenset("jít jdu jdeš jde jdeme jdete jdou šel šla šli šly šlo".split()),
    frozenset("brát beru bereš bere bereme berete berou bral brala brali ber berme berte".split()),
    frozenset("nést nesu neseš nese neseme nesete nesou nesl nesla nesli".split()),
    frozenset("stůl stolu stole stolem stoly stolů stolům stolech".split()),
    frozenset("lístek lístku lístkem lístky lístků lístkům lístcích".split()),
    frozenset("ordinace ordinaci ordinací ordinacím ordinacích ordinacemi".split()),
    frozenset("rohlík rohlíku rohlíkem rohlíky rohlíků rohlíkům rohlících".split()),
    frozenset("roh rohu rohem rohy rohů rohům rozích".split()),
    frozenset("dát dám dáš dá dáme dáte dají dal dala dali dej dejte".split()),
    frozenset(
        "vycházet vycházím vycházíš vychází vycházíme vycházíte vycházejí vycházel "
        "vycházela vycházeli vyjít vyjdu vyjdeš vyjde vyjdeme vyjdete vyjdou "
        "vyšel vyšla vyšlo vyšli vyšly vyjdi vyjděme vyjděte".split()
    ),
    frozenset(
        (
            "vrátit vrátím vrátíš vrátí vrátíme vrátíte vrátí vrátil vrátila "
            "vrátilo vrátili vrátily vrať vraťme vraťte"
        ).split()
    ),
    frozenset("záležet záleží záleželo".split()),
    frozenset(
        (
            "být jsem jsi je jsme jste jsou byl byla bylo byli byly budu budeš bude "
            "budeme budete budou buď buďme buďte"
        ).split()
    ),
    frozenset("byt bytu bytem bytě byty bytů bytům bytech byty".split()),
    frozenset("káva kávu kávy kávě kávou káv kávám kávách kávami".split()),
    frozenset(
        (
            "jízdenka jízdenku jízdenky jízdence jízdenkou jízdenek jízdenkám jízdenkách jízdenkami"
        ).split()
    ),
    frozenset("zámek zámku zámkem zámky zámků zámkům zámcích".split()),
    frozenset(
        (
            "nalít naliju naliješ nalije nalijeme nalijete nalijí naliji nalijeme nalijte "
            "nalil nalila nalili"
        ).split()
    ),
    frozenset(
        (
            "smíchat smíchám smícháš smíchá smícháme smícháte smíchají smíchej smíchejte "
            "smíchal smíchala smíchali"
        ).split()
    ),
    frozenset(
        (
            "přidat přidám přidáš přidá přidáme přidáte přidají přidej přidejte přidal "
            "přidala přidali"
        ).split()
    ),
    frozenset(
        (
            "ochutnat ochutnám ochutnáš ochutná ochutnáme ochutnáte ochutnají ochutnej "
            "ochutnejte ochutnal ochutnala ochutnali"
        ).split()
    ),
    frozenset(
        (
            "přesunout přesunu přesuneš přesune přesuneme přesunete přesunou přesuň "
            "přesuňte přesunul přesunula přesunuli"
        ).split()
    ),
    frozenset(
        ("schůzka schůzku schůzky schůzce schůzkou schůzek schůzkám schůzkách schůzkami").split()
    ),
    frozenset(
        (
            "vyzvednout vyzvednu vyzvedneš vyzvedne vyzvedneme vyzvednete vyzvednou "
            "vyzvedni vyzvedněte vyzvedl vyzvedla vyzvedli"
        ).split()
    ),
    frozenset(
        ("zásilka zásilku zásilky zásilce zásilkou zásilek zásilkám zásilkách zásilkami").split()
    ),
    frozenset(
        (
            "objednat objednám objednáš objedná objednáme objednáte objednají objednej "
            "objednejte objednal objednala objednali"
        ).split()
    ),
)
# These are distinct words. Missing an accent is not enough lexical evidence.
_AMBIGUOUS = frozenset(("byt", "být", "byť", "kolem"))
# Aspect partners are lexical knowledge, not arbitrary removable prefixes.
_ASPECT_PAIRS = (frozenset(("činit", "učinit")),)


def regular_forms(term: str) -> set[str]:
    """Closed suffix sets for productive classes, without open-ended stem prefixes."""
    if len(term) < 4:
        return {term}
    # Productive prefixed irregular paradigms: přede+jít → přede+šel,
    # poz+být → poz+byl. Only attested prefixes; never an arbitrary word prefix.
    if term.endswith("jít") and term[:-3] in {"do", "ode", "vy", "pře", "přede", "ve", "obe"}:
        prefix = term[:-3]
        return {term} | {
            prefix + form
            for form in (
                "jdu",
                "jdeš",
                "jde",
                "jdeme",
                "jdete",
                "jdou",
                "šel",
                "šla",
                "šlo",
                "šli",
                "šly",
                "jdi",
                "jděme",
                "jděte",
            )
        }
    if term.endswith("být") and term[:-3] in {"na", "do", "u", "od", "při", "po", "z", "poz"}:
        prefix = term[:-3]
        return {term} | {
            prefix + form
            for form in (
                "budu",
                "budeš",
                "bude",
                "budeme",
                "budete",
                "budou",
                "byl",
                "byla",
                "bylo",
                "byli",
                "byly",
                "buď",
                "buďme",
                "buďte",
            )
        }
    if term.endswith("o"):
        return {term} | {
            term[:-1] + ending
            for ending in (
                "a",
                "u",
                "em",
                "ě",
                "e",
                "ům",
                "ech",
                "y",
                "ům",
            )
        }
    if term.endswith("padnout") and term[:-7] in {
        "",
        "do",
        "na",
        "od",
        "pro",
        "při",
        "roz",
        "s",
        "vy",
        "za",
        "v",
        "pře",
    }:
        return {term} | {
            term[:-4] + ending
            for ending in ("nu", "neš", "ne", "neme", "nete", "nou", "l", "la", "lo", "li", "ly")
        }
    if term.endswith("ovat"):
        root = term[:-4]
        return {term} | {
            root + x
            for x in (
                "uji",
                "uju",
                "uješ",
                "uje",
                "ujeme",
                "ujete",
                "ují",
                "ujou",
                "oval",
                "ovala",
                "ovalo",
                "ovali",
                "ovaly",
                "uj",
                "ujte",
            )
        }
    if term.endswith("at"):
        root = term[:-2]
        commands = set()
        if term in {"nechat", "ponechat", "vynechat", "zanechat", "přenechat"}:
            commands = {root, root + "me", root + "te"}
        return {term} | commands | {
            root + x
            for x in (
                "ám",
                "áš",
                "á",
                "áme",
                "áte",
                "ají",
                "al",
                "ala",
                "alo",
                "ali",
                "aly",
            )
        }
    if term.endswith(("it", "ět", "et")):
        root = term[:-2]
        return {term} | {
            root + x
            for x in (
                "ím",
                "íš",
                "í",
                "íme",
                "íte",
                "il",
                "ila",
                "ilo",
                "ili",
                "ily",
            )
        }
    if term.endswith("a"):
        root = term[:-1]
        forms = {term} | {
            root + x
            for x in (
                "u",
                "y",
                "ě",
                "e",
                "ou",
                "ám",
                "ách",
                "ami",
            )
        }
        if root.endswith("k"):
            forms.add(root[:-1] + "ce")
        return forms
    if term in {"otevřené", "zavřené", "uzavřené", "otevřená", "zavřená", "uzavřená"}:
        return regular_forms(term[:-1] + "ý")
    if term.endswith("ý"):
        return {term} | {
            term[:-1] + x
            for x in (
                "ého",
                "ému",
                "ém",
                "ým",
                "á",
                "é",
                "ou",
                "ých",
                "ými",
            )
        }
    if term[-1] not in "aeiouyáéěíóúůý":
        return {term} | {
            term + x
            for x in (
                "a",
                "u",
                "e",
                "em",
                "ovi",
                "y",
                "i",
                "ů",
                "ům",
                "ech",
                "ích",
            )
        }
    return {term}


def infinitive(term: str) -> bool:
    # Known nominal homonyms must not acquire verbal negation.
    return term not in {"byt", "účet"} and (
        term in {"být", "mít", "chtít", "vzít", "jít", "brát", "nést", "dát", "vést"}
        or len(term) >= 5
        and term.endswith(("ovat", "nout", "at", "it", "ět", "et", "jít", "být", "stát"))
    )


def matches(term: str, candidate: str, *, leak: bool = False) -> bool:
    if term == candidate:
        return True
    if term in _AMBIGUOUS and candidate in _AMBIGUOUS:
        return False
    families = [f for f in _FAMILIES if term in f]
    if not families and term not in _AMBIGUOUS:
        families = [f for f in _FAMILIES if any(plain(term) == plain(x) for x in f)]
    candidates = {candidate}
    # Strip exactly one verbal negation; never recursively consume ne-ne-ne.
    # The model still decides whether that polarity achieves the current goal.
    if infinitive(term) and candidate.startswith("ne"):
        candidates.add(candidate[2:])
    if any(c in f for c in candidates for f in families):
        # Ordinary auxiliaries in a scene do not disclose the hidden lexical answer.
        if leak and term == "být" and candidates & {"jsem", "jsi", "je", "jsme", "jste", "jsou"}:
            return False
        return True
    if term not in _AMBIGUOUS and candidate not in _AMBIGUOUS:
        variants = set().union(*families) if families else regular_forms(term)
        for pair in _ASPECT_PAIRS:
            if term in pair:
                variants.update(form for verb in pair for form in regular_forms(verb))
        return any(plain(c) == plain(form) for form in variants for c in candidates)
    return False


def surface_phrase(target: str, sentence: str) -> str | None:
    """Find bounded Czech phrase orders without crossing punctuation or lexical gaps."""
    sentence = unicodedata.normalize("NFC", sentence)
    terms = tokens(target)
    spans = list(re.finditer(r"[^\W\d_]+|\d+", sentence))
    if not terms:
        return None
    clitics = {
        "mi",
        "ti",
        "mu",
        "jí",
        "nám",
        "vám",
        "jim",
        "se",
        "si",
        "ho",
        "ji",
        "je",
        "mě",
        "tě",
        "to",
    }
    particles = {
        "už",
        "ještě",
        "vůbec",
        "dobře",
        "lépe",
        "moc",
        "hodně",
        "tolik",
        "opravdu",
        "docela",
    }
    modals = {
        "musím",
        "musíš",
        "musí",
        "musíme",
        "musíte",
        "musel",
        "musela",
        "museli",
        "můžu",
        "můžeš",
        "může",
        "můžeme",
        "můžete",
        "mohou",
        "mohl",
        "mohla",
        "mohli",
        "měl",
        "měla",
        "měli",
        "měly",
        "chci",
        "chceš",
        "chce",
        "chceme",
        "chcete",
        "chtěl",
        "chtěla",
        "chtěli",
        "bych",
        "bys",
        "by",
        "bychom",
        "byste",
    }

    def find_order(order, gaps, limit):
        for start in range(len(spans)):
            end = start
            total_skipped = 0
            for index, term in enumerate(order):
                while end < len(spans) and not matches(term, spans[end].group().casefold()):
                    if (
                        index == 0
                        or total_skipped >= limit
                        or spans[end].group().casefold() not in gaps
                    ):
                        break
                    end += 1
                    total_skipped += 1
                if end >= len(spans) or not matches(term, spans[end].group().casefold()):
                    break
                end += 1
            else:
                # Never join fragments separated by punctuation or another sentence.
                if all(
                    sentence[a.end() : b.start()].isspace()
                    for a, b in zip(spans[start:end], spans[start + 1 : end])
                ):
                    return sentence[spans[start].start() : spans[end - 1].end()]
        return None

    reflexive = len(terms) > 1 and terms[1] in {"si", "se"}
    if reflexive:
        # Second-position clitics may precede the verb and a modal/degree particle.
        found = find_order([terms[1], terms[0], *terms[2:]], clitics | particles | modals, 4)
        if found:
            return found
    found = find_order(terms, clitics | particles, 3)
    if found:
        return found
    # Fronted pronominal complements: Na tom mi záleží / V tom se nevyznám.
    # Only a single closed pronoun slot, never a free bag of sentence words.
    if infinitive(terms[0]) and len(terms) == (3 if reflexive else 2):
        preposition = terms[-1]
        if preposition in {"na", "v", "proti", "k", "o", "s", "z"}:
            pronouns = {"tom", "tomto", "tomhle", "tomu", "nich", "něm", "čem", "všem", "ničem"}
            for pronoun in pronouns:
                order = [preposition, pronoun, *([terms[1]] if reflexive else []), terms[0]]
                orders = [order]
                if reflexive:
                    orders.append([terms[1], preposition, pronoun, terms[0]])
                for order in orders:
                    found = find_order(order, clitics | particles | modals, 4)
                    if found:
                        return found
    return None
