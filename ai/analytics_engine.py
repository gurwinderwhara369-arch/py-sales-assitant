import json
import re
from datetime import datetime, timezone
from typing import Any

from ai.chat_engine import generate_reply
from db import analytics as db_analytics
from db import messages as db_messages
from db import metrics as db_metrics
from db import prospects as db_prospects
from db.client import response_data, table
from utils.conversation import format_conversation
from utils.logger import configure_logger


logger = configure_logger(__name__)

TRUE_VALUES = {"1", "true", "yes", "y", "on"}
VALIDATION_SIGNALS = {"positive", "neutral", "negative"}
PRD_STATUSES = (
    "ignored",
    "seen_only",
    "replied",
    "engaged",
    "interested",
    "hot_lead",
    "converted",
    "not_interested",
    "auto_reply",
)
CLASSIFICATION_TO_STATUS = {status: status for status in PRD_STATUSES}
DEFAULT_CLASSIFICATION = "seen_only"

ANALYTICS_PROMPT = """Analyze the Instagram DM conversation and return only strict JSON with this shape:
{
  "prospect_username": "string",
  "classification": "ignored|seen_only|replied|engaged|interested|hot_lead|converted|not_interested|auto_reply",
  "interest_level": 1,
  "buying_intent": true,
  "key_objections": [],
  "pain_points": [],
  "validation_signal": "positive|neutral|negative",
  "summary": "2-3 sentence summary of the conversation outcome",
  "recommended_next_action": "..."
}
Use the latest conversation state, be conservative, and do not invent facts. Classify as ignored when there is no meaningful response, seen_only when the prospect only saw or received the outreach, replied when they responded without clear engagement, engaged when there is two-way conversation, interested when they ask for details or show buying intent, hot_lead when intent is strong and timely, converted when they booked, purchased, or otherwise completed the offer, not_interested when they explicitly reject the offer, and auto_reply when the response is automated or out-of-office.
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def _create_analytics_job() -> dict[str, Any]:
    result = (
        table("analytics_jobs")
        .insert(
            {
                "status": "running",
                "started_at": _utc_now(),
                "prospects_processed": 0,
            }
        )
        .select("*")
        .single()
        .execute()
    )
    return response_data(result)[0]


def _get_analytics_job(job_id: str) -> dict[str, Any] | None:
    result = table("analytics_jobs").select("*").eq("id", job_id).single().execute()
    return _row_or_none(result)


def _update_analytics_job(
    job_id: str,
    status: str | None = None,
    error_msg: str | None = None,
    prospects_processed: int | None = None,
) -> dict[str, Any] | None:
    payload: dict[str, Any] = {}
    if status is not None:
        payload["status"] = status
    if error_msg is not None:
        payload["error_msg"] = error_msg
    if prospects_processed is not None:
        payload["prospects_processed"] = prospects_processed
    if status == "complete":
        payload["completed_at"] = _utc_now()
    if status == "error":
        payload["completed_at"] = _utc_now()

    result = table("analytics_jobs").update(payload).eq("id", job_id).select("*").single().execute()
    return _row_or_none(result)


def _list_prospects(batch_size: int, offset: int) -> list[dict[str, Any]]:
    result = (
        table("prospects")
        .select("*")
        .order("last_message_at", desc=True, nullsfirst=True)
        .range(offset, offset + batch_size - 1)
        .execute()
    )
    return response_data(result) or []


def _conversation_text(prospect: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    sections = [
        f"Prospect ID: {prospect.get('id')}",
        f"Username: {prospect.get('instagram_username') or prospect.get('instagram_user_id')}",
        f"Current status: {prospect.get('status')}",
    ]
    conversation = format_conversation(messages)
    if conversation:
        sections.append(f"Conversation:\n{conversation}")
    return "\n\n".join(sections).strip()

def _to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in TRUE_VALUES
    return bool(value)


def _to_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise ValueError("Analytics response did not include a JSON object")

    parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Analytics response JSON was not an object")
    return parsed


def _parse_analysis(reply_text: str, prospect: dict[str, Any] | None = None) -> dict[str, Any]:
    data = _extract_json_object(reply_text)
    prospect = prospect or {}
    classification = str(data.get("classification") or DEFAULT_CLASSIFICATION).strip().lower()
    if classification not in CLASSIFICATION_TO_STATUS:
        classification = DEFAULT_CLASSIFICATION

    interest_level = max(1, min(5, _to_int(data.get("interest_level"), 1)))
    buying_intent = _to_bool(data.get("buying_intent"))
    validation_signal = str(data.get("validation_signal") or "neutral").strip().lower()
    if validation_signal not in VALIDATION_SIGNALS:
        validation_signal = "neutral"

    key_objections = data.get("key_objections") or []
    pain_points = data.get("pain_points") or []
    if not isinstance(key_objections, list):
        key_objections = [str(key_objections)] if key_objections else []
    if not isinstance(pain_points, list):
        pain_points = [str(pain_points)] if pain_points else []

    prospect_username = str(
        data.get("prospect_username")
        or prospect.get("instagram_username")
        or prospect.get("instagram_user_id")
        or ""
    )
    summary = str(data.get("summary") or "").strip()

    return {
        "prospect_username": prospect_username,
        "classification": classification,
        "interest_level": interest_level,
        "buying_intent": buying_intent,
        "key_objections": [str(item) for item in key_objections if str(item).strip()],
        "pain_points": [str(item) for item in pain_points if str(item).strip()],
        "validation_signal": validation_signal,
        "summary": summary,
        "recommended_next_action": str(data.get("recommended_next_action") or "").strip(),
        "raw_analysis": {**data, "parsed_reply": reply_text},
    }


def analyze_prospect(prospect: dict[str, Any]) -> dict[str, Any]:
    prospect_id = str(prospect["id"])
    messages = list(reversed(db_messages.list_messages_for_prospect(prospect_id, limit=100)))
    conversation_text = _conversation_text(prospect, messages)
    prompt = "\n\n".join([ANALYTICS_PROMPT, conversation_text])
    analysis = _parse_analysis(generate_reply(prompt), prospect)
    status = CLASSIFICATION_TO_STATUS[analysis["classification"]]

    db_analytics.upsert_latest_analytics_result(
        prospect_id=prospect_id,
        classification=analysis["classification"],
        interest_level=analysis["interest_level"],
        buying_intent=analysis["buying_intent"],
        key_objections=analysis["key_objections"],
        pain_points=analysis["pain_points"],
        validation_signal=analysis["validation_signal"],
        raw_analysis=analysis["raw_analysis"],
    )

    if status:
        db_prospects.update_prospect_status(prospect_id, status)

    return analysis


def process_analytics_batch(prospects: list[dict[str, Any]]) -> int:
    processed = 0
    for prospect in prospects:
        try:
            analyze_prospect(prospect)
        except Exception:
            logger.exception("Analytics prospect analysis failed", extra={"prospect_id": prospect.get("id")})
        finally:
            processed += 1
    return processed


def run_analytics_job(batch_size: int = 25, max_prospects: int = 100) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")
    if max_prospects <= 0:
        raise ValueError("max_prospects must be greater than 0")

    job = _create_analytics_job()
    job_id = str(job["id"])
    processed = 0
    offset = 0

    try:
        while processed < max_prospects:
            fetch_batch_size = min(batch_size, max_prospects - processed)
            prospects = _list_prospects(fetch_batch_size, offset)
            if not prospects:
                break

            processed += process_analytics_batch(prospects)
            _update_analytics_job(job_id, prospects_processed=processed)
            offset += fetch_batch_size

        metrics = db_metrics.upsert_dashboard_metrics()
        _update_analytics_job(
            job_id,
            status="complete",
            prospects_processed=processed,
        )
        return {
            "job": _get_analytics_job(job_id),
            "prospects_processed": processed,
            "metrics": metrics,
        }
    except Exception as exc:
        _update_analytics_job(
            job_id,
            status="error",
            error_msg=str(exc),
            prospects_processed=processed,
        )
        raise
