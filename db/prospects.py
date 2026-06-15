from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from db.client import table, response_data


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_tags(tags: list[str] | tuple[str, ...] | str | None) -> list[str] | None:
    if tags is None:
        return None
    if isinstance(tags, str):
        return [tag.strip() for tag in tags.split(",") if tag.strip()]
    return [str(tag) for tag in tags if str(tag).strip()]


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def upsert_prospect(
    username: str,
    display_name: str | None = None,
    instagram_user_id: str | None = None,
    status: str = "greeting_sent",
    tags: list[str] | tuple[str, ...] | str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "instagram_username": username,
        "display_name": display_name,
        "instagram_user_id": instagram_user_id,
        "status": status,
        "tags": _normalize_tags(tags) or [],
        "notes": notes,
    }

    result = table("prospects").upsert(payload, on_conflict="instagram_username").execute()
    return response_data(result)[0]


def get_prospect_by_username(username: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .select("*")
        .eq("instagram_username", username)
        .single()
        .execute()
    )
    return _row_or_none(result)


def get_prospect_by_id(prospect_id: str) -> dict[str, Any] | None:
    result = table("prospects").select("*").eq("id", prospect_id).single().execute()
    return _row_or_none(result)


def list_prospects(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    result = (
        table("prospects")
        .select("*")
        .order("last_message_at", desc=True, nullsfirst=True)
        .range(offset, offset + limit - 1)
        .execute()
    )
    return response_data(result) or []


def update_prospect_status(prospect_id: str, status: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"status": status})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def set_prospect_tags(prospect_id: str, tags: list[str] | tuple[str, ...] | str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"tags": _normalize_tags(tags) or []})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def update_prospect_notes(prospect_id: str, notes: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"notes": notes})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def mark_greeting_sent(prospect_id: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"greeting_sent_at": _utc_now(), "status": "greeting_sent"})
        .eq("id", prospect_id)
        .is_("template_sent_at", None)
        .execute()
    )
    rows = response_data(result) or []
    return rows[0] if rows else get_prospect_by_id(prospect_id)


def _increment_template_count(template_version_id: str | None, column: str) -> None:
    if not template_version_id:
        return

    version = _row_or_none(
        table("template_versions")
        .select(column)
        .eq("id", template_version_id)
        .single()
        .execute()
    )
    if not version:
        return

    current_count = int(version.get(column) or 0)
    table("template_versions").update({column: current_count + 1}).eq("id", template_version_id).execute()


def mark_template_sent(prospect_id: str, template_version_id: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update(
            {
                "template_sent_at": _utc_now(),
                "active_template_id": template_version_id,
                "status": "template_sent",
            }
        )
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    _increment_template_count(template_version_id, "total_sends")
    return _row_or_none(result)


def update_first_reply(prospect_id: str, first_reply_at: datetime | None = None) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .select("id", "active_template_id")
        .eq("id", prospect_id)
        .is_("first_reply_at", None)
        .execute()
    )
    if not response_data(result):
        return None

    now = first_reply_at or _utc_now()
    prospect = _row_or_none(result)
    updated = (
        table("prospects")
        .update(
            {
                "first_reply_at": now,
                "last_message_at": now,
                "status": "replied",
            }
        )
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    if prospect:
        _increment_template_count(str(prospect.get("active_template_id")), "total_replies")
    return _row_or_none(updated)


def update_last_activity(prospect_id: str, last_activity_at: datetime | None = None) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"last_message_at": last_activity_at or _utc_now()})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def set_ai_active(prospect_id: str, ai_active: bool = True) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"ai_active": ai_active})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def set_ai_reply_failed(prospect_id: str, failed: bool = True) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .update({"ai_reply_failed": failed, "ai_active": False})
        .eq("id", prospect_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)
