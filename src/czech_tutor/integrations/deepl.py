"""Translate a saved Czech fragment with its enclosing sentence as optional context."""

import httpx
from pydantic import BaseModel, Field, ValidationError


class TranslationUnavailable(Exception):
    pass


class TranslationLimit(Exception):
    pass


class TranslationThrottled(TranslationLimit):
    """Short-term provider pressure, distinct from exhausted account quota."""


class _Translation(BaseModel):
    text: str = Field(min_length=1)


class _Result(BaseModel):
    translations: list[_Translation] = Field(min_length=1, max_length=1)


async def translate(
    client: httpx.AsyncClient,
    api_key: str,
    text: str,
    language: str,
    context: str | None,
    *,
    source_language: str = "CS",
) -> str:
    host = "api-free.deepl.com" if api_key.endswith(":fx") else "api.deepl.com"
    body = {"text": [text], "source_lang": source_language.upper(), "target_lang": language.upper()}
    if context:
        body["context"] = context
    try:
        response = await client.post(
            f"https://{host}/v2/translate",
            json=body,
            headers={"Authorization": f"DeepL-Auth-Key {api_key}"},
            timeout=10.0,
            follow_redirects=False,
        )
        if response.status_code in (429, 529):
            raise TranslationThrottled
        if response.status_code == 456:
            raise TranslationLimit
        response.raise_for_status()
        result = _Result.model_validate_json(response.content).translations[0].text.strip()
        if not result:
            raise TranslationUnavailable
        return result
    except (httpx.HTTPError, ValidationError):
        raise TranslationUnavailable from None
