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
