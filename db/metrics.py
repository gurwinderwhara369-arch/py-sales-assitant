from datetime import datetime, timezone
from typing import Any

from db.client import table, response_data


ENGAGED_STATUSES = ("engaged", "interested", "hot_lead", "converted")
INTERESTED_STATUSES = ("interested", "hot_lead", "converted")
VALIDATION_SIGNALS = ("positive", "neutral", "negative")
TRUE_VALUES = {"1", "true", "yes", "y", "on"}


def _rate(numerator: int, denominator: int) -> float:
    return round((numerator / denominator) * 100, 2) if denominator else 0.0


def _to_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in TRUE_VALUES
    return bool(value)


def calculate_dashboard_metrics() -> dict[str, Any]:
    prospects = table("prospects").select("status", "ai_active").execute()
    prospect_rows = response_data(prospects) or []

    template_versions = (
        table("template_versions")
        .select("total_sends", "total_seen", "total_replies")
        .execute()
    )
    template_version_rows = response_data(template_versions) or []

    analytics = table("analytics_results").select("validation_signal").execute()
    analytics_rows = response_data(analytics) or []

    total_sends = sum(int(row.get("total_sends") or 0) for row in template_version_rows)
    total_seen = sum(int(row.get("total_seen") or 0) for row in template_version_rows)
    total_replies = sum(int(row.get("total_replies") or 0) for row in template_version_rows)
    total_engaged = sum(
        1
        for prospect in prospect_rows
        if (
            prospect.get("status") in ENGAGED_STATUSES
            or _to_bool(prospect.get("ai_active"))
        )
    )
    total_interested = sum(
        1 for prospect in prospect_rows if prospect.get("status") in INTERESTED_STATUSES
    )
    total_converted = sum(
        1 for prospect in prospect_rows if prospect.get("status") == "converted"
    )

    signal_counts = {signal: 0 for signal in VALIDATION_SIGNALS}
    for row in analytics_rows:
        signal = row.get("validation_signal")
        if signal in signal_counts:
            signal_counts[signal] += 1

    return {
        "total_sends": total_sends,
        "total_seen": total_seen,
        "total_replies": total_replies,
        "total_engaged": total_engaged,
        "total_interested": total_interested,
        "total_converted": total_converted,
        "reply_rate": _rate(total_replies, total_sends),
        "conversion_rate": _rate(total_converted, total_replies),
        "market_demand_signal": _market_demand_signal(signal_counts),
        "validation_signal_counts": signal_counts,
    }


def upsert_dashboard_metrics(metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    metrics = metrics or calculate_dashboard_metrics()
    now = _utc_now()

    latest_result = (
        table("dashboard_metrics")
        .select("id")
        .order("last_updated_at", desc=True)
        .limit(1)
        .execute()
    )
    latest_row = (response_data(latest_result) or [None])[0]

    payload = {
        "total_sends": metrics.get("total_sends", 0),
        "total_seen": metrics.get("total_seen", 0),
        "total_replies": metrics.get("total_replies", 0),
        "total_engaged": metrics.get("total_engaged", 0),
        "total_interested": metrics.get("total_interested", 0),
        "total_converted": metrics.get("total_converted", 0),
        "reply_rate": metrics.get("reply_rate", 0.0),
        "conversion_rate": metrics.get("conversion_rate", 0.0),
        "market_demand_signal": metrics.get("market_demand_signal"),
        "last_updated_at": now,
    }

    if latest_row:
        result = (
            table("dashboard_metrics")
            .update(payload)
            .eq("id", latest_row["id"])
            .select("*")
            .single()
            .execute()
        )
        updated = response_data(result) or []
        if updated:
            return updated[0]

    result = (
        table("dashboard_metrics")
        .insert(payload)
        .select("*")
        .single()
        .execute()
    )
    return response_data(result)[0]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _market_demand_signal(signal_counts: dict[str, int]) -> str:
    total = sum(signal_counts.values())
    if total == 0:
        return "unknown"

    if signal_counts["positive"] >= signal_counts["neutral"] and signal_counts["positive"] >= signal_counts["negative"]:
        return "positive"
    if signal_counts["negative"] > signal_counts["positive"] and signal_counts["negative"] >= signal_counts["neutral"]:
        return "negative"
    return "neutral"
