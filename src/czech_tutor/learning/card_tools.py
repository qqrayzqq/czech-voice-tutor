"""Card helpers with durable per-user request reservations."""

import asyncio
import hashlib
import json
import unicodedata
from collections import OrderedDict
from datetime import timedelta
from functools import lru_cache
from time import monotonic
from weakref import WeakValueDictionary

import httpx

from czech_tutor.integrations import deepl, speech
from czech_tutor.learning.content import ALIASES, ENTRIES, LANGS, LEXICON, Problem, key, require
from czech_tutor.learning.recordings import card_recording
from czech_tutor.learning.reservations import finish, reserve
from czech_tutor.learning.supplementary import vocabulary
from czech_tutor.tutor.errors import TTSError


async def run_api(api, *args, **kwargs):
    if callable(getattr(api, "arun", None)):
        return await api.arun(*args, **kwargs)
    return api.run(*args, **kwargs)


@lru_cache(maxsize=1)
def supplementary_words():
    return [(term, meanings) for term, meanings, _ in vocabulary().values()]


def dictionary(text, language, reverse):
    pairs = [
        (ENTRIES[ALIASES.get(id, id)]["target_cs"], row["translation"][language])
        for id, row in ENTRIES.items()
        if reverse or id not in ALIASES
    ]
    pairs.extend((term, meanings[LANGS.index(language)]) for term, meanings in LEXICON.items())
    pairs.extend(
        (term, meanings[LANGS.index(language)]) for term, meanings in supplementary_words()
    )
    if (
        reverse
        and key(text)
        == {"ru": "записаться", "uk": "записатися", "en": "book an appointment"}[language]
    ):
        return "objednat se"
    query = key(text)
    matches = {}
    for term, translation in pairs:
        if key(translation if reverse else term) == query:
            result = term if reverse else translation
            matches.setdefault(key(result), result)
    if reverse and "objednat se" in matches:
        matches.pop("se objednat", None)
    # A known but ambiguous meaning is still a dictionary hit. Do not send it out.
    require(len(matches) <= 1, 503, "translation_unavailable")
    return next(iter(matches.values()), None)


AUDIO_VERSION = "personal-v1"


