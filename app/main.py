"""Coincide web app. Run: uvicorn app.main:app --reload --port 8000"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import router
from app import security
from app.db import check_volume, init_db

STATIC = Path(__file__).resolve().parent / "static"
INDEX = STATIC / "index.html"


def load_dotenv() -> None:
    path = Path(".env")
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def create_app() -> FastAPI:
    load_dotenv()
    check_volume()
    security.check_secret()
    security.warn_if_open()
    init_db()
    app = FastAPI(title="Coincide", version="0.1.0")
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def page():
        return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(
            STATIC / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/sw.js")
    def service_worker():
        # Served from the root so its scope covers the whole app. Never cached by the HTTP cache.
        return FileResponse(
            STATIC / "sw.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/apple-touch-icon.png")
    def apple_touch_icon():
        return FileResponse(STATIC / "icons" / "apple-touch-icon.png", media_type="image/png")

    @app.get("/")
    def home_page():
        return page()

    @app.get("/t/{share_token}")
    @app.get("/t/{share_token}/matches")
    def trip_page(share_token: str):
        return page()

    return app


app = create_app()
