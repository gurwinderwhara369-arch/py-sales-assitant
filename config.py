import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, field_validator


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


TRUE_VALUES = {"1", "true", "yes", "y", "on"}


def _env(name: str, default: str | None = None, *, required: bool = True) -> str | None:
    value = os.getenv(name, default)
    if value is None or value == "":
        if required:
            raise ValueError(f"Missing required environment variable: {name}")
        return None
    return value


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in TRUE_VALUES


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return int(value)


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return float(value)


class SupabaseSettings(BaseModel):
    url: str
    service_role_key: str


class InstagramSettings(BaseModel):
    verify_token: str
    page_access_token: str
    app_secret: str
    app_id: str | None = None
    page_id: str | None = None
    business_account_id: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_redirect_uri: str | None = None
    oauth_scope: str | None = None
    user_id: str | None = None
    username: str | None = None
    token_type: str | None = None
    token_expires_at: str | None = None
    oauth_access_token: str | None = None


class DashboardSettings(BaseModel):
    username: str | None
    password: str | None


class AISettings(BaseModel):
    google_api_key: str
    model: str
    max_output_tokens: int
    temperature: float


class AppSettings(BaseModel):
    app_name: str
    app_env: str
    debug: bool
    base_url: str
    webhook_path: str
    webhook_verify_token: str
    burst_wait_seconds: float
    burst_max_messages: int
    typing_delay_min_seconds: float
    typing_delay_max_seconds: float

    supabase: SupabaseSettings
    instagram: InstagramSettings
    ai: AISettings
    dashboard: DashboardSettings

    @field_validator("base_url")
    @classmethod
    def strip_base_url_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("webhook_path")
    @classmethod
    def validate_webhook_path(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("webhook_path must start with '/'")

        stripped = value.rstrip("/")
        if not stripped:
            raise ValueError("webhook_path must not be only '/'")
        return stripped

    @property
    def webhook_url(self) -> str:
        return f"{self.base_url}{self.webhook_path}"


@lru_cache
def get_settings() -> AppSettings:
    instagram_verify_token = _env("INSTAGRAM_VERIFY_TOKEN", required=False)
    webhook_verify_token = _env("WEBHOOK_VERIFY_TOKEN", required=False)
    effective_verify_token = instagram_verify_token or webhook_verify_token
    if effective_verify_token is None:
        raise ValueError("Missing required environment variable: INSTAGRAM_VERIFY_TOKEN or WEBHOOK_VERIFY_TOKEN")

    base_url = _env("BASE_URL", "http://localhost:8000")
    app_id = _env("META_APP_ID", required=False)
    app_secret = _env("INSTAGRAM_APP_SECRET")
    return AppSettings(
        app_name="Instagram Cold DM AI Assistant",
        app_env=_env("APP_ENV", "development"),
        debug=_env_bool("DEBUG", False),
        base_url=base_url,
        webhook_path=_env("WEBHOOK_PATH", "/instagram/webhook"),
        webhook_verify_token=effective_verify_token,
        burst_wait_seconds=_env_float("BURST_WAIT_SECONDS", 4.0),
        burst_max_messages=_env_int("BURST_MAX_MESSAGES", 20),
        typing_delay_min_seconds=_env_float("TYPING_DELAY_MIN_SECONDS", 3.0),
        typing_delay_max_seconds=_env_float("TYPING_DELAY_MAX_SECONDS", 30.0),
        supabase=SupabaseSettings(
            url=_env("SUPABASE_URL"),
            service_role_key=_env("SUPABASE_SERVICE_ROLE_KEY"),
        ),
        instagram=InstagramSettings(
            verify_token=effective_verify_token,
            page_access_token=_env("INSTAGRAM_PAGE_ACCESS_TOKEN"),
            app_secret=app_secret,
            app_id=app_id,
            page_id=_env("INSTAGRAM_PAGE_ID", required=False),
            business_account_id=_env("INSTAGRAM_BUSINESS_ACCOUNT_ID", required=False),
            oauth_client_id=_env("INSTAGRAM_OAUTH_CLIENT_ID", required=False) or app_id,
            oauth_client_secret=_env("INSTAGRAM_OAUTH_CLIENT_SECRET", required=False) or app_secret,
            oauth_redirect_uri=_env("INSTAGRAM_OAUTH_REDIRECT_URI", required=False) or f"{base_url}/instagram/oauth/callback",
            oauth_scope=_env("INSTAGRAM_OAUTH_SCOPE", "user_profile", required=False),
            user_id=_env("INSTAGRAM_USER_ID", required=False),
            username=_env("INSTAGRAM_USERNAME", required=False),
            token_type=_env("INSTAGRAM_TOKEN_TYPE", required=False),
            token_expires_at=_env("INSTAGRAM_TOKEN_EXPIRES_AT", required=False),
            oauth_access_token=_env("INSTAGRAM_OAUTH_ACCESS_TOKEN", required=False),
        ),
        ai=AISettings(
            google_api_key=_env("GOOGLE_API_KEY"),
            model=_env("GOOGLE_AI_MODEL", "gemma-4-31b"),
            max_output_tokens=_env_int("AI_MAX_OUTPUT_TOKENS", 1024),
            temperature=_env_float("AI_TEMPERATURE", 0.8),
        ),
        dashboard=DashboardSettings(
            username=_env("DASHBOARD_USERNAME", required=False),
            password=_env("DASHBOARD_PASSWORD", required=False),
        ),
    )
