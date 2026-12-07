"""Phase 0 baseline package and shared schema tests."""

import pytest
from pydantic import ValidationError

import productensure
from productensure.core.config import get_settings
from productensure.schemas.auth import PasswordLoginRequest


def test_package_metadata() -> None:
    """Verify the productensure src package imports cleanly."""
    assert productensure.__version__ == "0.1.0"


def test_normalized_email_permits_local_only_in_dev_and_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `.local` demo domains work in dev/test while still enforcing RFC syntax."""
    get_settings.cache_clear()
    req = PasswordLoginRequest(email="  Admin@ProductEnsure.LOCAL ", password="StrongPassword#2026")
    assert req.email == "admin@productensure.local"

    with pytest.raises(ValidationError):
        PasswordLoginRequest(email="bad@.local", password="StrongPassword#2026")

    monkeypatch.setenv("ENVIRONMENT", "prod")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError):
            PasswordLoginRequest(email="admin@productensure.local", password="StrongPassword#2026")
    finally:
        get_settings.cache_clear()


def test_s3_storage_provider_uses_sigv4_path_style_and_deferred_checksums(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify S3StorageProvider works cleanly with Backblaze B2, R2, and MinIO presigned URLs."""
    from productensure.services.storage import (
        S3StorageProvider,
        _cached_s3_provider,
        get_storage_provider,
    )

    get_settings.cache_clear()
    _cached_s3_provider.cache_clear()
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://s3.us-east-005.backblazeb2.com")
    monkeypatch.setenv("S3_BUCKET", "productensure-pdfs")
    monkeypatch.setenv("S3_REGION", "us-east-005")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "test-key-id")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "test-secret-key")
    try:
        provider = get_storage_provider()
        assert isinstance(provider, S3StorageProvider)
        cfg = provider._client._client_config
        assert cfg.signature_version == "s3v4"
        assert cfg.s3 == {"addressing_style": "path"}
        assert cfg.request_checksum_calculation == "when_required"
        assert cfg.response_checksum_validation == "when_required"
    finally:
        _cached_s3_provider.cache_clear()
        get_settings.cache_clear()
