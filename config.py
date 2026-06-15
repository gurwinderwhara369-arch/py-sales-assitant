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

    @field_validator("base_url", "webhook_path")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def webhook_url(self) -> str:
        return f"{self.base_url}{self.webhook_path}"


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings(
        app_name="Instagram Cold DM AI Assistant",
        app_env=_env("APP_ENV", "development"),
        debug=_env_bool("DEBUG", False),
        base_url=_env("BASE_URL", "http://localhost:8000"),
        webhook_path=_env("WEBHOOK_PATH", "/instagram/webhook"),
        webhook_verify_token=_env("WEBHOOK_VERIFY_TOKEN"),
        burst_wait_seconds=_env_float("BURST_WAIT_SECONDS", 4.0),
        burst_max_messages=_env_int("BURST_MAX_MESSAGES", 20),
        typing_delay_min_seconds=_env_float("TYPING_DELAY_MIN_SECONDS", 3.0),
        typing_delay_max_seconds=_env_float("TYPING_DELAY_MAX_SECONDS", 30.0),
        supabase=SupabaseSettings(
            url=_env("SUPABASE_URL"),
            service_role_key=_env("SUPABASE_SERVICE_ROLE_KEY"),
        ),
        instagram=InstagramSettings(
            verify_token=_env("INSTAGRAM_VERIFY_TOKEN"),
            page_access_token=_env("INSTAGRAM_PAGE_ACCESS_TOKEN"),
            app_secret=_env("INSTAGRAM_APP_SECRET"),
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
