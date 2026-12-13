"""Bounded, single-attempt HeyGen synthesis and in-memory MP3 encoding."""

import asyncio
import math
import re
import unicodedata

import httpx
import lameenc

from czech_tutor.tutor.errors import TTSError

# Temporary free endpoint; never fall back to the paid model when it retires.
SPEECH_MODEL = "heygen/heygen-voice-1-turbo:free"
SPEECH_VOICES = (
    "nadine",
    "tabitha",
    "bram",
    "gareth",
    "noelle",
    "meredith",
    "sabrina",
    "lucian",
    "weston",
    "vincent",
)
MAX_SPEECH_CHARS = 4000
_SPOKEN_ACRONYMS = {
    "ČSSZ": "čé es es zet",
    "OSSZ": "ó es es zet",
    "VZP": "vé zet pé",
    "DPH": "dé pé há",
    "OSVČ": "ó es vé čé",
    "ČR": "čé er",
}
_ACRONYM_PATTERN = re.compile(r"(?<!\w)(?:" + "|".join(_SPOKEN_ACRONYMS) + r")(?!\w)")
MAX_PCM_BYTES = 44100 * 2 * 180
MAX_MP3_BYTES = 2 * 1024 * 1024
PCM_CHUNK_BYTES = 64 * 1024


# Keep at most 600 ms of 44.1 kHz mono s16 until the stream ends.
_FRAME = 882
_TAIL = 30 * _FRAME * 2


