"""Read existing provider billing metadata without submitting new inference."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from czech_tutor.integrations.soniox import SONIOX_API_URL, SONIOX_MODEL
from czech_tutor.integrations.usage_receipt import ProviderReceipt, extract_provider_receipt


@dataclass(frozen=True)
class SonioxReceipts:
    receipts: dict[str, ProviderReceipt]
    complete: bool


async def fetch_openrouter_receipt(
    client: httpx.AsyncClient, api_key: str, external_id: str
) -> ProviderReceipt | None:
    try:
        response = await client.get(
            "https://openrouter.ai/api/v1/generation",
            headers={"Authorization": f"Bearer {api_key}"},
            params={"id": external_id},
            timeout=15.0,
        )
        response.raise_for_status()
        body = response.json()
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or data.get("id") != external_id:
            return None
        receipt = extract_provider_receipt(
            {
                "id": data.get("id"),
                "model": data.get("model"),
                "usage": {"cost": data.get("total_cost")},
            }
        )
        return receipt if receipt.actual_micro is not None else None
    except (httpx.HTTPError, ValueError):
        return None


async def fetch_soniox_receipts(
    client: httpx.AsyncClient,
    api_key: str,
    *,
    start_time: datetime,
    end_time: datetime,
    client_reference_ids: set[str],
    max_pages: int = 10,
) -> SonioxReceipts:
    if (
        start_time.tzinfo is None
        or end_time.tzinfo is None
        or not timedelta() < end_time - start_time <= timedelta(days=31)
    ):
        raise ValueError("Soniox usage window must be aware, positive and at most 31 days.")
    if not 1 <= max_pages <= 100:
        raise ValueError("Usage scan must allow between 1 and 100 pages.")
    if not client_reference_ids:
        return SonioxReceipts({}, True)
    params = {
        "start_time": start_time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "end_time": end_time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "limit": "1000",
        "sort": "end_time_asc",
    }
    receipts: dict[str, ProviderReceipt] = {}
    seen_refs: set[str] = set()
    seen_cursors: set[str] = set()
    try:
        for _ in range(max_pages):
            response = await client.get(
                f"{SONIOX_API_URL}/usage-logs",
                headers={"Authorization": f"Bearer {api_key}"},
                params=params,
                timeout=15.0,
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict) or not isinstance(body.get("usage_logs"), list):
                return SonioxReceipts({}, False)
            for entry in body["usage_logs"]:
                if not isinstance(entry, dict) or entry.get("model") != SONIOX_MODEL:
                    continue
                reference = entry.get("client_reference_id")
                if not isinstance(reference, str) or reference not in client_reference_ids:
                    continue
                if reference in seen_refs:
                    # More than one billing row is ambiguous: never pick one arbitrarily.
                    receipts.pop(reference, None)
                    continue
                seen_refs.add(reference)
                receipt = extract_provider_receipt(
                    {"model": entry.get("model"), "usage": {"cost": entry.get("cost_usd")}}
                )
                if receipt.actual_micro is not None:
                    # Log UUID is not a transcription ID; preserve the ledger's remote ID.
                    receipts[reference] = receipt
            cursor = body.get("next_page_cursor")
            if cursor is None:
                return SonioxReceipts(receipts, True)
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                return SonioxReceipts({}, False)
            seen_cursors.add(cursor)
            params["cursor"] = cursor
    except (httpx.HTTPError, ValueError):
        return SonioxReceipts({}, False)
    # Partial pages cannot prove a unique reference match across the requested window.
    return SonioxReceipts({}, False)
