"""Internal network-only health, readiness, and Prometheus metrics endpoints (api-spec §11)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.database import get_db

router = APIRouter(tags=["ops"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe performing zero external dependency checks."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
) -> JSONResponse:
    """Readiness probe verifying Postgres and cache connectivity."""
    db_ok = False
    redis_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    try:
        redis_ok = cache.ping()
    except Exception:
        redis_ok = False

    payload = {
        "db": "ok" if db_ok else "error",
        "redis": "ok" if redis_ok else "error",
    }
    status_code = 200 if (db_ok and redis_ok) else 503
    return JSONResponse(status_code=status_code, content=payload)


@router.get("/metrics")
def metrics() -> Response:
    """Prometheus scrape endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
