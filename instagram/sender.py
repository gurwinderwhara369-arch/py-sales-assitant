from typing import Any

import requests

from config import get_settings
from utils.logger import configure_logger


logger = configure_logger(__name__)
GRAPH_API_MESSAGES_URL = "https://graph.facebook.com/v20.0/me/messages"
MESSAGING_TYPE_RESPONSE = "RESPONSE"


def _post(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        response = requests.post(
            GRAPH_API_MESSAGES_URL,
            headers={
                "Authorization": f"Bearer {get_settings().instagram.page_access_token}",
            },
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
    except requests.RequestException:
        logger.exception("Instagram Graph API request failed", extra={"payload": payload})
        raise

    return response.json()


def send_instagram_message(recipient_id: str, text: str) -> dict[str, Any]:
    return _post(
        {
            "recipient": {"id": recipient_id},
            "messaging_type": MESSAGING_TYPE_RESPONSE,
            "message": {"text": text},
        }
    )


def set_typing_indicator(recipient_id: str, mark_on: bool) -> dict[str, Any]:
    return _post(
        {
            "recipient": {"id": recipient_id},
            "sender_action": "typing_on" if mark_on else "typing_off",
        }
    )
