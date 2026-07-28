from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api import router as api_router
from bot.db.engine import close_db_engine, get_sessionmaker, init_db_engine
from bot.db.redis_client import close_redis_client, get_redis_client, init_redis_client
from bot.db.reference_cache import load_reference_cache
from bot.settings import settings


logger = logging.getLogger("flymate.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db_engine()
    init_redis_client()
    try:
        await load_reference_cache(get_sessionmaker(), get_redis_client())
    except Exception:
        logger.exception("Reference cache refresh failed; API will continue")
    yield
    await close_redis_client()
    await close_db_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="FlyMate API",
        version="2.0.0",
        docs_url="/api/docs" if settings.DEBUG else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.FRONTEND_ORIGIN],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Telegram-Init-Data",
            "X-Debug-Telegram-User",
        ],
    )
    app.include_router(api_router)

    @app.get("/api/healthz")
    async def healthcheck() -> JSONResponse:
        checks = {"database": False, "redis": False}
        try:
            async with get_sessionmaker()() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = True
        except Exception:
            logger.exception("Database healthcheck failed")
        try:
            checks["redis"] = bool(await get_redis_client().ping())
        except Exception:
            logger.exception("Redis healthcheck failed")
        healthy = all(checks.values())
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={"status": "ok" if healthy else "degraded", "checks": checks},
        )

    frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
    else:

        @app.get("/")
        async def development_root() -> dict[str, str]:
            return {"service": "FlyMate API", "frontend": "not built"}

    return app


app = create_app()
