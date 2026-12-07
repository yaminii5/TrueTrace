"""FastAPI application factory and entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from productensure import __version__
from productensure.api.ops import router as ops_router
from productensure.api.public_html import VERIFY_STATIC_DIR
from productensure.api.public_html import router as public_html_router
from productensure.api.storage import router as local_storage_router
from productensure.api.v1 import v1_router
from productensure.core.config import get_settings
from productensure.core.errors import register_exception_handlers
from productensure.core.logging import configure_logging


def create_app() -> FastAPI:
    """Construct configured ProductEnsure FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        docs_url="/docs" if settings.environment in ("dev", "test") else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.environment in ("dev", "test") else None,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_b2b_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=[
            "Location",
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
        ],
    )

    register_exception_handlers(application)
    if VERIFY_STATIC_DIR.exists():
        application.mount(
            "/static/verify",
            StaticFiles(directory=str(VERIFY_STATIC_DIR)),
            name="verify-static",
        )
    application.include_router(public_html_router)
    application.include_router(ops_router)
    application.include_router(v1_router)
    if settings.storage_backend == "local":
        application.include_router(local_storage_router)
    return application


app = create_app()
