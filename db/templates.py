from datetime import datetime, timezone
from typing import Any

from db.client import table, response_data


def _row_or_none(result: Any) -> dict[str, Any] | None:
    data = response_data(result)
    return data[0] if data else None


def _version_number(template_id: str) -> int:
    result = (
        table("template_versions")
        .select("version")
        .eq("template_id", template_id)
        .order("version", desc=True)
        .limit(1)
        .execute()
    )
    rows = response_data(result) or []
    return int(rows[0]["version"]) + 1 if rows else 1


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_template(name: str, body: str, status: str = "active") -> dict[str, Any]:
    template_result = table("templates").insert({"name": name, "status": status}).select("*").single().execute()
    template = response_data(template_result)[0]

    version = create_template_version(template["id"], body, version=1)
    return {**template, "version": version}


def update_template(
    template_id: str,
    name: str | None = None,
    body: str | None = None,
    status: str | None = None,
    create_new_version: bool = True,
) -> dict[str, Any] | None:
    payload: dict[str, Any] = {}
    if name is not None:
        payload["name"] = name
    if status is not None:
        payload["status"] = status

    template_result = (
        table("templates")
        .update(payload)
        .eq("id", template_id)
        .select("*")
        .single()
        .execute()
    )
    template = _row_or_none(template_result)
    if not template:
        return None

    version = None
    if body is not None and create_new_version:
        version = create_template_version(template_id, body)

    return {**template, "version": version} if version else template


def archive_template(template_id: str) -> dict[str, Any] | None:
    result = (
        table("templates")
        .update({"status": "archived"})
        .eq("id", template_id)
        .select("*")
        .single()
        .execute()
    )
    return _row_or_none(result)


def create_template_version(template_id: str, body: str, version: int | None = None) -> dict[str, Any]:
    version_number = version or _version_number(template_id)
    now = _utc_now()
    payload = {
        "template_id": template_id,
        "body": body,
        "version": version_number,
        "status": "active",
        "total_sends": 0,
        "total_seen": 0,
        "total_replies": 0,
        "updated_at": now,
    }

    result = (
        table("template_versions")
        .insert(payload)
        .select("*")
        .single()
        .execute()
    )

    (
        table("template_versions")
        .update({"status": "archived", "updated_at": now})
        .eq("template_id", template_id)
        .lt("version", version_number)
        .execute()
    )

    return response_data(result)[0]


def list_templates(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    templates_result = (
        table("templates")
        .select("*")
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )

    templates_rows = response_data(templates_result) or []
    return [_template_with_versions(template) for template in templates_rows]


def list_template_versions(template_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    query = table("template_versions").select("*")

    if template_id:
        query = query.eq("template_id", template_id)

    result = query.order("created_at", desc=True).limit(limit).execute()
    return response_data(result) or []


def get_template_version_metrics(template_version_id: str) -> dict[str, Any] | None:
    result = (
        table("template_versions")
        .select("*")
        .eq("id", template_version_id)
        .single()
        .execute()
    )
    return _row_or_none(result)


def get_template_version_body(template_version_id: str) -> str | None:
    version = get_template_version_metrics(template_version_id)
    if not version:
        return None
    return str(version.get("body") or "")


def _template_with_versions(template: dict[str, Any]) -> dict[str, Any]:
    versions = list_template_versions(template["id"])
    return {**template, "versions": versions}