class CardTools:
    def __init__(self, *, voice_key="", deepl_key="", voice="nadine", examples=None):
        self.examples = examples
        self._voice_key = voice_key
        self._deepl_key = deepl_key if deepl_key.endswith(":fx") else ""
        self._voice = voice
        self._cache = OrderedDict()
        self._locks = WeakValueDictionary()
        self._slots = asyncio.Semaphore(4)

    @property
    def speech_enabled(self):
        return (
            bool(self._voice_key)
            and self._voice in speech.SPEECH_VOICES
            and speech.SPEECH_MODEL == "heygen/heygen-voice-1-turbo:free"
        )

    @property
    def translation_enabled(self):
        return bool(self._deepl_key)

    def _expire(self, cache_key, expires):
        cached = self._cache.get(cache_key)
        if cached and cached[0] == expires:
            del self._cache[cache_key]

    def _remember(self, cache_key, value, seconds):
        expires = monotonic() + seconds
        self._cache[cache_key] = expires, value
        asyncio.get_running_loop().call_later(seconds, self._expire, cache_key, expires)
        if len(self._cache) > 64:
            self._cache.popitem(last=False)

    def discard(self, uid, card_id=None):
        for cache_key in list(self._cache):
            if cache_key[0] == uid and (card_id is None or card_id == cache_key[1]):
                del self._cache[cache_key]

    async def _fetch(self, audio, text, source, target):
        try:
            async with httpx.AsyncClient(trust_env=False) as client:
                if audio:
                    return await speech.synthesize_speech(
                        client, self._voice_key, text, self._voice
                    )
                async with asyncio.timeout(15):
                    value = await deepl.translate(
                        client, self._deepl_key, text, target, None, source_language=source
                    )
                value = value.strip()
                require(
                    bool(value)
                    and len(value) <= (160 if target == "cs" else 300)
                    and value.isprintable(),
                    503,
                    "translation_unavailable",
                )
                return value
        except deepl.TranslationThrottled:
            raise Problem(429, "limit") from None
        except deepl.TranslationLimit:
            raise Problem(429, "translation_budget") from None
        except (TTSError, deepl.TranslationUnavailable, TimeoutError, httpx.HTTPError):
            raise Problem(
                503, "audio_unavailable" if audio else "translation_unavailable"
            ) from None

    async def lookup(self, api, cmd, *, audio=False):
        def read(lib):
            versions = tuple(
                lib.permission(p)["revision"] for p in ("text_practice", "vocabulary_practice")
            )
            if audio:
                card = lib.owned("card", cmd.card_id)
                require(card["status"] == "active", 404, "not_found")
                return card["target_cs"], versions
            return cmd.text, versions

        initial = await run_api(api, read)
        text = unicodedata.normalize("NFC", initial[0])
        if audio:
            clip = card_recording(speech.spoken_letter(text), self._voice)
            if clip is not None:
                return bytes(clip)
            require(self.speech_enabled, 503, "audio_unavailable")
            require(
                all("LATIN" in unicodedata.name(c, "") for c in text if c.isalpha()),
                503,
                "audio_unavailable",
            )
            try:
                speech.validate_spoken_text(text)
            except TTSError:
                raise Problem(503, "audio_unavailable") from None
            kind, source, target = "speech", "cs", self._voice
        else:
            reverse = cmd.direction == "to_cs"
            answer = dictionary(text, cmd.language, reverse)
            if answer:
                return answer
            require(self.translation_enabled, 503, "translation_unavailable")
            kind = "translate" if self._deepl_key else "word"
            source, target = (cmd.language, "cs") if reverse else ("cs", cmd.language)

        async def fetch():
            return await self._fetch(audio, text, source, target)

        card_id = cmd.card_id if audio else None
        audio_digest = hashlib.sha256(json.dumps(
            [text, self._voice, speech.SPEECH_MODEL, AUDIO_VERSION]
        ).encode()).hexdigest() if audio else None
        # A synthesis operation belongs to owner + spoken content, not a card UUID.
        # Distinct request-scoped providers therefore share the durable pending lease.
        payload = ([api.uid, kind, audio_digest, initial[1]] if audio else
                   [api.uid, kind, card_id, source, target, text, initial[1]])
        return await self._run(
            api, cmd, read, initial, kind, payload, fetch, max(40, len(text)), card_id,
            audio_digest=audio_digest
        )

    async def example(self, api, cmd):
        def read(lib):
            level = lib.execute("SELECT level FROM profile WHERE user_id=?").fetchone()["level"]
            return (
                level,
                lib.permission("text_practice")["revision"],
                lib.permission("vocabulary_practice")["revision"],
            )

        initial = await run_api(api, read)
        require(self.examples is not None, 503, "example_unavailable")
        text = unicodedata.normalize("NFC", cmd.target_cs)
        require(
            any(c.isalpha() for c in text)
            and all("LATIN" in unicodedata.name(c, "") for c in text if c.isalpha())
        )
        payload = [
            api.uid,
            "example",
            text,
            cmd.translation,
            cmd.language,
            cmd.variant,
            cmd.exclude_example,
            initial,
        ]

        async def fetch():
            options = {"exclude_example": cmd.exclude_example} if cmd.exclude_example else {}
            value = await self.examples.generate(
                text, cmd.translation, cmd.language, initial[0], cmd.variant, **options
            )
            require(
                not cmd.exclude_example or key(value) != key(cmd.exclude_example),
                503,
                "example_unavailable",
            )
            return value

        return await self._run(api, cmd, read, initial, "example", payload, fetch, 1)

    async def _run(
        self, api, cmd, read, initial, kind, payload, fetch, units, card_id=None,
        *, audio_digest=None,
    ):
        digest = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
        cache_key = (api.uid, card_id, digest)
        # Only identical requests wait for one another. A long synthesis must not leave
        # an unrelated translation queued until after its browser timeout.
        lock = self._locks.setdefault(digest, asyncio.Lock())
        async with lock:
            cached = self._cache.get(cache_key)
            hit = cached is not None and cached[0] > monotonic()

            def claim(lib, command):
                nonlocal cached, hit
                require(read(lib) == initial, 409, "stale")
                if audio_digest:
                    stored = lib.execute(
                        "SELECT payload FROM personal_audio WHERE user_id=? AND digest=?",
                        audio_digest,
                    ).fetchone()
                    if stored:
                        cached, hit = (float("inf"), bytes(stored["payload"])), True
                previous = lib.execute(
                    "SELECT digest FROM receipt WHERE user_id=? AND request_id=?",
                    command.request_id,
                ).fetchone()
                if previous:
                    require(digest in previous["digest"].split(":"), 409, "conflict")
                    require(hit, 409, "stale")
                elif hit:
                    # Even a coalesced click has its own UUID. Never send it on cache eviction.
                    recent = lib.execute(
                        "SELECT count(*) FROM receipt WHERE user_id=? AND at>? "
                        "AND digest LIKE 'reuse:%'",
                        (lib.now - timedelta(minutes=1)).isoformat(),
                    ).fetchone()[0]
                    require(recent < 120, 429, "limit")
                    lib.execute(
                        "INSERT INTO receipt VALUES(?,?,?,?,?)",
                        command.request_id,
                        "reuse:" + digest,
                        None,
                        lib.at,
                    )
                if hit:
                    return None
                require(not self._slots.locked(), 429, "limit")
                return reserve(
                    lib, command.request_id, kind, digest, units,
                    pending_code="audio_pending" if audio_digest else "stale",
                )

            prefix = await run_api(api, claim, cmd, remember=False)
            if hit:
                value = cached[1]
                if isinstance(value, tuple):
                    raise Problem(*value)
                return value
            success = False
            try:
                async with self._slots:
                    value = await fetch()
                def save(lib, _):
                    nonlocal value
                    require(read(lib) == initial, 409, "stale")
                    if audio_digest:
                        pending = lib.execute(
                            "SELECT digest FROM receipt WHERE user_id=? AND request_id=?",
                            cmd.request_id,
                        ).fetchone()
                        require(pending and pending["digest"] == prefix + ":pending", 409, "stale")
                        require(isinstance(value, bytes) and 0 < len(value) <= 5_000_000,
                                503, "audio_unavailable")
                        lib.execute(
                            "INSERT INTO personal_audio VALUES(?,?,?,?,?) "
                            "ON CONFLICT(user_id,digest) DO NOTHING",
                            audio_digest, card_id, value, lib.at,
                        )
                        value = bytes(lib.execute(
                            "SELECT payload FROM personal_audio WHERE user_id=? AND digest=?",
                            audio_digest,
                        ).fetchone()[0])
                await run_api(api, save, cmd, remember=False)
                success = True
            except Problem as exc:
                if exc.status in (429, 503):
                    self._remember(cache_key, (exc.status, exc.code), 10)
                raise
            finally:
                await asyncio.to_thread(finish, api, cmd.request_id, prefix, success)
            # A second audio cache could survive erasure in another process.
            if not audio_digest:
                self._remember(cache_key, value, 1800)
            return value
