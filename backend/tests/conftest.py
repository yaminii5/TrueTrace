"""Test-wide adapter isolation so pytest never mutates live cloud Redis or S3 buckets."""

from __future__ import annotations

from collections.abc import Generator

import pytest

from productensure.core.cache import reset_cache_backend
from productensure.core.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_dev_cloud_adapters(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Default tests to memory/local/background/console unless explicitly overridden."""
    monkeypatch.setenv("CACHE_BACKEND", "memory")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("JOB_RUNNER", "background")
    monkeypatch.setenv("SMS_PROVIDER", "console")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    get_settings.cache_clear()
    reset_cache_backend()
    yield
    get_settings.cache_clear()
    reset_cache_backend()
