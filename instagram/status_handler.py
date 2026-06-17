import logging
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from utils.meta import datetime_from_ms

import db.client
import db.prospects as db_prospects


logger = logging.getLogger(__name__)
_READ_WATERMARKS: set[tuple[str, str]] = set()


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = getattr(result, "data", None)
    return data[0] if data else None



def _get_prospect_by_instagram_id(prospect_instagram_id: str) -> dict[str, Any] | None:
    result = (
        db.client.table("prospects")
        .select("id", "active_template_id")
        .eq("instagram_user_id", prospect_instagram_id)
        .limit(1)
        .execute()
    )
    return _row_or_none(result)


def _get_prospect(prospect_id: str) -> dict[str, Any] | None:
    return db_prospects.get_prospect_by_id(prospect_id)


def _select_unmarked_messages(
    prospect_id: str,
    status_column: str,
    watermark: datetime,
) -> list[dict[str, Any]]:
    result = (
        db.client.table("messages")
        .select("id")
        .eq("prospect_id", prospect_id)
        .eq("direction", "outgoing")
        .lte("sent_at", watermark.isoformat())
        .is_(status_column, None)
        .execute()
    )
    return list(getattr(result, "data", None) or [])


def _update_message_status(message_id: str, status_column: str, timestamp: datetime) -> int:
    result = (
        db.client.table("messages")
        .update({status_column: timestamp})
        .eq("id", message_id)
        .select("id")
        .execute()
    )
    return len(getattr(result, "data", None) or [])


def _mark_messages_status(
    prospect_id: str,
    status_column: str,
    watermark: datetime,
) -> int:
    updated = 0
    for row in _select_unmarked_messages(prospect_id, status_column, watermark):
        updated += _update_message_status(str(row["id"]), status_column, watermark)

    if updated:
        logger.info(
            "Marked %s outgoing Instagram message(s) as %s",
            updated,
            status_column,
        )

    return updated


def _increment_template_seen(prospect: Mapping[str, Any]) -> int:
    template_version_id = prospect.get("active_template_id")
    if not template_version_id:
        logger.debug(
            "Cannot increment template seen count; prospect %s has no active_template_id",
            prospect.get("id"),
        )
        return 0

    version = _row_or_none(
        db.client.table("template_versions")
        .select("total_seen")
        .eq("id", str(template_version_id))
        .single()
        .execute()
    )
    if not version:
        logger.warning(
            "Cannot increment template seen count; template version %s was not found",
            template_version_id,
        )
        return 0

    current_total_seen = int(version.get("total_seen") or 0)
    result = (
        db.client.table("template_versions")
        .update({"total_seen": current_total_seen + 1})
        .eq("id", str(template_version_id))
        .select("id")
        .execute()
    )
    if not getattr(result, "data", None):
        logger.warning(
            "Failed to increment template seen count for template version %s",
            template_version_id,
        )
        return 0

    return 1


def handle_read_receipt(prospect_instagram_id: str, watermark_ts: Any) -> int:
    seen_at = datetime_from_ms(watermark_ts)
    if not seen_at:
        logger.warning("Ignoring Instagram read receipt without watermark")
        return 0

    prospect_row = _get_prospect_by_instagram_id(prospect_instagram_id)
    if not prospect_row:
        logger.warning("Ignoring Instagram read receipt; no prospect found for %s", prospect_instagram_id)
        return 0

    prospect = _get_prospect(str(prospect_row["id"]))
    if not prospect:
        logger.warning(
            "Ignoring Instagram read receipt; prospect %s was not found",
            prospect_row["id"],
        )
        return 0

    updated = _mark_messages_status(str(prospect_row["id"]), "seen_at", seen_at)
    if not updated:
        return 0

    watermark_key = (prospect_instagram_id, seen_at.isoformat())
    if watermark_key in _READ_WATERMARKS:
        return updated

    _READ_WATERMARKS.add(watermark_key)
    _increment_template_seen(prospect)
    return updated


def handle_delivery_status(prospect_instagram_id: str, watermark_ts: Any) -> int:
    delivered_at = datetime_from_ms(watermark_ts)
    if not delivered_at:
        logger.warning("Ignoring Instagram delivery status without watermark")
        return 0

    prospect_row = _get_prospect_by_instagram_id(prospect_instagram_id)
    if not prospect_row:
        logger.warning("Ignoring Instagram delivery status; no prospect found for %s", prospect_instagram_id)
        return 0

    if not _get_prospect(str(prospect_row["id"])):
        logger.warning(
            "Ignoring Instagram delivery status; prospect %s was not found",
            prospect_row["id"],
        )
        return 0

    return _mark_messages_status(str(prospect_row["id"]), "delivered_at", delivered_at)


def _status_recipient_id(event: Mapping[str, Any]) -> str | None:
    recipient_id = (event.get("recipient") or {}).get("id")
    if not recipient_id:
        logger.warning("Ignoring Instagram status event without recipient.id")
        return None
    return str(recipient_id)


def _status_sender_id(event: Mapping[str, Any]) -> str | None:
    sender_id = (event.get("sender") or {}).get("id")
    if not sender_id:
        logger.warning("Ignoring Instagram status event without sender.id")
        return None
    return str(sender_id)


def handle_instagram_status_events(events: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    stats = {"delivered": 0, "seen": 0}

    for event in events:
        prospect_instagram_id = _status_sender_id(event)
        if not prospect_instagram_id or not _status_recipient_id(event):
            continue

        if "read" in event:
            payload = event.get("read") or {}
            stats["seen"] += handle_read_receipt(prospect_instagram_id, payload.get("watermark"))
        elif "delivery" in event:
            payload = event.get("delivery") or {}
            stats["delivered"] += handle_delivery_status(
                prospect_instagram_id,
                payload.get("watermark") or event.get("timestamp"),
            )

    return stats