def _trim_detached_tail(pcm: bytes, text: str) -> bytes:
    """Only remove isolated low-level noise after a strong vowel ending."""
    if not re.search(r"[aeiouyáéěíóúůý][.!?,…»”]*$", text.strip().lower()):
        return pcm
    samples = memoryview(pcm).cast("h")
    offset = len(samples) % _FRAME
    levels = [
        math.isqrt(sum(x * x for x in samples[i : i + _FRAME]) // _FRAME)
        for i in range(offset, len(samples), _FRAME)
    ]
    # 40 ms near silence, then 60–360 ms softly audible, no later speech.
    for i in range(max(4, len(levels) - 20), len(levels) - 4):
        if max(levels[i : i + 2]) > 65:
            continue
        peak = max(levels[max(0, i - 10) : i])
        end = levels[i + 2 :]
        if (
            peak >= 1850
            and 85 <= max(end) <= min(360, peak // 12)
            and sum(level >= 75 for level in end) >= 3
        ):
            # Fade only the quiet frame we keep, avoiding a click at the cut.
            stop = offset + (i + 1) * _FRAME
            result = bytearray(pcm[: 2 * stop])
            quiet = memoryview(result).cast("h")[-_FRAME:]
            for j, sample in enumerate(quiet):
                quiet[j] = round(sample * (1 - j / (_FRAME - 1)))
            return bytes(result)
    return pcm


def validate_spoken_text(value: str) -> None:
    # Brackets are provider control tags, including non-spoken arbitrary text.
    # Preserve the exact transcript instead of silently deleting its contents.
    if (
        not value.strip()
        or len(value) > MAX_SPEECH_CHARS
        or re.search(r"[\[\]`]|https?://|www\.", value, re.IGNORECASE)
    ):
        raise TTSError("Reply is unsuitable for speech.")


def spoken_letter(value: str) -> str:
    # A standalone letter, never the preposition in e.g. "Z Prahy".
    return "zet" if value.strip() in {"Z", "Z."} else value


def _prepare_spoken_text(value: str) -> str:
    validate_spoken_text(value)
    value = spoken_letter(value)

    # Exact tokens only: preserve the saved reply and never guess unknown abbreviations.
    def pronounce(match: re.Match[str]) -> str:
        # Python's \w omits combining marks and invisible joiners attached to a token.
        for position in (match.start() - 1, match.end()):
            if 0 <= position < len(value):
                category = unicodedata.category(value[position])
                if category.startswith("M") or category == "Cf":
                    return match[0]
        return _SPOKEN_ACRONYMS[match[0]]

    spoken = _ACRONYM_PATTERN.sub(pronounce, value)
    validate_spoken_text(spoken)
    return spoken


def _create_mp3_encoder() -> lameenc.Encoder:
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(64)
    encoder.set_in_sample_rate(44100)
    encoder.set_channels(1)
    encoder.set_quality(2)
    encoder.silence()
    return encoder


def encode_mp3(pcm: bytes) -> bytes:
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_PCM_BYTES:
        raise TTSError("Invalid PCM audio.")
    encoder = _create_mp3_encoder()
    audio = bytes(encoder.encode(pcm) + encoder.flush())
    if not audio or len(audio) > MAX_MP3_BYTES:
        raise TTSError("Invalid encoded speech size.")
    return audio


async def _encode_mp3_chunk(encoder: lameenc.Encoder, pcm: bytes | None) -> bytes:
    """Finish the one bounded worker before propagating cancellation."""
    worker = asyncio.create_task(
        asyncio.to_thread(encoder.flush) if pcm is None else asyncio.to_thread(encoder.encode, pcm)
    )
    try:
        return bytes(await asyncio.shield(worker))
    except asyncio.CancelledError:
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not worker.cancelled():
            worker.exception()
        raise


async def synthesize_speech(
    client: httpx.AsyncClient,
    api_key: str,
    text: str,
    voice: str,
) -> bytes:
    """Never retry an ambiguous paid POST; callers persist its reservation first."""
    text = _prepare_spoken_text(text)
    if voice not in SPEECH_VOICES or not api_key:
        raise TTSError("Invalid speech configuration.")
    try:
        async with asyncio.timeout(45):
            async with client.stream(
                "POST",
                "https://openrouter.ai/api/v1/audio/speech",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": SPEECH_MODEL,
                    "input": text,
                    "voice": voice,
                    "response_format": "pcm",
                    "provider": {
                        "only": ["heygen"],
                        "allow_fallbacks": False,
                        "options": {"heygen": {"language": "cs"}},
                    },
                },
                timeout=httpx.Timeout(40, connect=5),
                follow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise TTSError("Speech provider rejected the request.")
                if response.headers.get("content-type", "").split(";")[0] != "audio/pcm":
                    raise TTSError("Unexpected speech content type.")
                encoder = _create_mp3_encoder()
                tail = b""
                pcm_size = 0
                audio = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=PCM_CHUNK_BYTES):
                    pcm_size += len(chunk)
                    if pcm_size > MAX_PCM_BYTES:
                        raise TTSError("Speech response exceeds the audio limit.")
                    if len(chunk) % 2:
                        raise TTSError("Invalid PCM audio.")
                    block = tail + chunk
                    tail = block[-_TAIL:]
                    if len(block) <= _TAIL:
                        continue
                    encoded = await _encode_mp3_chunk(encoder, block[:-_TAIL])
                    if len(audio) + len(encoded) > MAX_MP3_BYTES:
                        raise TTSError("Invalid encoded speech size.")
                    audio.extend(encoded)
                if not pcm_size:
                    raise TTSError("Invalid PCM audio.")
                audio.extend(await _encode_mp3_chunk(encoder, _trim_detached_tail(tail, text)))
                if len(audio) > MAX_MP3_BYTES:
                    raise TTSError("Invalid encoded speech size.")
                encoded = await _encode_mp3_chunk(encoder, None)
                if not audio and not encoded or len(audio) + len(encoded) > MAX_MP3_BYTES:
                    raise TTSError("Invalid encoded speech size.")
                audio.extend(encoded)
                return bytes(audio)
    except (httpx.HTTPError, TimeoutError, RuntimeError, ValueError) as error:
        if isinstance(error, TTSError):
            raise
        raise TTSError("Speech synthesis failed.") from None
