from __future__ import annotations

from typing import Any

from utils.meta import datetime_from_ms


def format_conversation(messages: list[dict[str, Any]]) -> str:
    lines: list[str] = []

    for message in sorted(messages, key=_sort_key):
        direction = str(message.get("direction") or "").lower()
        if direction == "incoming":
            label = "[PROSPECT]"
        elif direction == "outgoing":
            label = "[YOU]"
        else:
            label = "[UNKNOWN]"

        body = str(message.get("body") or "").strip()
        if body:
            lines.append(f"{label}: {body}")

    return "\n".join(lines).strip()


def _sort_key(message: dict[str, Any]) -> tuple[int, Any]:
    parsed = datetime_from_ms(message.get("sent_at"))
    if parsed is not None:
        return 0, parsed

    return 1, str(message.get("sent_at") or "")
