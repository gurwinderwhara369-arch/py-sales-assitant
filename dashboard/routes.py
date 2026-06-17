from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from db import analytics as db_analytics
from db import messages as db_messages
from db import metrics as db_metrics
from db import prospects as db_prospects
from db import templates as db_templates
from db.client import get_client, response_data, table
from jobs.analytics_job import run_analytics_job as run_dashboard_analytics_job
from utils.jsonify import jsonify

import config


DASHBOARD_SESSION_COOKIE = "dashboard_session"
DASHBOARD_SESSION_MAX_AGE_SECONDS = 14 * 24 * 60 * 60
ENV_ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$")


def _is_local_or_private_request(request: Request) -> bool:
    if request.client is None:
        return False

    host = request.client.host
    if host == "localhost":
        return True

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False

    return ip.is_private or ip.is_loopback


def _verify_basic_auth(request: Request, username: str, password: str) -> bool:
    header = request.headers.get("Authorization", "")
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False

    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False

    provided_username, _, provided_password = decoded.partition(":")
    if not provided_username:
        return False

    return hmac.compare_digest(provided_username, username) and hmac.compare_digest(
        provided_password,
        password,
    )


def _dashboard_session_secret() -> bytes:
    settings = config.get_settings()
    return f"{settings.app_env}:{settings.dashboard.username}:{settings.dashboard.password}".encode()


def _sign_dashboard_session(username: str) -> str:
    now = int(time.time())
    unsigned = base64.urlsafe_b64encode(f"{username}:{now}".encode()).rstrip(b"=").decode()
    signature = hmac.new(_dashboard_session_secret(), unsigned.encode(), hashlib.sha256).hexdigest()
    return f"{unsigned}.{signature}"


def _verify_dashboard_session(request: Request) -> bool:
    token = request.cookies.get(DASHBOARD_SESSION_COOKIE)
    if not token:
        return False

    unsigned, _, signature = token.partition(".")
    if not unsigned or not signature:
        return False

    expected_signature = hmac.new(_dashboard_session_secret(), unsigned.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_signature, signature):
        return False

    try:
        padded = unsigned + "=" * (-len(unsigned) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode()).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False

    username, _, issued_at = decoded.partition(":")
    if not username or not issued_at:
        return False

    try:
        issued = int(issued_at)
    except ValueError:
        return False

    return time.time() - issued <= DASHBOARD_SESSION_MAX_AGE_SECONDS


def _require_dashboard_access(request: Request) -> None:
    settings = config.get_settings()
    if _verify_dashboard_session(request):
        return

    if settings.dashboard.username and settings.dashboard.password:
        if not _verify_basic_auth(
            request,
            settings.dashboard.username,
            settings.dashboard.password,
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid dashboard credentials",
                headers={"WWW-Authenticate": 'Basic realm="Instagram Cold DM Dashboard"'},
            )
        return

    if not _is_local_or_private_request(request):
        raise HTTPException(status_code=403, detail="Dashboard access denied")


router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(_require_dashboard_access)],
)
instagram_oauth_router = APIRouter(
    prefix="/instagram",
    tags=["dashboard"],
    dependencies=[Depends(_require_dashboard_access)],
)
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

env = Environment(
    loader=FileSystemLoader(TEMPLATES_DIR),
    autoescape=select_autoescape(["html", "xml"]),
)


def _render(template_name: str, **context: Any) -> HTMLResponse:
    template = env.get_template(template_name)
    request = context.get("request")
    if isinstance(request, Request):
        template.globals["url_for"] = request.url_for
    return HTMLResponse(template.render(**context))


auth_router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@auth_router.get("/login", include_in_schema=False)
async def dashboard_login(request: Request) -> HTMLResponse:
    if _verify_dashboard_session(request):
        return RedirectResponse(url="/dashboard", status_code=303)
    return _render("login.html", request=request)


