import random
import re


_WORD_PATTERN = re.compile(r"\b[\w']+\b")


def calculate_typing_delay(
    reply_text: str,
    min_seconds: float = 3.0,
    max_seconds: float = 30.0,
    jitter_range: tuple[float, float] = (-1.0, 1.0),
) -> float:
    words = len(_WORD_PATTERN.findall(reply_text or ""))
    reading_delay = random.uniform(2.0, 5.0)
    jitter = random.uniform(jitter_range[0], jitter_range[1])
    delay = (words * 0.3) + reading_delay + jitter
    lower = min(min_seconds, max_seconds)
    upper = max(min_seconds, max_seconds)
    return round(max(lower, min(upper, delay)), 2)
