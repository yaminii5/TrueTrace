"""Unit tests for Celery app configuration, Beat schedules, and CeleryJobRunner."""

from __future__ import annotations

import ssl
import uuid
from unittest.mock import MagicMock

import pytest
from fastapi import BackgroundTasks

from productensure.core.config import Settings, get_settings
from productensure.core.jobs import BackgroundTaskJobRunner, CeleryJobRunner, get_job_runner
from productensure.services.qr_jobs import run_qr_generation_job
from productensure.workers import tasks
from productensure.workers.celery_app import create_celery_app


def test_get_job_runner_switches_between_background_and_celery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify JOB_RUNNER selects BackgroundTaskJobRunner or CeleryJobRunner cleanly."""
    get_settings.cache_clear()
    bg = BackgroundTasks()

    monkeypatch.setenv("JOB_RUNNER", "background")
    get_settings.cache_clear()
    assert isinstance(get_job_runner(bg), BackgroundTaskJobRunner)

    monkeypatch.setenv("JOB_RUNNER", "celery")
    get_settings.cache_clear()
    assert isinstance(get_job_runner(bg), CeleryJobRunner)

    get_settings.cache_clear()


def test_celery_job_runner_dispatches_qr_job_with_string_uuid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify CeleryJobRunner converts UUID to str and rejects unknown callables."""
    delay_mock = MagicMock()
    monkeypatch.setattr(tasks.generate_qr_job_task, "delay", delay_mock)

    runner = CeleryJobRunner()
    job_id = uuid.uuid4()
    runner.enqueue(run_qr_generation_job, job_id)
    delay_mock.assert_called_once_with(str(job_id))

    def _unknown() -> None:
        return None

    with pytest.raises(ValueError, match="Unsupported Celery task"):
        runner.enqueue(_unknown)


def test_create_celery_app_configures_json_beat_and_rediss_ssl() -> None:
    """Verify Celery config enforces JSON, UTC, Beat cleanup schedules, and rediss SSL."""
    base = get_settings()
    tls_settings = Settings.model_validate(
        {
            **base.model_dump(),
            "celery_broker_url": "rediss://user:pass@redis.example.com:6380/0",
            "celery_result_backend": "rediss://user:pass@redis.example.com:6380/0",
        }
    )
    app = create_celery_app(tls_settings)
    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert app.conf.timezone == "UTC"
    assert app.conf.task_acks_late is True
    assert "purge-expired-qr-pdfs-hourly" in app.conf.beat_schedule
    assert "purge-expired-idempotency-hourly" in app.conf.beat_schedule
    assert app.conf.broker_use_ssl == {"ssl_cert_reqs": ssl.CERT_REQUIRED}
    assert app.conf.redis_backend_use_ssl == {"ssl_cert_reqs": ssl.CERT_REQUIRED}


def test_celery_task_wrappers_delegate_to_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Celery task wrappers convert UUID strings and commit cleanup sessions."""
    called_jobs: list[tuple[uuid.UUID, int]] = []

    def _fake_run(jid: uuid.UUID, *, chunk_size: int = 500) -> None:
        called_jobs.append((jid, chunk_size))

    monkeypatch.setattr(tasks, "run_qr_generation_job", _fake_run)

    uid = uuid.uuid4()
    tasks.generate_qr_job_task(str(uid), chunk_size=250)
    assert called_jobs == [(uid, 250)]

    fake_db = MagicMock()
    cm = MagicMock()
    cm.__enter__.return_value = fake_db
    cm.__exit__.return_value = None
    monkeypatch.setattr(tasks, "get_session_factory", lambda: (lambda: cm))
    monkeypatch.setattr(tasks, "get_storage_provider", lambda: MagicMock())
    monkeypatch.setattr(tasks, "purge_expired_qr_pdfs", lambda db, storage: 3)
    monkeypatch.setattr(tasks, "purge_expired_idempotency_records", lambda db: 7)

    assert tasks.purge_expired_qr_pdfs_task() == 3
    assert tasks.purge_expired_idempotency_task() == 7
    assert fake_db.commit.call_count == 2