@auth_router.post("/login", include_in_schema=False)
async def dashboard_login_submit(request: Request) -> Response:
    form = await request.form()
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    settings = config.get_settings()

    if not username or not password or not hmac.compare_digest(username, settings.dashboard.username or "") or not hmac.compare_digest(password, settings.dashboard.password or ""):
        return _render("login.html", request=request, error="Invalid username or password")

    token = _sign_dashboard_session(username)
    response = RedirectResponse(url="/dashboard", status_code=303)
    response.set_cookie(
        DASHBOARD_SESSION_COOKIE,
        token,
        max_age=DASHBOARD_SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@auth_router.post("/logout", include_in_schema=False)
async def dashboard_logout() -> RedirectResponse:
    response = RedirectResponse(url="/dashboard/login", status_code=303)
    response.delete_cookie(DASHBOARD_SESSION_COOKIE)
    return response


def _format_datetime(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _active_template_context(prospect: dict[str, Any]) -> dict[str, Any] | None:
    active_template_id = prospect.get("active_template_id")
    if not active_template_id:
        return None

    result = (
        table("template_versions")
        .select("*, templates(name, status)")
        .eq("id", str(active_template_id))
        .single()
        .execute()
    )
    version = (response_data(result) or [None])[0]
    if not version:
        return None

    template = version.get("templates") or {}
    version["template_name"] = template.get("name") or version.get("template_id")
    version["template_status"] = template.get("status")
    return version


def _rate(numerator: int | float, denominator: int | float) -> float:
    denominator = _to_float(denominator)
    if denominator <= 0:
        return 0.0
    return round((_to_float(numerator) / denominator) * 100, 2)


def _tags_value(tags: Any) -> list[str]:
    if isinstance(tags, list):
        return [str(tag) for tag in tags if str(tag).strip()]
    if isinstance(tags, tuple):
        return [str(tag) for tag in tags if str(tag).strip()]
    if isinstance(tags, str):
        return [tag.strip() for tag in tags.split(",") if tag.strip()]
    return []


def _tags_csv(tags: Any) -> str:
    return ", ".join(_tags_value(tags))

def _latest_dashboard_metrics() -> dict[str, Any]:
    result = (
        table("dashboard_metrics")
        .select("*")
        .order("last_updated_at", desc=True, nullsfirst=True)
        .limit(1)
        .execute()
    )
    row = (response_data(result) or [None])[0]
    return row or db_metrics.calculate_dashboard_metrics()


def _mask_secret(value: str | None) -> str:
    if not value:
        return "Not set"
    if len(value) <= 10:
        return "*" * len(value)
    return f"{value[:4]}…{value[-4:]}"


def _read_env_lines() -> list[str]:
    env_path = config.BASE_DIR / ".env"
    if not env_path.exists():
        return []
    return env_path.read_text(encoding="utf-8").splitlines()


def _parse_env_assignment(line: str) -> tuple[str, str] | None:
    match = ENV_ASSIGNMENT_RE.match(line)
    if not match:
        return None
    return match.group(1), match.group(2).strip()


def _quote_env_value(value: str) -> str:
    return json.dumps(value)


def _set_env_value(key: str, value: str) -> None:
    if "\n" in value or "\r" in value:
        raise ValueError(f"Invalid value for {key}: newlines are not allowed")

    lines = _read_env_lines()
    quoted_value = _quote_env_value(value)
    updated = False
    for index, line in enumerate(lines):
        assignment = _parse_env_assignment(line)
        if assignment and assignment[0] == key:
            lines[index] = f"{key}={quoted_value}"
            updated = True
            break
    if not updated:
        lines.append(f"{key}={quoted_value}")
    config.BASE_DIR.joinpath(".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _save_instagram_oauth_env_values(values: dict[str, str]) -> None:
    for key, value in values.items():
        _set_env_value(key, value)
    config.get_settings.cache_clear()
    get_client.cache_clear()


def _instagram_oauth_error_redirect(error: str) -> RedirectResponse:
    return RedirectResponse(
        url=f"/dashboard/settings?message=oauth_error&error={quote(error)}",
        status_code=303,
    )


def _save_dashboard_env_settings(form: Any) -> None:
    values = {
        "META_APP_ID": str(form.get("meta_app_id") or "").strip(),
        "INSTAGRAM_PAGE_ID": str(form.get("instagram_page_id") or "").strip(),
        "INSTAGRAM_BUSINESS_ACCOUNT_ID": str(form.get("instagram_business_account_id") or "").strip(),
        "INSTAGRAM_VERIFY_TOKEN": str(form.get("instagram_verify_token") or "").strip(),
        "INSTAGRAM_PAGE_ACCESS_TOKEN": str(form.get("instagram_page_access_token") or "").strip(),
        "INSTAGRAM_APP_SECRET": str(form.get("instagram_app_secret") or "").strip(),
    }
    optional_keys = {"META_APP_ID", "INSTAGRAM_PAGE_ID", "INSTAGRAM_BUSINESS_ACCOUNT_ID"}
    for key, value in values.items():
        if value or key in optional_keys:
            _set_env_value(key, value)
    if values["INSTAGRAM_VERIFY_TOKEN"]:
        _set_env_value("WEBHOOK_VERIFY_TOKEN", values["INSTAGRAM_VERIFY_TOKEN"])


def _instagram_oauth_success_redirect(username: str, user_id: str) -> RedirectResponse:
    return RedirectResponse(
        url=f"/dashboard/settings?{urlencode({'auth': 'success', 'account': username, 'id': user_id})}",
        status_code=303,
    )


def _fetch_instagram_profile() -> dict[str, Any]:
    settings = config.get_settings()
    response = requests.get(
        "https://graph.facebook.com/v20.0/me",
        params={
            "fields": "id,name,username,picture.type(large),instagram_business_account{id,username,name,profile_picture_url}",
            "access_token": settings.instagram.page_access_token,
        },
        timeout=15,
    )
    if not response.ok:
        return {"ok": False, "error": response.text}
    data = response.json()
    instagram = data.get("instagram_business_account") or {}
    return {
        "ok": True,
        "page_id": data.get("id"),
        "page_name": data.get("name"),
        "page_username": data.get("username"),
        "instagram_business_account_id": instagram.get("id"),
        "instagram_username": instagram.get("username"),
        "instagram_name": instagram.get("name"),
        "instagram_profile_picture_url": instagram.get("profile_picture_url"),
    }


def _recent_prospects(limit: int = 10) -> list[dict[str, Any]]:
    result = (
        table("prospects")
        .select("*")
        .order("last_message_at", desc=True, nullsfirst=True)
        .limit(limit)
        .execute()
    )
    rows = response_data(result) or []
    for row in rows:
        row["tags_list"] = _tags_value(row.get("tags"))
        row["created_at_display"] = _format_datetime(row.get("created_at"))
        row["last_message_at_display"] = _format_datetime(row.get("last_message_at"))
    return rows


def _recent_jobs(limit: int = 5) -> list[dict[str, Any]]:
    result = (
        table("analytics_jobs")
        .select("*")
        .order("started_at", desc=True, nullsfirst=True)
        .limit(limit)
        .execute()
    )
    rows = response_data(result) or []
    for row in rows:
        row["started_at_display"] = _format_datetime(row.get("started_at"))
        row["completed_at_display"] = _format_datetime(row.get("completed_at"))
    return rows


def _template_version_metrics(
    version: dict[str, Any],
    prospects_by_template_id: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    if prospects_by_template_id is None:
        result = (
            table("prospects")
            .select("status")
            .eq("active_template_id", version["id"])
            .execute()
        )
        prospects = response_data(result) or []
    else:
        prospects = prospects_by_template_id.get(str(version["id"]), [])

    total_sends = _to_int(version.get("total_sends"))
    total_replies = _to_int(version.get("total_replies"))
    conversions = sum(1 for prospect in prospects if prospect.get("status") == "converted")

    return {
        **version,
        "created_at_display": _format_datetime(version.get("created_at")),
        "reply_rate": _rate(total_replies, total_sends),
        "conversion_rate": _rate(conversions, total_replies),
        "total_conversions": conversions,
    }


def _templates_with_performance(limit: int = 100) -> list[dict[str, Any]]:
    templates = db_templates.list_templates(limit=limit)
    version_ids = [
        str(version["id"])
        for template in templates
        for version in template.get("versions", [])
    ]
    prospects_by_template_id: dict[str, list[dict[str, Any]]] = {}
    if version_ids:
        result = (
            table("prospects")
            .select("active_template_id", "status")
            .in_("active_template_id", version_ids)
            .execute()
        )
        for prospect in response_data(result) or []:
            template_id = str(prospect.get("active_template_id") or "")
            if template_id:
                prospects_by_template_id.setdefault(template_id, []).append(prospect)

    for template in templates:
        template["versions"] = [
            _template_version_metrics(version, prospects_by_template_id)
            for version in template.get("versions", [])
        ]
    return templates


def _get_template_by_id(template_id: str) -> dict[str, Any] | None:
    result = table("templates").select("*").eq("id", template_id).single().execute()
    return (response_data(result) or [None])[0]


def _prospect_context(prospect: dict[str, Any]) -> dict[str, Any]:
    prospect = {**prospect}
    prospect["tags_list"] = _tags_value(prospect.get("tags"))
    prospect["tags_csv"] = _tags_csv(prospect.get("tags"))
    prospect["created_at_display"] = _format_datetime(prospect.get("created_at"))
    prospect["greeting_sent_at_display"] = _format_datetime(prospect.get("greeting_sent_at"))
    prospect["template_sent_at_display"] = _format_datetime(prospect.get("template_sent_at"))
    prospect["first_reply_at_display"] = _format_datetime(prospect.get("first_reply_at"))
    prospect["last_message_at_display"] = _format_datetime(prospect.get("last_message_at"))
    active_template = _active_template_context(prospect)
    if active_template:
        active_template["created_at_display"] = _format_datetime(active_template.get("created_at"))
    prospect["active_template"] = active_template
    return prospect


def _messages_context(prospect_id: str) -> list[dict[str, Any]]:
    messages = sorted(
        db_messages.list_messages_for_prospect(prospect_id, limit=250),
        key=lambda item: str(item.get("sent_at") or ""),
    )
    for message in messages:
        message["sent_at_display"] = _format_datetime(message.get("sent_at"))
        message["seen_at_display"] = _format_datetime(message.get("seen_at"))
        message["delivered_at_display"] = _format_datetime(message.get("delivered_at"))
    return messages


def _analytics_context(prospect_id: str) -> list[dict[str, Any]]:
    results = db_analytics.list_analytics_results(prospect_id, limit=25)
    for result in results:
        result["analyzed_at_display"] = _format_datetime(result.get("analyzed_at"))
    return results


def _list_prospects(limit: int, offset: int, status: str | None, tag: str | None, search: str | None) -> list[dict[str, Any]]:
    fetch_limit = min(max(limit * 4, limit), 500)
    result = (
        table("prospects")
        .select("*")
        .order("last_message_at", desc=True, nullsfirst=True)
        .range(0, fetch_limit - 1)
        .execute()
    )
    rows = response_data(result) or []

    if status:
        rows = [row for row in rows if row.get("status") == status]
    if tag:
        rows = [row for row in rows if tag in _tags_value(row.get("tags"))]
    if search:
        needle = search.strip().lower()
        rows = [
            row
            for row in rows
            if needle
            in " ".join(
                [
                    str(row.get("instagram_username") or ""),
                    str(row.get("display_name") or ""),
                    str(row.get("notes") or ""),
                ]
            ).lower()
        ]

    rows = rows[offset : offset + limit]
    for row in rows:
        row["tags_list"] = _tags_value(row.get("tags"))
        row["last_message_at_display"] = _format_datetime(row.get("last_message_at"))
    return rows


@router.get("", include_in_schema=False)
@router.get("/", name="dashboard_index")
async def dashboard_index(request: Request) -> HTMLResponse:
    metrics = await asyncio.to_thread(_latest_dashboard_metrics)
    recent_prospects = await asyncio.to_thread(_recent_prospects)
    templates = await asyncio.to_thread(_templates_with_performance)
    recent_jobs = await asyncio.to_thread(_recent_jobs)
    return _render(
        "index.html",
        request=request,
        metrics=metrics,
        recent_prospects=recent_prospects,
        templates=templates,
        recent_jobs=recent_jobs,
    )


@router.get("/summary", name="dashboard_summary")
async def dashboard_summary(request: Request) -> HTMLResponse:
    return await dashboard_index(request)


@router.get("/prospects", name="prospect_list")
async def prospect_list(
    request: Request,
    status: str | None = None,
    tag: str | None = None,
    search: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> HTMLResponse:
    prospects = await asyncio.to_thread(_list_prospects, limit, offset, status, tag, search)
    metrics = await asyncio.to_thread(_latest_dashboard_metrics)
    return _render(
        "prospect_list.html",
        request=request,
        metrics=_latest_dashboard_metrics(),
        prospects=prospects,
        limit=limit,
        offset=offset,
        status=status,
        tag=tag,
        search=search,
    )


@router.get("/prospects/{prospect_id}", name="conversation")
async def conversation(request: Request, prospect_id: str) -> HTMLResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    prospect_context = await asyncio.to_thread(_prospect_context, prospect)
    messages = await asyncio.to_thread(_messages_context, prospect_id)
    analytics_results = await asyncio.to_thread(_analytics_context, prospect_id)
    templates = await asyncio.to_thread(_templates_with_performance, 250)

    return _render(
        "conversation.html",
        request=request,
        metrics=_latest_dashboard_metrics(),
        prospect=prospect_context,
        messages=messages,
        analytics_results=analytics_results,
        templates=templates,
    )


@router.post("/prospects/{prospect_id}/status", name="update_prospect_status")
async def update_prospect_status(prospect_id: str, status: str = Query(..., min_length=1)) -> RedirectResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    db_prospects.update_prospect_status(prospect_id, status)
    return RedirectResponse(url=f"/dashboard/prospects/{prospect_id}", status_code=303)


@router.post("/prospects/{prospect_id}/notes", name="update_prospect_notes")
async def update_prospect_notes(prospect_id: str, notes: str = Query("")) -> RedirectResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    db_prospects.update_prospect_notes(prospect_id, notes)
    return RedirectResponse(url=f"/dashboard/prospects/{prospect_id}", status_code=303)


@router.post("/prospects/{prospect_id}/tags", name="update_prospect_tags")
async def update_prospect_tags(prospect_id: str, tags: str = Query("")) -> RedirectResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    db_prospects.set_prospect_tags(prospect_id, tags)
    return RedirectResponse(url=f"/dashboard/prospects/{prospect_id}", status_code=303)


@router.post("/prospects/{prospect_id}/greeting-sent", name="mark_greeting_sent")
async def mark_greeting_sent(prospect_id: str) -> RedirectResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")

    db_prospects.mark_greeting_sent(prospect_id)
    return RedirectResponse(url=f"/dashboard/prospects/{prospect_id}", status_code=303)


@router.post("/prospects/{prospect_id}/template-sent", name="mark_template_sent")
async def mark_template_sent(
    prospect_id: str,
    template_version_id: str = Query(..., min_length=1),
) -> RedirectResponse:
    prospect = db_prospects.get_prospect_by_id(prospect_id)
    if not prospect:
        raise HTTPException(status_code=404, detail="Prospect not found")
    template_body = db_templates.get_template_version_body(template_version_id)
    if template_body is None:
        raise HTTPException(status_code=404, detail="Template version not found")

    db_messages.insert_message(
        prospect_id=prospect_id,
        direction="outgoing",
        body=template_body,
    )
    db_prospects.mark_template_sent(prospect_id, template_version_id)
    return RedirectResponse(url=f"/dashboard/prospects/{prospect_id}", status_code=303)


@router.get("/templates", name="templates_manager")
async def templates_manager(request: Request) -> HTMLResponse:
    metrics = await asyncio.to_thread(_latest_dashboard_metrics)
    templates = await asyncio.to_thread(_templates_with_performance)
    recent_jobs = await asyncio.to_thread(_recent_jobs)
    return _render(
        "templates_view.html",
        request=request,
        metrics=metrics,
        templates=templates,
        recent_jobs=recent_jobs,
    )


@router.get("/settings", name="dashboard_settings")
async def dashboard_settings(request: Request, message: str | None = None) -> HTMLResponse:
    settings = config.get_settings()
    return _render(
        "settings.html",
        request=request,
        settings=settings,
        mask_secret=_mask_secret,
        message=message,
    )


@router.post("/settings", name="save_dashboard_settings")
async def save_dashboard_settings(request: Request) -> RedirectResponse:
    form = await request.form()
    _save_dashboard_env_settings(form)
    return RedirectResponse(url="/dashboard/settings?message=saved", status_code=303)


@router.get("/settings/instagram/profile", name="instagram_profile")
async def instagram_profile() -> JSONResponse:
    return JSONResponse(jsonify(await asyncio.to_thread(_fetch_instagram_profile)))


@instagram_oauth_router.get("/oauth/start", name="instagram_oauth_start")
async def instagram_oauth_start() -> RedirectResponse:
    settings = config.get_settings()
    client_id = settings.instagram.oauth_client_id
    client_secret = settings.instagram.oauth_client_secret
    if not client_id or not client_secret:
        return JSONResponse(
            status_code=400,
            content={"detail": "Instagram OAuth client_id and client_secret are required"},
        )

    redirect_uri = settings.instagram.oauth_redirect_uri or f"{settings.base_url}/instagram/oauth/callback"
    authorize_url = "https://api.instagram.com/oauth/authorize"
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": settings.instagram.oauth_scope or "user_profile",
            "response_type": "code",
        }
    )
    return RedirectResponse(url=f"{authorize_url}?{query}", status_code=303)


@instagram_oauth_router.get("/oauth/callback", name="instagram_oauth_callback")
async def instagram_oauth_callback(request: Request) -> RedirectResponse:
    settings = config.get_settings()
    code = (request.query_params.get("code") or "").replace("#_", "")
    try:
        if not code:
            raise ValueError("Missing Instagram OAuth code")
        if not settings.instagram.oauth_client_id or not settings.instagram.oauth_client_secret:
            raise ValueError("Instagram OAuth client_id and client_secret are required")

        redirect_uri = settings.instagram.oauth_redirect_uri or f"{settings.base_url}/instagram/oauth/callback"
        short_token_response = await asyncio.to_thread(
            requests.post,
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": settings.instagram.oauth_client_id,
                "client_secret": settings.instagram.oauth_client_secret,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": code,
            },
            timeout=15,
        )
        if not short_token_response.ok:
            raise ValueError(short_token_response.text or "Instagram short-lived token exchange failed")
        short_token_data = short_token_response.json()
        short_access_token = str(short_token_data.get("access_token") or "")
        if not short_access_token:
            raise ValueError("Instagram short-lived token response missing access_token")

        long_token_response = await asyncio.to_thread(
            requests.get,
            "https://graph.instagram.com/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": settings.instagram.oauth_client_secret,
                "access_token": short_access_token,
            },
            timeout=15,
        )
        if not long_token_response.ok:
            raise ValueError(long_token_response.text or "Instagram long-lived token exchange failed")
        long_token_data = long_token_response.json()
        long_access_token = str(long_token_data.get("access_token") or "")
        if not long_access_token:
            raise ValueError("Instagram long-lived token response missing access_token")

        expires_in = _to_int(long_token_data.get("expires_in"), 0)
        token_expires_at = str(int(time.time()) + expires_in) if expires_in else ""
        profile_response = await asyncio.to_thread(
            requests.get,
            "https://graph.instagram.com/v24.0/me",
            params={
                "fields": "id,user_id,username,account_type",
                "access_token": long_access_token,
            },
            timeout=15,
        )
        if not profile_response.ok:
            raise ValueError(profile_response.text or "Instagram profile fetch failed")
        profile = profile_response.json()
        user_id = str(profile.get("user_id") or profile.get("id") or short_token_data.get("user_id") or "")
        username = str(profile.get("username") or user_id)
        if not user_id:
            raise ValueError("Instagram profile response missing id or user_id")

        _save_instagram_oauth_env_values(
            {
                "INSTAGRAM_USER_ID": user_id,
                "INSTAGRAM_USERNAME": username,
                "INSTAGRAM_TOKEN_TYPE": str(long_token_data.get("token_type") or ""),
                "INSTAGRAM_TOKEN_EXPIRES_AT": token_expires_at,
                "INSTAGRAM_OAUTH_ACCESS_TOKEN": long_access_token,
            }
        )
        return _instagram_oauth_success_redirect(username, user_id)
    except Exception as exc:
        return _instagram_oauth_error_redirect(str(exc))


@router.post("/templates/create", name="create_template")
async def create_template(name: str = Query(..., min_length=1), body: str = Query(..., min_length=1)) -> RedirectResponse:
    db_templates.create_template(name=name, body=body)
    return RedirectResponse(url="/dashboard/templates", status_code=303)


@router.post("/templates/version", name="create_template_version")
async def create_template_version(
    template_id: str = Query(..., min_length=1),
    body: str = Query(..., min_length=1),
) -> RedirectResponse:
    if not _get_template_by_id(template_id):
        raise HTTPException(status_code=404, detail="Template not found")

    db_templates.create_template_version(template_id=template_id, body=body)
    return RedirectResponse(url="/dashboard/templates", status_code=303)


@router.post("/templates/archive", name="archive_template")
async def archive_template(template_id: str = Query(..., min_length=1)) -> RedirectResponse:
    template = db_templates.archive_template(template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    return RedirectResponse(url="/dashboard/templates", status_code=303)


@router.post("/analytics/run", name="run_analytics")
async def run_analytics(
    batch_size: int = Query(25, ge=1, le=100),
    max_prospects: int = Query(100, ge=1, le=1000),
) -> JSONResponse:
    try:
        result = await asyncio.to_thread(run_dashboard_analytics_job, batch_size, max_prospects)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return JSONResponse(jsonify(result))


@router.get("/metrics", name="dashboard_metrics")
async def dashboard_metrics() -> JSONResponse:
    return JSONResponse(jsonify(db_metrics.calculate_dashboard_metrics()))
