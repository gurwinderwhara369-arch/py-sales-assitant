import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

import config
from burst.handler import BURST_HANDLER
from db import messages as db_messages
from db import prospects as db_prospects
from db.client import response_data, table
from instagram import status_handler as instagram_status_handler
from utils.auto_reply_detector import detect_auto_reply
from utils.logger import configure_logger
from utils.meta import datetime_from_ms


logger = configure_logger(__name__)
router = APIRouter()


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def _extract_messaging_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        events.extend(entry.get("messaging") or [])
    return events


def _verify_meta_signature(raw_body: bytes, signature: str | None) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False

    expected = "sha256=" + hmac.new(
        config.get_settings().instagram.app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def _get_prospect_by_username(username: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .select("*")
        .eq("instagram_username", username)
        .limit(1)
        .execute()
    )
    rows = response_data(result) or []
    return rows[0] if rows else None


def _get_prospect_by_instagram_id(instagram_user_id: str) -> dict[str, Any] | None:
    result = (
        table("prospects")
        .select("*")
        .eq("instagram_user_id", instagram_user_id)
        .limit(1)
        .execute()
    )
    rows = response_data(result) or []
    return rows[0] if rows else None


def _update_prospect_identity(
    prospect: dict[str, Any],
    username: str,
    instagram_user_id: str,
    display_name: str | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if prospect.get("instagram_user_id") != instagram_user_id:
        payload["instagram_user_id"] = instagram_user_id
    if prospect.get("instagram_username") != username:
        payload["instagram_username"] = username
    if display_name and prospect.get("display_name") != display_name:
        payload["display_name"] = display_name

    if not payload:
        return prospect

    result = (
        table("prospects")
        .update(payload)
        .eq("id", prospect["id"])
        .select("*")
        .execute()
    )
    return _row_or_none(result) or {**prospect, **payload}


def _get_or_upsert_prospect(sender: dict[str, Any]) -> dict[str, Any]:
    instagram_user_id = sender.get("id")
    if instagram_user_id is None:
        logger.warning("Instagram messaging event is missing sender.id")
        raise ValueError("Instagram messaging event is missing sender.id")

    instagram_user_id = str(instagram_user_id)
    username = str(sender.get("username") or instagram_user_id)
    display_name = sender.get("username")

    existing = _get_prospect_by_username(username)
    if existing:
        return _update_prospect_identity(existing, username, instagram_user_id, display_name)

    existing_by_id = _get_prospect_by_instagram_id(instagram_user_id)
    if existing_by_id:
        return _update_prospect_identity(
            existing_by_id,
            username,
            instagram_user_id,
            display_name,
        )

    return db_prospects.upsert_prospect(
        username=username,
        display_name=display_name,
        instagram_user_id=instagram_user_id,
    )


def _update_first_reply_if_null(prospect_id: str, timestamp_dt: datetime | None) -> None:
    result = (
        table("prospects")
        .select("id")
        .eq("id", prospect_id)
        .is_("first_reply_at", None)
        .execute()
    )
    if response_data(result):
        db_prospects.update_first_reply(prospect_id, timestamp_dt)


def _get_message_by_instagram_id(
    prospect_id: str,
    instagram_msg_id: str | None,
) -> dict[str, Any] | None:
    if not instagram_msg_id:
        return None

    result = (
        table("messages")
        .select("id")
        .eq("prospect_id", prospect_id)
        .eq("direction", "incoming")
        .eq("instagram_msg_id", str(instagram_msg_id))
        .limit(1)
        .execute()
    )
    return _row_or_none(result)


async def _handle_message_event(event: dict[str, Any]) -> None:
    message_payload = event.get("message") or {}
    text = message_payload.get("text")
    if text is None:
        return

    sender = event.get("sender") or {}
    sender_id = sender.get("id")
    if sender_id is None:
        logger.warning("Instagram message event is missing sender.id")
        return

    prospect = _get_or_upsert_prospect(sender)
    prospect_id = str(prospect["id"])
    sender_username = sender.get("username")
    mid = message_payload.get("mid")
    body = str(text)
    timestamp_dt = datetime_from_ms(event.get("timestamp"))

    logger.info(
        "Received Instagram message",
        extra={
            "prospect_id": prospect_id,
            "instagram_user_id": str(sender_id),
            "instagram_username": sender_username,
            "instagram_msg_id": mid,
        },
    )

    existing_message = _get_message_by_instagram_id(prospect_id, mid)
    if existing_message:
        logger.info(
            "Skipping duplicate Instagram message event",
            extra={"prospect_id": prospect_id, "instagram_msg_id": mid},
        )
        return

    db_messages.insert_message(
        prospect_id=prospect_id,
        direction="incoming",
        body=body,
        instagram_msg_id=mid,
        sent_at=timestamp_dt,
    )

    template_sent_at = prospect.get("template_sent_at")
    db_prospects.update_last_activity(prospect_id, timestamp_dt)
    _update_first_reply_if_null(prospect_id, timestamp_dt)

    if not template_sent_at:
        logger.info(
            "Skipping AI for Instagram reply without template_sent_at",
            extra={"prospect_id": prospect_id},
        )
        return

    if detect_auto_reply(body):
        db_prospects.update_prospect_status(prospect_id, "auto_reply")
        logger.info("Detected Instagram auto-reply", extra={"prospect_id": prospect_id})
        return

    await BURST_HANDLER.add_message(
        prospect_id,
        body,
        instagram_msg_id=mid,
        sent_at=timestamp_dt,
    )


def _handle_status_event(event: dict[str, Any]) -> None:
    if "read" not in event and "delivery" not in event:
        return

    stats = instagram_status_handler.handle_instagram_status_events([event])
    logger.info("Handled Instagram status events", extra=stats)


@router.get("/instagram/webhook")
async def instagram_webhook_verify(request: Request) -> str:
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")

    if mode != "subscribe":
        raise HTTPException(status_code=403, detail="Invalid webhook mode")

    if token != config.get_settings().instagram.verify_token:
        raise HTTPException(status_code=403, detail="Invalid verification token")

    if challenge is None:
        raise HTTPException(status_code=400, detail="Missing webhook challenge")

    return PlainTextResponse(content=challenge)


@router.post("/instagram/webhook")
async def instagram_webhook_events(request: Request) -> dict[str, bool]:
    raw_body = await request.body()
    if not _verify_meta_signature(raw_body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    if not raw_body:
        raise HTTPException(status_code=400, detail="Empty request body")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    for event in _extract_messaging_events(payload):
        try:
            if "read" in event or "delivery" in event:
                _handle_status_event(event)
                continue

            if "message" in event:
                await _handle_message_event(event)
        except ValueError:
            logger.exception("Failed to process Instagram messaging event", extra={"event": event})
        except Exception:
            logger.exception("Unexpected error processing Instagram messaging event", extra={"event": event})

    return {"ok": True}
