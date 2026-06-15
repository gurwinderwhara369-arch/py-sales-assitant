import ipaddress
import os
import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests

from config import get_settings
from utils.logger import configure_logger


logger = configure_logger(__name__)
DEFAULT_ENDPOINT_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GOOGLE_API_HOST_SUFFIX = ".googleapis.com"
DEBUG_LOCAL_ENDPOINT_HOSTS = {"localhost", "127.0.0.1"}


def _is_private_or_internal_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False

    return any(
        (
            ip.is_private,
            ip.is_loopback,
            ip.is_link_local,
            ip.is_reserved,
            ip.is_multicast,
            ip.is_unspecified,
        )
    )


def _is_internal_hostname(host: str) -> bool:
    normalized = host.rstrip(".").lower()
    internal_suffixes = (".local", ".internal", ".svc", ".svc.cluster.local")
    return (
        normalized in {"localhost", "metadata", "metadata.google.internal"}
        or normalized.endswith(internal_suffixes)
    )


def _validate_google_ai_endpoint(endpoint: str, debug: bool) -> str:
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("GOOGLE_AI_ENDPOINT must be an HTTPS URL with a valid host")

    host = parsed.hostname.lower().rstrip(".")
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if "key" in query_params:
        raise ValueError("GOOGLE_API_KEY must be sent with the X-Goog-API-Key header")

    is_google_host = host == "googleapis.com" or host.endswith(GOOGLE_API_HOST_SUFFIX)
    is_debug_local_host = debug and host in DEBUG_LOCAL_ENDPOINT_HOSTS

    if is_google_host or is_debug_local_host:
        return endpoint

    if _is_private_or_internal_ip(host) or _is_internal_hostname(host):
        raise ValueError("GOOGLE_AI_ENDPOINT host is not allowed")

    raise ValueError("GOOGLE_AI_ENDPOINT host is not allowed")


def _clean_reply_text(text: str | None) -> str:
    cleaned = (text or "").strip()
    cleaned = re.sub(
        r"^\s*(?:\[YOU\]|YOU|Assistant|AI)\s*:\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip()


def _endpoint_url(model: str) -> str:
    settings = get_settings()
    endpoint = os.getenv("GOOGLE_AI_ENDPOINT") or DEFAULT_ENDPOINT_TEMPLATE.format(model=model)
    if "{model}" in endpoint:
        endpoint = endpoint.format(model=model)
    return _validate_google_ai_endpoint(endpoint, settings.debug)


def _request_payload(context_text: str) -> dict[str, Any]:
    settings = get_settings()
    return {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": context_text}],
            }
        ],
        "generationConfig": {
            "maxOutputTokens": settings.ai.max_output_tokens,
            "temperature": settings.ai.temperature,
        },
    }


def _extract_reply_text(response_data: dict[str, Any]) -> str:
    candidates = response_data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Google AI response did not include candidates")

    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    texts = [str(part["text"]) for part in parts if isinstance(part, dict) and part.get("text")]

    if not texts:
        raise RuntimeError("Google AI response did not include text")

    return "\n".join(texts)


def generate_reply(context_text: str) -> str:
    settings = get_settings()
    response = requests.post(
        _endpoint_url(settings.ai.model),
        headers={"X-Goog-API-Key": settings.ai.google_api_key},
        json=_request_payload(context_text),
        timeout=30,
    )

    try:
        response.raise_for_status()
    except requests.RequestException:
        logger.exception(
            "Google AI generateContent request failed",
            extra={
                "status_code": response.status_code,
                "response_body": response.text[:1000],
            },
        )
        raise

    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("Google AI response was not valid JSON") from exc

    return _clean_reply_text(_extract_reply_text(data))
