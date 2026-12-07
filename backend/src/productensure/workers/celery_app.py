"""Celery application configuration and Beat cleanup schedule (Phase 9+)."""

import ssl
from typing import Any

from celery import Celery

from productensure.core.config import Settings, get_settings


def _redis_ssl_options(url: str) -> dict[str, Any] | None:
    if url.strip().lower().startswith("rediss://"):
        return {"ssl_cert_reqs": ssl.CERT_REQUIRED}
    return None


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create configured Celery instance wired to configured Redis broker/backend."""
    cfg = settings or get_settings()
    app = Celery(
        "productensure",
        broker=cfg.celery_broker_url,
        backend=cfg.celery_result_backend,
        include=["productensure.workers.tasks"],
    )

    conf_updates: dict[str, Any] = {
        "task_serializer": "json",
        "accept_content": ["json"],
        "result_serializer": "json",
        "timezone": "UTC",
        "enable_utc": True,
        "broker_connection_retry_on_startup": True,
        "worker_hijack_root_logger": False,
        "task_acks_late": True,
        "task_reject_on_worker_lost": True,
        "beat_schedule": {
            "purge-expired-qr-pdfs-hourly": {
                "task": "productensure.purge_expired_qr_pdfs",
                "schedule": 3600.0,
            },
            "purge-expired-idempotency-hourly": {
                "task": "productensure.purge_expired_idempotency",
                "schedule": 3600.0,
            },
        },
    }

    broker_ssl = _redis_ssl_options(cfg.celery_broker_url)
    if broker_ssl is not None:
        conf_updates["broker_use_ssl"] = broker_ssl

    backend_ssl = _redis_ssl_options(cfg.celery_result_backend)
    if backend_ssl is not None:
        conf_updates["redis_backend_use_ssl"] = backend_ssl

    app.conf.update(**conf_updates)
    return app


celery_app = create_celery_app()
