import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeAlias, TypeVar


DEFAULT_BURST_WAIT_SECONDS = 4.0
DEFAULT_BURST_MAX_MESSAGES = 20

T = TypeVar("T")
BurstRawPart: TypeAlias = dict[str, Any]
Callback = Callable[..., Awaitable[None]]
_POSITIONAL_PARAMETER_KINDS = {
    inspect.Parameter.POSITIONAL_ONLY,
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
}


@dataclass(frozen=True)
class BurstFlushResult:
    prospect_id: str
    grouped_body: str
    raw_parts: list[BurstRawPart]


def _normalise_sent_at(sent_at: object | None) -> object | None:
    if sent_at is None:
        return None

    isoformat = getattr(sent_at, "isoformat", None)
    if callable(isoformat):
        try:
            return isoformat()
        except Exception:
            return sent_at

    return sent_at


def _build_raw_part(
    body: str,
    instagram_msg_id: str | None,
    sent_at: object | None,
) -> BurstRawPart:
    return {
        "id": str(instagram_msg_id) if instagram_msg_id is not None else None,
        "body": str(body),
        "sent_at": _normalise_sent_at(sent_at),
    }


def _configured_value(name: str, default: T) -> T:
    try:
        from config import get_settings

        return getattr(get_settings(), name)
    except Exception:
        return default


def _callback_accepts_flush_result(callback: Callback) -> bool:
    try:
        signature = inspect.signature(callback)
    except (TypeError, ValueError):
        return False

    positional_parameters = [
        parameter
        for parameter in signature.parameters.values()
        if parameter.kind in _POSITIONAL_PARAMETER_KINDS
        and parameter.default is inspect.Parameter.empty
    ]
    if not positional_parameters:
        return False

    first_parameter = positional_parameters[0]
    annotation = first_parameter.annotation
    annotation_name = (
        annotation.split(".")[-1]
        if isinstance(annotation, str)
        else getattr(annotation, "__name__", str(annotation))
    )
    return annotation_name == "BurstFlushResult" or len(positional_parameters) == 1


class BurstMessageHandler:
    def __init__(
        self,
        wait_seconds: float | None = None,
        max_messages: int | None = None,
        process_callback: Callback | None = None,
        flush_callback: Callback | None = None,
    ) -> None:
        if process_callback is None and flush_callback is None:
            raise ValueError("process_callback is required")
        if process_callback is not None and flush_callback is not None:
            raise ValueError("provide only one callback")

        self.wait_seconds = _configured_value(
            "burst_wait_seconds",
            DEFAULT_BURST_WAIT_SECONDS,
        )
        self.max_messages = _configured_value(
            "burst_max_messages",
            DEFAULT_BURST_MAX_MESSAGES,
        )
        self.process_callback = process_callback or flush_callback
        self._callback_accepts_flush_result = _callback_accepts_flush_result(
            self.process_callback,
        )
        self._buffers: dict[str, list[BurstRawPart]] = {}
        self._timers: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

        if self.wait_seconds <= 0:
            raise ValueError("wait_seconds must be greater than 0")
        if self.max_messages <= 0:
            raise ValueError("max_messages must be greater than 0")

    async def add_message(
        self,
        prospect_id: str,
        body: str,
        instagram_msg_id: str | None = None,
        sent_at: object | None = None,
    ) -> None:
        async with self._lock:
            buffer = self._buffers.setdefault(prospect_id, [])
            buffer.append(_build_raw_part(body, instagram_msg_id, sent_at))
            self._cancel_timer(prospect_id)

            if len(buffer) >= self.max_messages:
                result = self._pop_buffer(prospect_id)
            else:
                self._timers[prospect_id] = asyncio.create_task(
                    self._timer_flush(prospect_id),
                )
                return

        await self._flush_result(result)

    async def add(
        self,
        prospect_id: str,
        text: str,
        instagram_msg_id: str | None = None,
        sent_at: object | None = None,
    ) -> None:
        await self.add_message(prospect_id, text, instagram_msg_id, sent_at)

    async def flush(self, prospect_id: str) -> None:
        async with self._lock:
            if prospect_id not in self._buffers:
                return

            self._cancel_timer(prospect_id)
            result = self._pop_buffer(prospect_id)

        await self._flush_result(result)

    async def flush_all(self) -> None:
        async with self._lock:
            results = [
                self._pop_buffer(prospect_id)
                for prospect_id in list(self._buffers)
            ]
            for timer in list(self._timers.values()):
                timer.cancel()
            self._timers.clear()

        for result in results:
            await self._flush_result(result)

    def _cancel_timer(self, prospect_id: str) -> None:
        timer = self._timers.pop(prospect_id, None)
        if timer and not timer.done():
            timer.cancel()

    def _pop_buffer(self, prospect_id: str) -> BurstFlushResult:
        raw_parts = self._buffers.pop(prospect_id, [])
        return BurstFlushResult(
            prospect_id=prospect_id,
            grouped_body="\n\n".join(str(part.get("body") or "") for part in raw_parts),
            raw_parts=list(raw_parts),
        )

    async def _timer_flush(self, prospect_id: str) -> None:
        await asyncio.sleep(self.wait_seconds)

        async with self._lock:
            if self._timers.get(prospect_id) is not asyncio.current_task():
                return

            self._timers.pop(prospect_id, None)
            if prospect_id not in self._buffers:
                return

            result = self._pop_buffer(prospect_id)

        await self._flush_result(result)

    async def _flush_result(self, result: BurstFlushResult) -> None:
        if not result.raw_parts:
            return

        try:
            if self._callback_accepts_flush_result:
                await self.process_callback(result)
            else:
                await self.process_callback(
                    result.prospect_id,
                    result.grouped_body,
                    result.raw_parts,
                )
        except Exception:
            logger = None
            try:
                from utils.logger import configure_logger

                logger = configure_logger(__name__)
            except Exception:
                logger = None

            if logger:
                logger.exception(
                    "Burst flush callback failed",
                    extra={"prospect_id": result.prospect_id},
                )


async def process_prospect_reply(
    prospect_id: str,
    grouped_body: str,
    raw_parts: list[str | BurstRawPart],
) -> None:
    from ai.pipeline import process_prospect_reply as pipeline_process_prospect_reply

    result = pipeline_process_prospect_reply(prospect_id, grouped_body, raw_parts)
    if inspect.isawaitable(result):
        await result


BURST_HANDLER = BurstMessageHandler(process_callback=process_prospect_reply)
