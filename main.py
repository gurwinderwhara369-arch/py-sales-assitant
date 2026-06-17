from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
from dashboard import auth_router as dashboard_auth_router
from dashboard import instagram_oauth_router as dashboard_instagram_oauth_router
from dashboard import router as dashboard_router
from instagram import router as instagram_router


app = FastAPI(title=config.get_settings().app_name)

app.mount(
    "/static",
    StaticFiles(directory=config.BASE_DIR / "dashboard" / "static"),
    name="static",
)
app.include_router(dashboard_auth_router)
app.include_router(dashboard_router)
app.include_router(dashboard_instagram_oauth_router)
app.include_router(instagram_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
