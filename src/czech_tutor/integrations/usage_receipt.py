import re
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation

_MAX_ACTUAL_MICRO = 2**63 - 1
_MAX_IDENTIFIER_BYTES = 255
LUNA_MODEL = "gpt-6-luna"
OPENAI_RECEIPT_PREFIX = "openai:"


@dataclass(frozen=True)
class ProviderReceipt:
    actual_micro: int | None
    external_id: str | None
    model: str | None


def _actual_micro(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, str | int | float | Decimal):
        return None
    try:
        cost = Decimal(str(value))
        if not cost.is_finite() or cost < 0:
            return None
        # Shift the exponent without Decimal context rounding before the ceiling.
        parts = cost.as_tuple()
        micro = Decimal((parts.sign, parts.digits, parts.exponent + 6))
        if micro > _MAX_ACTUAL_MICRO:
            return None
        return int(micro.to_integral_value(rounding=ROUND_CEILING))
    except (InvalidOperation, ValueError, OverflowError):
        return None


def _identifier(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        return None
    try:
        if len(value.encode("utf-8")) > _MAX_IDENTIFIER_BYTES:
            return None
    except UnicodeEncodeError:
        return None
    return value


def extract_provider_receipt(data: object) -> ProviderReceipt:
    if not isinstance(data, dict):
        return ProviderReceipt(None, None, None)
    usage = data.get("usage")
    actual = _actual_micro(usage.get("cost")) if isinstance(usage, dict) else None
    return ProviderReceipt(actual, _identifier(data.get("id")), _identifier(data.get("model")))


def _luna_cost_micro(usage: object) -> int | None:
    if not isinstance(usage, dict):
        return None
    details = usage.get("prompt_tokens_details", {})
    if not isinstance(details, dict):
        return None
    prompt = usage.get("prompt_tokens")
    output = usage.get("completion_tokens")
    cached = details.get("cached_tokens", 0)
    written = details.get("cache_write_tokens", 0)
    if any(type(n) is not int or n < 0 for n in (prompt, output, cached, written)):
        return None
    if cached + written > prompt:
        return None
    # Standard short-context text, USD per million tokens: ordinary .10,
    # cache reads .01, cache writes .125, output .50 (includes reasoning).
    ordinary = prompt - cached - written
    nano_usd = ordinary * 100 + cached * 10 + written * 125 + output * 500
    micro_usd = (nano_usd + 999) // 1000
    return micro_usd if micro_usd <= _MAX_ACTUAL_MICRO else None


def extract_openai_receipt(data: object) -> ProviderReceipt:
    if not isinstance(data, dict):
        return ProviderReceipt(None, None, None)
    model = _identifier(data.get("model"))
    remote_id = _identifier(data.get("id"))
    # Historical unprefixed ledger IDs belong to OpenRouter's generation lookup.
    external_id = OPENAI_RECEIPT_PREFIX + remote_id if remote_id else None
    cost = None
    if (
        model and re.fullmatch(rf"{LUNA_MODEL}(?:-\d{{4}}-\d{{2}}-\d{{2}})?", model)
        and data.get("service_tier", "default") == "default"
    ):
        cost = _luna_cost_micro(data.get("usage"))
    return ProviderReceipt(cost, external_id, model)
