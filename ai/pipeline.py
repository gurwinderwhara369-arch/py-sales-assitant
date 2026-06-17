from collections.abc import Mapping
from datetime import datetime, timezone
import asyncio
from typing import Any, TypeAlias

from ai.chat_engine import generate_reply
from ai.context_builder import build_full_context
from ai.response_sender import send_ai_reply
from db import messages as db_messages
from db import prospects as db_prospects
from utils.logger import configure_logger


logger = configure_logger(__name__)
BurstRawPart: TypeAlias = dict[str, Any]


def _normalise_raw_parts(raw_parts: list[str | BurstRawPart]) -> list[BurstRawPart]:
    parts: list[BurstRawPart] = []
    for part in raw_parts:
        if isinstance(part, Mapping):
            part_id = part.get("id")
            parts.append(
                {
                    "id": str(part_id) if part_id not in (None, "") else None,
                    "body": str(part.get("body") or ""),
                    "sent_at": part.get("sent_at"),
                },
            )
        else:
            parts.append({"id": None, "body": str(part), "sent_at": None})

    return [part for part in parts if part.get("body") or part.get("id")]


async def process_prospect_reply(
    prospect_id: str,
    grouped_body: str,
    raw_parts: list[str | BurstRawPart],
) -> None:
    try:
        db_prospects.set_ai_active(prospect_id, True)
        prospect = db_prospects.get_prospect_by_id(prospect_id)
        if not prospect:
            raise ValueError(f"Prospect not found: {prospect_id}")

        messages = list(reversed(db_messages.list_messages_for_prospect(prospect_id, limit=50)))
        if grouped_body:
            raw_parts = _normalise_raw_parts(raw_parts)
            raw_part_ids = {str(part["id"]) for part in raw_parts if part.get("id")}
            if raw_part_ids:
                messages = [
                    message
                    for message in messages
                    if not (
                        message.get("direction") == "incoming"
                        and str(message.get("instagram_msg_id") or "") in raw_part_ids
                    )
                ]
            else:
                raw_part_bodies = {part["body"] for part in raw_parts if part.get("body")}
                messages = [
                    message
                    for message in messages
                    if not (
                        message.get("direction") == "incoming"
                        and str(message.get("body") or "") in raw_part_bodies
                    )
                ]
            messages.append(
                {
                    "direction": "incoming",
                    "body": grouped_body,
                    "sent_at": datetime.now(timezone.utc),
                    "is_burst_group": True,
                    "raw_burst_parts": raw_parts,
                },
            )
        context = build_full_context(messages)
        reply_text = await asyncio.to_thread(generate_reply, context.full_context)
        if not reply_text:
            raise RuntimeError("AI returned an empty reply")

        await send_ai_reply(prospect_id, reply_text)
    except Exception:
        logger.exception("AI prospect reply pipeline failed", extra={"prospect_id": prospect_id})
        db_prospects.set_ai_reply_failed(prospect_id, True)
        raise
    finally:
        db_prospects.set_ai_active(prospect_id, False)
