from datetime import datetime, timezone
from typing import Any

from db.client import table, response_data


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def insert_analytics_result(
    prospect_id: str,
    classification: str | None = None,
    interest_level: int | None = None,
    buying_intent: bool | None = None,
    key_objections: list[str] | tuple[str, ...] | None = None,
    pain_points: list[str] | tuple[str, ...] | None = None,
    validation_signal: str | None = None,
    raw_analysis: dict[str, Any] | None = None,
    analyzed_at: datetime | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "prospect_id": prospect_id,
        "classification": classification,
        "interest_level": interest_level,
        "buying_intent": buying_intent,
        "key_objections": list(key_objections or []),
        "pain_points": list(pain_points or []),
        "validation_signal": validation_signal,
        "raw_analysis": raw_analysis or {},
        "analyzed_at": analyzed_at or _utc_now(),
    }

    result = table("analytics_results").insert(payload).select("*").single().execute()
    return response_data(result)[0]


def upsert_latest_analytics_result(
    prospect_id: str,
    classification: str | None = None,
    interest_level: int | None = None,
    buying_intent: bool | None = None,
    key_objections: list[str] | tuple[str, ...] | None = None,
    pain_points: list[str] | tuple[str, ...] | None = None,
    validation_signal: str | None = None,
    raw_analysis: dict[str, Any] | None = None,
    analyzed_at: datetime | None = None,
) -> dict[str, Any]:
    return insert_analytics_result(
        prospect_id=prospect_id,
        classification=classification,
        interest_level=interest_level,
        buying_intent=buying_intent,
        key_objections=key_objections,
        pain_points=pain_points,
        validation_signal=validation_signal,
        raw_analysis=raw_analysis,
        analyzed_at=analyzed_at,
    )


def list_analytics_results(
    prospect_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    query = table("analytics_results").select("*")

    if prospect_id:
        query = query.eq("prospect_id", prospect_id)

    result = query.order("analyzed_at", desc=True).range(offset, offset + limit - 1).execute()
    return response_data(result) or []
