import time
from typing import Any

import requests

from config import get_settings
from utils.logger import configure_logger


logger = configure_logger(__name__)
GRAPH_API_MESSAGES_URL = "https://graph.facebook.com/v20.0/me/messages"
MESSAGING_TYPE_RESPONSE = "RESPONSE"


def _should_retry(status_code: int) -> bool:
    return status_code in (429, 500, 502, 503, 504)


def _post(payload: dict[str, Any]) -> dict[str, Any]:
    max_attempts = 3
    base_delay = 1.0

    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.post(
                GRAPH_API_MESSAGES_URL,
                headers={
                    "Authorization": f"Bearer {get_settings().instagram.page_access_token}",
                },
                json=payload,
                timeout=10,
            )

            if response.status_code == 200:
                return response.json()

            if not _should_retry(response.status_code) or attempt == max_attempts:
                logger.exception(
                    "Instagram Graph API request failed",
                    extra={"payload": payload, "status_code": response.status_code},
                )
                response.raise_for_status()

        except requests.RequestException:
            if attempt == max_attempts:
                logger.exception("Instagram Graph API request failed after retries", extra={"payload": payload})
                raise

        delay = base_delay * (2 ** (attempt - 1))
        logger.warning(
            "Instagram Graph API attempt %d/%d failed, retrying in %.1fs",
            attempt,
            max_attempts,
            delay,
        )
        time.sleep(delay)

    raise RuntimeError("Instagram Graph API request exhausted retries")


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
