"""Bounded lexical evidence, not a general Czech grammar or semantic grader."""

import re
import unicodedata
from functools import cache


def tokens(value: str) -> list[str]:
    return re.findall(r"[^\W\d_]+|\d+", unicodedata.normalize("NFC", value.casefold()))


def plain(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


# Explicit irregular forms and short roots cannot be recognised by prefix matching.
_FAMILIES = (
    frozenset(
        (
            "napovědět napovím napovíš napoví napovíme napovíte napovědí "
            "napověděl napověděla napovědělo napověděli napověděly napověz napovězme napovězte"
        ).split()
    ),
    frozenset(
        (
            "jet jedu jedeš jede jedeme jedete jedou jel jela jelo jeli jely "
            "pojedu pojedeš pojede pojedeme pojedete pojedou jeď jeďme jeďte"
        ).split()
    ),
    frozenset(
        (
            "zůstat zůstanu zůstaneš zůstane zůstaneme zůstanete zůstanou "
            "zůstal zůstala zůstalo zůstali zůstaly zůstaň zůstaňme zůstaňte"
        ).split()
    ),
    frozenset("ztráta ztrátu ztráty ztrátě ztrátou ztrát ztrátám ztrátách ztrátami".split()),
    frozenset(
        (
            "vznést vznesu vzneseš vznese vzneseme vznesete vznesou vznesl vznesla "
            "vzneslo vznesli vznesly vznes vzneste vznášet vznáším vznášíš vznáší "
            "vznášíme vznášíte vznášejí vznášel vznášela vznášeli"
        ).split()
    ),
    frozenset(
        (
            "sejít sejdu sejdeš sejde sejdeme sejdete sejdou sešel sešla sešlo "
            "sešli sešly sejdi sejděme sejděte"
        ).split()
    ),
    frozenset(
        (
            "moci moct mohu můžu můžeš může můžeme můžete mohou můžou mohl mohla mohlo mohli mohly"
        ).split()
    ),
    frozenset(
        (
            "děkovat děkuji děkuju děkuješ děkuje děkujeme děkujete děkují děkujou děkoval děkovala"
        ).split()
    ),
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
    frozenset(
        "vzít vezmu vezmeš vezme vezmeme vezmete vezmou vzal vzala vzalo vzali vzaly "
        "vezmi vezměme vezměte".split()
    ),
    frozenset("jít jdu jdeš jde jdeme jdete jdou šel šla šli šly šlo".split()),
    frozenset("brát beru bereš bere bereme berete berou bral brala brali ber berme berte".split()),
    frozenset("nést nesu neseš nese neseme nesete nesou nesl nesla nesli".split()),
    frozenset("stůl stolu stole stolem stoly stolů stolům stolech".split()),
    frozenset("lístek lístku lístkem lístky lístků lístkům lístcích".split()),
    frozenset("ordinace ordinaci ordinací ordinacím ordinacích ordinacemi".split()),
    frozenset("rohlík rohlíku rohlíkem rohlíky rohlíků rohlíkům rohlících".split()),
    frozenset("roh rohu rohem rohy rohů rohům rozích".split()),
    frozenset("dát dám dáš dá dáme dáte dají dal dala dalo dali daly dej dejme dejte".split()),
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
_AMBIGUOUS = frozenset(("byt", "být", "byť", "kolem", "jed", "jeď"))
# Aspect partners are lexical knowledge, not arbitrary removable prefixes.
_ASPECT_PAIRS = (frozenset(("činit", "učinit")),)


# Closed paradigms for stem changes that suffix substitution cannot recover.
# Prefixes remain part of the lexeme; these do not license arbitrary stripping.
_ALTERNATING_VERBS = {
    "vzdát": frozenset(
        "vzdát vzdám vzdáš vzdá vzdáme vzdáte vzdají "
        "vzdal vzdala vzdalo vzdali vzdaly vzdej vzdejme vzdejte".split()
    ),
    "otevřít": frozenset(
        "otevřít otevřu otevřeš otevře otevřeme otevřete otevřou "
        "otevřel otevřela otevřelo otevřeli otevřely otevři".split()
    ),
    "zavřít": frozenset(
        "zavřít zavřu zavřeš zavře zavřeme zavřete zavřou zavřel zavřela zavřelo "
        "zavřeli zavřely zavři".split()
    ),
    "zalít": frozenset(
        (
            "zalít zaliji zaliju zaliješ zalije zalijeme zalijete zalijí zalijou "
            "zaleju zaleješ zaleje zalejeme zalejete zalejí zalejou "
            "zalil zalila zalilo zalili zalily zalij zalijme zalijte zalej zalejme zalejte"
        ).split()
    ),
    "ujmout": frozenset(
        (
            "ujmout ujmu ujmeš ujme ujmeme ujmete ujmou "
            "ujal ujala ujalo ujali ujaly ujmi ujměme ujměte"
        ).split()
    ),
}


def regular_forms(term: str) -> set[str]:
    """Closed suffix sets for productive classes, without open-ended stem prefixes."""
    if term in _ALTERNATING_VERBS:
        return set(_ALTERNATING_VERBS[term])
    if len(term) < 4:
        return {term}
    if term.endswith("tisknout") and term[:-8] in {"", "vy", "o", "pře", "do", "na"}:
        return {term} | {
            term[:-4] + ending
            for ending in (
                "nu neš ne neme nete nou ni něme něte l la lo li ly nul nula nulo nuli nuly"
            ).split()
        }
    if term == "podat":
        return {term} | {
            "po" + form
            for form in (
                "dám dáš dá dáme dáte dají dal dala dalo dali daly dej dejme dejte"
            ).split()
        }
    # Productive prefixed irregular paradigms: přede+jít → přede+šel,
    # poz+být → poz+byl. Only attested prefixes; never an arbitrary word prefix.
    if term.endswith("psat") and term[:-4] in {"na", "pode", "pře", "za", "se", "vy", "ode"}:
        return {term} | {
            term[:-4] + form
            for form in (
                "píšu píši píšeš píše píšeme píšete píšou píší piš pišme pište "
                "psal psala psalo psali psaly"
            ).split()
        }
    if term.endswith("slat") and term[:-4] in {"po", "ode", "za", "vy", "přepo", "roze"}:
        return {term} | {
            term[:-4] + form
            for form in ("šlu šleš šle šleme šlete šlou šli slal slala slalo slali slaly").split()
        }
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
        elif term in {"dělat", "udělat", "vydělat", "předělat", "rozdělat"}:
            commands = {root + ending for ending in ("ej", "ejme", "ejte")}
        return (
            {term}
            | commands
            | {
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
        )
    if term.endswith("myslet") and term[:-6] in {"", "roz", "pro", "do", "vy", "za", "po", "od"}:
        return {term} | {
            term[:-2] + ending
            for ending in ("ím íš í íme íte el ela elo eli ely i eme ete").split()
        }
    if term.endswith(("it", "ět", "et")):
        root = term[:-2]
        commands = set()
        if term in {"mluvit", "domluvit", "promluvit", "odmluvit"}:
            commands = {root + ending for ending in ("", "me", "te")}
        elif term == "prodloužit":
            commands = {"prodluž" + ending for ending in ("", "me", "te")}
        return (
            {term}
            | commands
            | {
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
        )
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
        term in _ALTERNATING_VERBS
        or term
        in {
            "být",
            "mít",
            "chtít",
            "vzít",
            "jít",
            "jet",
            "brát",
            "nést",
            "dát",
            "vést",
            "vznést",
            "moci",
            "moct",
        }
        or len(term) >= 5
        and term.endswith(("ovat", "nout", "at", "it", "ět", "et", "jít", "být", "stát"))
    )


def matches(term: str, candidate: str, *, leak: bool = False) -> bool:
    if term == candidate:
        return True
    # A negative headword still requires negative evidence (nemít -> nemám).
    # Never strip negation recursively or accept positive evidence for that headword.
    if (
        term.startswith("ne")
        and not term[2:].startswith("ne")
        and infinitive(term[2:])
        and candidate.startswith("ne")
        and not candidate[2:].startswith("ne")
    ):
        return matches(term[2:], candidate[2:], leak=leak)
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


_DATIVE = frozenset(
    "někomu mi ti mu jí nám vám jim mně tobě jemu sobě mamince sestře ženě kolegyni "
    "kamarádce dceři paní přítelkyni rodině kolegům rodičům dětem lidem".split()
)
_POSSESSIVE = frozenset("naši vaši svou moji tvoji svoji mou tvou jeho její jejich".split())


def object_modifier(word: str, term: str) -> bool:
    # Instrumental attributes. A bare -ím can also be a finite verb.
    if term.endswith("em") and len(term) >= 5:
        return word in {"tím", "mým", "tvým", "naším", "vaším", "svým"} or (
            len(word) >= 5 and word.endswith(("ým", "nním", "rním", "čním", "dním", "šním"))
        )
    # Feminine object modifiers. Do not bridge arbitrary objects or verbs.
    if term.endswith("y") and word.endswith("é") and len(word) >= 5:
        return True
    return term.endswith("u") and (
        word in _POSSESSIVE or (len(word) >= 5 and word.endswith(("ou", "ní", "ší")))
    )


_PHRASE_GAPS = frozenset(
    (
        "jsem jsi jsme jste jsou byl byla byli byly bylo bych bys by bychom byste "
        "musím musíš musí musíme musíte musel musela museli můžu mohu můžeš může "
        "můžeme můžete mohou mohl mohla mohli chci chceš chce chceme chcete chtěl "
        "chtěla chtěli měl měla měli měly mi ti mu jí nám vám jim mně tobě jemu "
        "němu ní se si ho ji je mě tě to tom tomu tomto tomhle nich něm čem všem "
        "ničem už ještě vůbec dobře lépe moc hodně tolik opravdu docela hned prosím "
        "rychle spolu zítra dnes tedy taky také teď tu ten ta ty tuto toho tomto na chvíli jen fakt"
    ).split()
)

# Closed grammatical complements, never arbitrary content-word gaps. These
# dependent genitives can follow a fronted nominal object (souhlas trenéra).
_GENITIVE_DEPENDENTS = frozenset(
    "trenéra trenérky vedoucí správce ředitelky ředitele učitele učitelky "
    "kolegy kolegyně lékaře lékařky rodičů zaměstnavatele zaměstnavatelky".split()
)
_PERSONAL_COMPANIONS = frozenset("mnou tebou ním ní námi vámi nimi sebou".split())
_PARTICIPLE_REPAIR = re.compile(
    r"\b([^\W\d_]{2,}l)[aoyi]?\s*(?:…|\.{3})\s*(?:(?:teda|vlastně|tedy)\s+)?"
    r"(\1[aoyi]?)\b",
    re.IGNORECASE,
)


def contains(target: str, text: str, *, leak: bool = False) -> bool:
    """Bounded lexical evidence; polarity, roles and goal still need semantic grading.

    Keep the complement order but allow a fronted complement, second-position
    clitics and the explicit dative placeholder. Never join separate clauses or
    arbitrary intervening content words. Leak checks deliberately need only one
    content word: even part of an answer can disclose it.
    """
    terms = tokens(target)
    if not terms:
        return False
    if leak:
        content = [
            term for term in terms if (len(term) >= 4 or infinitive(term)) and term != "někomu"
        ]
        content = content or [term for term in terms if term != "někomu"]
        return any(matches(term, word, leak=True) for term in content for word in tokens(text))

    # Immediate repair of a past participle (řekl… řekla). Retain the final
    # ending, never bridge a sentence boundary, a new actor or a changed stem.
    if "…" in text or "..." in text:
        text = _PARTICIPLE_REPAIR.sub(r"\2", text)

    # Preserve complete curated expressions containing punctuation. A phrase
    # without punctuation cannot gain evidence from disconnected sentences.
    literal = re.escape(unicodedata.normalize("NFC", target.casefold()).strip().rstrip(".!?…"))
    literal = literal.replace(r"\ ", r"\s+")
    if re.search(r"(?<!\w)" + literal + r"(?!\w)", unicodedata.normalize("NFC", text.casefold())):
        return True

    # sis/ses are fused second-person auxiliary + reflexive, not new lexemes.
    clauses = [tokens(clause) for clause in re.split(r"[,;.!?\n:]+", text)]
    clauses = [
        [
            part
            for word in clause
            for part in {"sis": ("jsi", "si"), "ses": ("jsi", "se")}.get(word, (word,))
        ]
        for clause in clauses
    ]
    verbal_head = infinitive(terms[0]) or any(
        terms[0] in family and any(infinitive(form) for form in family) for family in _FAMILIES
    )
    movable = {"si", "se", "někomu"}
    if verbal_head:
        movable |= {"mi", "ti", "mu", "jí", "nám", "vám", "jim"}
    slots = [term for term in terms if term in movable]
    core = [term for term in terms if term not in movable]
    # User-written sentences are not a licence for factorial slot permutations.
    # Long/repeated-slot entries keep the direct matching path above.
    if len(terms) > 12 or len(slots) > 2:
        return False
    if not core:
        return any(all(term in clause for term in terms) for clause in clauses)

    orders = [core]
    if verbal_head:
        # Czech permits the verb before or after a fronted complement, but
        # prepositions and their complements must not be arbitrarily permuted.
        orders += [
            core[1:index] + [core[0]] + core[index:]
            for index in range(2, len(core) + 1)
            if core[index - 1]
            not in {"na", "v", "ve", "za", "o", "k", "ke", "s", "se", "z", "ze", "proti"}
        ]
    if len(core) == 2 and core[0].endswith(("ně", "něji")) and infinitive(core[1]):
        # A manner adverb can also follow its verb.
        orders.append(core[::-1])
    for slot in slots:
        orders = [order[:i] + [slot] + order[i:] for order in orders for i in range(len(order) + 1)]

    @cache
    def token_matches(term: str, word: str) -> bool:
        if term == "někomu":
            # ji (accusative) and jí (dative) differ only by a vowel length.
            return word in _DATIVE or (len(word) >= 5 and word.endswith("ovi"))
        return matches(term, word)

    def ordered_at(order: list[str], clause: list[str], start: int) -> bool:
        # Try both consuming and skipping an ambiguous clitic (je, to, ...).
        def walk(index: int, pos: int, skipped: int) -> bool:
            if index == len(order):
                return True
            if pos == len(clause):
                return False
            if token_matches(order[index], clause[pos]) and walk(index + 1, pos + 1, skipped):
                return True
            if verbal_head and index > 0 and skipped <= 4:
                # Consume the entire prepositional phrase; neither a naked
                # preposition nor the wrong case becomes a generic gap.
                if (
                    pos + 1 < len(clause)
                    and clause[pos] in {"s", "se"}
                    and clause[pos + 1] in _PERSONAL_COMPANIONS
                    and walk(index, pos + 2, skipped + 2)
                ):
                    return True
                if (
                    infinitive(order[index])
                    and not infinitive(order[index - 1])
                    and clause[pos] in _GENITIVE_DEPENDENTS
                    and walk(index, pos + 1, skipped + 1)
                ):
                    return True
            return (
                index > 0
                and skipped < 6
                and (clause[pos] in _PHRASE_GAPS or object_modifier(clause[pos], order[index]))
                and walk(index, pos + 1, skipped + 1)
            )

        return walk(0, start, 0)

    return any(
        ordered_at(order, clause, start)
        for clause in clauses
        for order in orders
        for start in range(len(clause))
    )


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
