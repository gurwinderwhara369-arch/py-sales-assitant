from __future__ import annotations

import asyncio
import hashlib
import hmac
import importlib
import json
import os
import signal
import subprocess
import sys

sys.dont_write_bytecode = True

import compileall
import time
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from burst.handler import BurstFlushResult, BurstMessageHandler
from db import messages as db_messages

HOST = "127.0.0.1"
PORT = 8010
BASE_URL = f"http://{HOST}:{PORT}"
VERIFY_TOKEN = "smoke-test-verify-token"
APP_SECRET = "smoke-test-app-secret"
DASHBOARD_USERNAME = "smoke_user"
DASHBOARD_PASSWORD = "smoke_password"
STARTUP_TIMEOUT_SECONDS = 20
REQUEST_TIMEOUT_SECONDS = 10
flushed: list[BurstFlushResult] = []

SMOKE_ENV = {
    "APP_ENV": "smoke",
    "DEBUG": "false",
    "BASE_URL": BASE_URL,
    "WEBHOOK_PATH": "/instagram/webhook",
    "WEBHOOK_VERIFY_TOKEN": VERIFY_TOKEN,
    "SUPABASE_URL": "https://smoke.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "smoke-service-role-key",
    "INSTAGRAM_VERIFY_TOKEN": VERIFY_TOKEN,
    "INSTAGRAM_PAGE_ACCESS_TOKEN": "smoke-page-access-token",
    "INSTAGRAM_APP_SECRET": APP_SECRET,
    "GOOGLE_API_KEY": "smoke-google-api-key",
    "GOOGLE_AI_MODEL": "gemma-4-31b",
    "AI_MAX_OUTPUT_TOKENS": "16",
    "AI_TEMPERATURE": "0.1",
    "BURST_WAIT_SECONDS": "0.05",
    "BURST_MAX_MESSAGES": "3",
    "TYPING_DELAY_MIN_SECONDS": "0",
    "TYPING_DELAY_MAX_SECONDS": "1",
    "DASHBOARD_USERNAME": DASHBOARD_USERNAME,
    "DASHBOARD_PASSWORD": DASHBOARD_PASSWORD,
}


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _env_with_smoke_values() -> dict[str, str]:
    env = os.environ.copy()
    env.update(SMOKE_ENV)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _file_hash(path: Path) -> str | None:
    if not path.exists():
        return None
    return sha256(path.read_bytes()).hexdigest()


def _wait_for_health() -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = requests.get(urljoin(BASE_URL, "health"), timeout=1)
            if response.status_code == 200 and response.json().get("status") == "ok":
                return
        except Exception as exc:  # pragma: no cover - diagnostic path
            last_error = exc
        time.sleep(0.25)
    raise TimeoutError(f"uvicorn did not become healthy on {BASE_URL}: {last_error}")


def _request(method: str, path: str, **kwargs: Any) -> requests.Response:
    return requests.request(method, urljoin(BASE_URL, path.lstrip("/")), timeout=REQUEST_TIMEOUT_SECONDS, **kwargs)


