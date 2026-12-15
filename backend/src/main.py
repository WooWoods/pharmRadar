from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from src.agent import router as agent_router
from src.approvals import router as approvals_router
from src.chat import router as chat_router
from src.config import Environment, settings
from src.database import DbDep, SessionFactory, engine
from src.drugs import router as drugs_router
from src.exceptions import register_exception_handlers
from src.ingestion import router as ingestion_router
from src.ingestion.config import ingestion_settings
from src.intelligence import router as intelligence_router
from src.intelligence.config import translation_settings
from src.intelligence.translator import lazy_translation_queue
from src.portal import api_router as portal_api_router
from src.portal import router as portal_router
from src.security import router as security_router
from src.security.guard import security_guard
from src.security.middleware import AntiScrapeMiddleware
from src.trials import router as trials_router

SHOW_DOCS_IN = {Environment.LOCAL, Environment.STAGING}


@dataclass(slots=True)
class AppState:
    """Typed application state managed by FastAPI lifespan."""

    http_client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[dict[str, Any]]:
    """Initialize shared resources on startup and dispose cleanly on shutdown."""
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    http_client = httpx.AsyncClient(
        timeout=ingestion_settings.HTTP_TIMEOUT_SECONDS,
        headers={"User-Agent": ingestion_settings.USER_AGENT},
    )
    state = AppState(http_client=http_client)
    if translation_settings.is_ready:
        lazy_translation_queue.start(
            session_factory=SessionFactory,
            http_client=http_client,
        )
    try:
        yield {"app_state": state}
    finally:
        await lazy_translation_queue.stop()
        await http_client.aclose()
        await engine.dispose()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app_kwargs: dict[str, Any] = {
        "title": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "lifespan": lifespan,
    }
    if settings.ENVIRONMENT not in SHOW_DOCS_IN:
        app_kwargs["openapi_url"] = None

    application = FastAPI(**app_kwargs)
    register_exception_handlers(application)
    application.add_middleware(AntiScrapeMiddleware, guard=security_guard)

    if settings.cors_origin_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=[
                "Content-Type",
                "Accept",
                "Accept-Language",
                "Authorization",
                "X-Admin-Token",
            ],
        )

    static_dir = Path("static")
    if static_dir.exists():
        application.mount("/static", StaticFiles(directory=static_dir), name="static")

    application.include_router(security_router.public_router)
    application.include_router(security_router.auth_router)
    application.include_router(portal_router.router)
    application.include_router(portal_api_router.router)
    application.include_router(drugs_router.router)
    application.include_router(drugs_router.targets_router)
    application.include_router(trials_router.router)
    application.include_router(approvals_router.router)
    application.include_router(intelligence_router.router)
    application.include_router(chat_router.router)
    application.include_router(agent_router.router)
    application.include_router(ingestion_router.router)
    application.include_router(security_router.router)

    @application.get("/health", tags=["system"], summary="Health check")
    async def health_check(db: DbDep) -> dict[str, str]:
        await db.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "database": "ok",
            "environment": settings.ENVIRONMENT,
        }

    return application


app = create_app()
