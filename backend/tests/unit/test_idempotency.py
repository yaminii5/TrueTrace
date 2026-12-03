"""Unit tests for idempotency hashing, UUID validation, and RFC 9457 error formatting."""

import uuid

import pytest
from fastapi.testclient import TestClient

from productensure.core.errors import ERROR_CATALOG, AppError
from productensure.main import create_app
from productensure.services.idempotency import compute_request_hash, parse_idempotency_key


def test_parse_idempotency_key_accepts_uuid_v4_only() -> None:
    key = uuid.uuid4()
    assert parse_idempotency_key(str(key)) == key
    assert parse_idempotency_key(f"  {str(key).upper()}  ") == key

    with pytest.raises(AppError) as missing_exc:
        parse_idempotency_key(None)
    assert missing_exc.value.code == "IDEMPOTENCY_KEY_MISSING"

    with pytest.raises(AppError) as blank_exc:
        parse_idempotency_key("   ")
    assert blank_exc.value.code == "IDEMPOTENCY_KEY_MISSING"

    with pytest.raises(AppError) as v1_exc:
        parse_idempotency_key(str(uuid.uuid1()))
    assert v1_exc.value.code == "VALIDATION_FAILED"


def test_compute_request_hash_uses_rfc8785_canonicalization() -> None:
    h1 = compute_request_hash(
        method="post",
        route_template="/api/v1/products",
        path_params={},
        query_items=[("b", "2"), ("a", "first"), ("a", "second")],
        body_bytes=b'{"sku":"ABC","mrp":120.0,"nested":{"y":1,"x":2}}',
    )
    h2 = compute_request_hash(
        method="POST",
        route_template="/api/v1/products",
        path_params={},
        query_items=[("a", "first"), ("a", "second"), ("b", "2")],
        body_bytes=b'{"nested": {"x": 2, "y": 1}, "mrp": 120, "sku": "ABC"}',
    )
    assert h1 == h2

    # Repeated query parameter order change must change the fingerprint
    h3 = compute_request_hash(
        method="POST",
        route_template="/api/v1/products",
        path_params={},
        query_items=[("a", "second"), ("a", "first"), ("b", "2")],
        body_bytes=b'{"nested": {"x": 2, "y": 1}, "mrp": 120, "sku": "ABC"}',
    )
    assert h1 != h3


def test_healthz_and_error_catalog_coverage() -> None:
    client = TestClient(create_app())
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    not_found = client.get("/api/v1/nonexistent")
    assert not_found.status_code == 404
    assert not_found.headers["content-type"] == "application/problem+json"
    body = not_found.json()
    assert body["code"] == "NOT_FOUND"
    assert len(ERROR_CATALOG) == 58
