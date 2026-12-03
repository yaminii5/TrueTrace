"""Phase 0 baseline package import smoke test."""

import productensure


def test_package_metadata() -> None:
    """Verify the productensure src package imports cleanly."""
    assert productensure.__version__ == "0.1.0"
