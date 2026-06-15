from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def datetime_from_ms(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    if value is None:
        return None

    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None

        try:
            parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        except ValueError:
            pass
        else:
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)

    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return None

    if numeric_value > 10_000_000_000:
        numeric_value /= 1000

    try:
        return datetime.fromtimestamp(numeric_value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
