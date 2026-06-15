import asyncio
from typing import Any

from config import get_settings
from db import messages as db_messages
from db import prospects as db_prospects
from instagram.sender import send_instagram_message, set_typing_indicator
from utils.delay import calculate_typing_delay
from utils.logger import configure_logger


logger = configure_logger(__name__)


async def send_ai_reply(prospect_id: str, reply_text: str) -> dict[str, Any]:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise ValueError(f"Prospect not found: {prospect_id}")

    recipient_id = prospect.get("instagram_user_id")
    if not recipient_id:
        raise ValueError(f"Prospect is missing instagram_user_id: {prospect_id}")

    recipient = str(recipient_id)
    settings = get_settings()
    delay = calculate_typing_delay(
        reply_text,
        min_seconds=settings.typing_delay_min_seconds,
        max_seconds=settings.typing_delay_max_seconds,
    )

    set_typing_indicator(recipient, True)
    try:
        await asyncio.sleep(delay)
        await asyncio.to_thread(send_instagram_message, recipient, reply_text)
        message = db_messages.insert_message(
            prospect_id=prospect_id,
            direction="outgoing",
            body=reply_text,
        )
        db_prospects.set_ai_active(prospect_id, False)
        return message
    finally:
        try:
            await asyncio.to_thread(set_typing_indicator, recipient, False)
        except Exception:
            logger.exception("Failed to turn off Instagram typing indicator", extra={"prospect_id": prospect_id})