def _meta_signature(body: bytes) -> str:
    digest = hmac.new(APP_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _webhook_payload() -> bytes:
    payload = {
        "object": "instagram",
        "entry": [
            {
                "id": "smoke-page",
                "time": 0,
                "messaging": [
                    {
                        "sender": {"id": "smoke-user", "username": "smoke_user"},
                        "recipient": {"id": "smoke-page"},
                        "timestamp": 0,
                        "message": {"mid": "smoke-message", "text": "hello"},
                    },
                ],
            },
        ],
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _check_dashboard_login() -> requests.cookies.RequestsCookieJar:
    login_get = _request("GET", "/dashboard/login")
    _check(login_get.status_code == 200, f"dashboard login GET returned {login_get.status_code}")
    _check("MyMua Instagram Outreach" in login_get.text, "dashboard login page did not render")

    login_post = _request(
        "POST",
        "/dashboard/login",
        data={"username": DASHBOARD_USERNAME, "password": DASHBOARD_PASSWORD},
        allow_redirects=False,
    )
    _check(login_post.status_code == 303, f"dashboard login POST returned {login_post.status_code}")
    _check(login_post.headers.get("Location") == "/dashboard", f"unexpected login redirect: {login_post.headers.get('Location')}")
    _check(DASHBOARD_USERNAME in login_post.cookies.get("dashboard_session", ""), "dashboard session cookie was not set")
    return login_post.cookies


def _check_dashboard_settings(cookies: requests.cookies.RequestsCookieJar) -> None:
    response = _request("GET", "/dashboard/settings", cookies=cookies)
    _check(response.status_code == 200, f"dashboard settings returned {response.status_code}")
    for marker in ("Meta App ID", "Facebook Page ID", "Instagram Business Account ID", "Page access token", "Meta app secret"):
        _check(marker in response.text, f"dashboard settings page is missing {marker}")


def _check_raw_burst_part_normalisation() -> None:
    normalised = db_messages._normalise_raw_burst_parts(
        [
            {"id": "m1", "body": "one", "sent_at": "2026-06-16T00:00:00Z"},
            {"id": "m2", "body": "two", "sent_at": None},
        ]
    )
    _check(normalised == ["one", "two"], "raw burst metadata was not normalised to bodies")
    _check(all(isinstance(item, str) for item in normalised), "normalised raw burst parts were not strings")


def _check_static_assets() -> None:
    css = _request("GET", "/static/css/style.css")
    _check(css.status_code == 200 and "content-type" in {header.lower() for header in css.headers}, "CSS asset did not load")
    js = _request("GET", "/static/js/analytics.js")
    _check(js.status_code == 200 and "content-type" in {header.lower() for header in js.headers}, "JS asset did not load")


def _check_webhook_verification() -> None:
    response = _request(
        "GET",
        "/instagram/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "smoke-challenge",
        },
    )
    _check(response.status_code == 200, f"webhook verification returned {response.status_code}")
    _check(response.text == "smoke-challenge", "webhook verification challenge mismatch")


def _check_webhook_signatures() -> None:
    body = _webhook_payload()

    invalid = _request(
        "POST",
        "/instagram/webhook",
        data=body,
        headers={"X-Hub-Signature-256": "sha256=invalid"},
        allow_redirects=False,
    )
    _check(invalid.status_code == 403, f"invalid webhook signature returned {invalid.status_code}")

    valid = _request(
        "POST",
        "/instagram/webhook",
        data=body,
        headers={"X-Hub-Signature-256": _meta_signature(body), "Content-Type": "application/json"},
        allow_redirects=False,
    )
    _check(valid.status_code == 200, f"valid webhook signature returned {valid.status_code}")
    _check(valid.json().get("ok") is True, "valid webhook signature response was not ok")


async def _capture_flush(result: BurstFlushResult) -> None:
    flushed.append(result)


async def _check_burst_grouping() -> None:
    handler = BurstMessageHandler(wait_seconds=0.2, max_messages=3, process_callback=_capture_flush)
    await handler.add_message("prospect-smoke", "one")
    await handler.add_message("prospect-smoke", "two")
    await asyncio.sleep(0.05)
    _check(not flushed, "burst flushed before max message threshold")

    await handler.add_message("prospect-smoke", "three")
    _check(len(flushed) == 1, "burst did not flush exactly once at max threshold")
    _check(
        flushed[0].raw_parts
        == [
            {"id": None, "body": "one", "sent_at": None},
            {"id": None, "body": "two", "sent_at": None},
            {"id": None, "body": "three", "sent_at": None},
        ],
        "burst raw parts did not preserve metadata",
    )
    _check(flushed[0].grouped_body == "one\n\ntwo\n\nthree", "burst grouped body mismatch")

    legacy_parts: list[tuple[str, str, list[dict[str, Any]]]] = []

    async def _capture_legacy(
        prospect_id: str,
        grouped_body: str,
        raw_parts: list[dict[str, Any]],
    ) -> None:
        legacy_parts.append((prospect_id, grouped_body, raw_parts))

    legacy_handler = BurstMessageHandler(wait_seconds=0.2, max_messages=3, process_callback=_capture_legacy)
    await legacy_handler.add_message("prospect-smoke", "one")
    await legacy_handler.add_message("prospect-smoke", "two")
    await legacy_handler.add_message("prospect-smoke", "three")
    _check(
        legacy_parts
        == [
            (
                "prospect-smoke",
                "one\n\ntwo\n\nthree",
                [
                    {"id": None, "body": "one", "sent_at": None},
                    {"id": None, "body": "two", "sent_at": None},
                    {"id": None, "body": "three", "sent_at": None},
                ],
            ),
        ],
        "legacy burst callback did not receive raw_parts metadata",
    )


def _run_compile_and_imports() -> None:
    sys.path.insert(0, str(ROOT))
    compiled = compileall.compile_dir(ROOT, quiet=1)
    _check(compiled, "compileall reported failures")
    for module_name in ("main", "instagram.webhook", "burst.handler"):
        importlib.import_module(module_name)


def _start_uvicorn(env: dict[str, str]) -> subprocess.Popen[str]:
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        HOST,
        "--port",
        str(PORT),
        "--app-dir",
        str(ROOT),
    ]
    return subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _terminate(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> None:
    os.environ.update(SMOKE_ENV)
    env_file = ROOT / ".env"
    env_hash_before = _file_hash(env_file)

    _run_compile_and_imports()
    _check_raw_burst_part_normalisation()
    env = _env_with_smoke_values()
    process = _start_uvicorn(env)
    try:
        _wait_for_health()
        cookies = _check_dashboard_login()
        _check_dashboard_settings(cookies)
        _check_static_assets()
        _check_webhook_verification()
        _check_webhook_signatures()
        asyncio.run(_check_burst_grouping())
    finally:
        _terminate(process)

    env_hash_after = _file_hash(env_file)
    _check(env_hash_before == env_hash_after, "smoke test modified .env")
    print("smoke test passed")


if __name__ == "__main__":
    main()
