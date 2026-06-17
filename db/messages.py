from datetime import datetime, timezone
from typing import Any, TypeAlias

from db.client import table, response_data


RawBurstPart: TypeAlias = dict[str, Any]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalise_raw_burst_parts(raw_burst_parts: object | None) -> list[str]:
    if raw_burst_parts is None:
        return []

    return [
        str(item.get("body") or item) if isinstance(item, dict) else str(item)
        for item in raw_burst_parts
    ]


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def insert_message(
    prospect_id: str,
    direction: str,
    body: str,
    instagram_msg_id: str | None = None,
    sent_at: datetime | None = None,
    seen_at: datetime | None = None,
    delivered_at: datetime | None = None,
    is_burst_group: bool = False,
    raw_burst_parts: (
        list[str]
        | tuple[str, ...]
        | list[RawBurstPart]
        | tuple[RawBurstPart, ...]
        | None
    ) = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "prospect_id": prospect_id,
        "direction": direction,
        "body": body,
        "instagram_msg_id": instagram_msg_id,
        "sent_at": sent_at or _utc_now(),
        "seen_at": seen_at,
        "delivered_at": delivered_at,
        "is_burst_group": is_burst_group,
        "raw_burst_parts": _normalise_raw_burst_parts(raw_burst_parts),
    }

    result = table("messages").insert(payload).select("*").single().execute()
    return response_data(result)[0]


def list_messages_for_prospect(
    prospect_id: str,
    limit: int = 100,
    offset: int = 0,
    direction: str | None = None,
) -> list[dict[str, Any]]:
    query = table("messages").select("*").eq("prospect_id", prospect_id)

    if direction:
        query = query.eq("direction", direction)

    result = query.order("sent_at", desc=True).range(offset, offset + limit - 1).execute()
    return response_data(result) or []


def list_recent_messages(limit: int = 50) -> list[dict[str, Any]]:
    result = table("messages").select("*").order("sent_at", desc=True).limit(limit).execute()
    return response_data(result) or []


def update_message_seen(message_id: str, seen_at: datetime | None = None) -> dict[str, Any] | None:
    result = (
        table("messages")
        .update({"seen_at": seen_at or _utc_now()})
        .eq("id", message_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def update_message_delivered(message_id: str, delivered_at: datetime | None = None) -> dict[str, Any] | None:
    result = (
        table("messages")
        .update({"delivered_at": delivered_at or _utc_now()})
        .eq("id", message_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)
