from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation

_MAX_ACTUAL_MICRO = 2**63 - 1
_MAX_IDENTIFIER_BYTES = 255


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
