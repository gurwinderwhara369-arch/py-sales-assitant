from functools import lru_cache
from typing import Any

from supabase import Client, create_client

from config import get_settings


@lru_cache(maxsize=1)
def get_client() -> Client:
    settings = get_settings()
    return create_client(settings.supabase.url, settings.supabase.service_role_key)


def table(name: str):
    return get_client().table(name)


def response_data(result: Any) -> Any:
    return getattr(result, "data", None)
