"""Swappable PDF object storage providers (LocalDisk for dev/CI, S3/MinIO/R2 for Phase 9+)."""

import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from productensure.core.config import Settings, get_settings
from productensure.core.security import constant_time_equals, hmac_sha256_hex

MAX_PRESIGNED_TTL_SECONDS = 300


class StorageProvider(Protocol):
    """Minimal object storage contract decoupling QR PDF jobs from S3/local filesystem."""

    def put_pdf(self, key: str, data: bytes) -> None:
        """Persist generated PDF bytes under `key`."""
        ...

    def get_pdf_bytes(self, key: str) -> bytes | None:
        """Return stored PDF bytes for `key`, or `None` if absent."""
        ...

    def delete_pdf(self, key: str) -> None:
        """Delete PDF object cleanly (idempotent if already removed)."""
        ...

    def exists(self, key: str) -> bool:
        """Return True iff `key` currently exists in object storage."""
        ...

    def create_presigned_download_url(self, key: str, ttl_seconds: int = 300) -> str:
        """Mint a short-lived signed download URL valid at most 5 minutes."""
        ...


def clamp_presigned_ttl(ttl_seconds: int) -> int:
    """Enforce PRD §4.6 / api-spec §5.3 max 5-minute presigned download TTL."""
    return max(1, min(ttl_seconds, MAX_PRESIGNED_TTL_SECONDS))


def sign_local_storage_path(settings: Settings, key: str, expires_unix: int) -> str:
    """Generate HMAC-SHA256 signature for local disk PDF download URLs."""
    return hmac_sha256_hex(settings, "pdf_storage", f"pdf_dl|{key}|{expires_unix}")


def verify_local_storage_signature(
    settings: Settings, *, key: str, expires_unix: int, sig: str
) -> bool:
    """Verify signed local PDF query signature using constant-time comparison."""
    expected = sign_local_storage_path(settings, key, expires_unix)
    return constant_time_equals(expected, sig)


class LocalDiskStorageProvider:
    """Local filesystem PDF store writing atomically into `LOCAL_STORAGE_DIR`."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._root = settings.resolved_local_storage_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        clean = key.strip().lstrip("/")
        if not clean or ".." in Path(clean).parts:
            raise ValueError(f"Unsafe storage key: {key!r}")
        target = (self._root / clean).resolve()
        if not target.is_relative_to(self._root):
            raise ValueError(f"Storage key escapes root directory: {key!r}")
        return target

    def put_pdf(self, key: str, data: bytes) -> None:
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_suffix(".pdf.tmp")
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target)

    def get_pdf_bytes(self, key: str) -> bytes | None:
        try:
            target = self._safe_path(key)
        except ValueError:
            return None
        if not target.is_file():
            return None
        return target.read_bytes()

    def delete_pdf(self, key: str) -> None:
        try:
            target = self._safe_path(key)
        except ValueError:
            return
        if target.exists():
            target.unlink()

    def exists(self, key: str) -> bool:
        try:
            return self._safe_path(key).is_file()
        except ValueError:
            return False

    def create_presigned_download_url(self, key: str, ttl_seconds: int = 300) -> str:
        ttl = clamp_presigned_ttl(ttl_seconds)
        expires = int(time.time()) + ttl
        sig = sign_local_storage_path(self._settings, key, expires)
        encoded_key = quote(key.lstrip("/"), safe="/")
        return f"/api/v1/storage/local/{encoded_key}?expires={expires}&sig={sig}"


class S3StorageProvider:
    """S3-compatible object storage adapter for Backblaze B2, MinIO, Cloudflare R2, and AWS S3."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # Force SigV4, path-style addressing, and deferred checksums so botocore >=1.36
        # works cleanly with Backblaze B2, Cloudflare R2, and MinIO presigned URLs.
        boto_cfg = BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region or None,
            aws_access_key_id=settings.s3_access_key_id or None,
            aws_secret_access_key=settings.s3_secret_access_key or None,
            config=boto_cfg,
        )

    def put_pdf(self, key: str, data: bytes) -> None:
        self._client.put_object(
            Bucket=self._settings.s3_bucket,
            Key=key,
            Body=data,
            ContentType="application/pdf",
        )

    def get_pdf_bytes(self, key: str) -> bytes | None:
        try:
            resp = self._client.get_object(Bucket=self._settings.s3_bucket, Key=key)
            body: bytes = resp["Body"].read()
            return body
        except ClientError:
            return None

    def delete_pdf(self, key: str) -> None:
        self._client.delete_object(Bucket=self._settings.s3_bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._settings.s3_bucket, Key=key)
            return True
        except ClientError:
            return False

    def create_presigned_download_url(self, key: str, ttl_seconds: int = 300) -> str:
        ttl = clamp_presigned_ttl(ttl_seconds)
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._settings.s3_bucket, "Key": key},
            ExpiresIn=ttl,
        )
        return url


@lru_cache(maxsize=1)
def _cached_local_provider(root_dir: str, jwt_secret: str) -> LocalDiskStorageProvider:
    del root_dir, jwt_secret
    return LocalDiskStorageProvider(get_settings())


@lru_cache(maxsize=2)
def _cached_s3_provider(
    endpoint_url: str,
    bucket: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
) -> S3StorageProvider:
    del endpoint_url, bucket, region, access_key_id, secret_access_key
    return S3StorageProvider(get_settings())


def get_storage_provider() -> StorageProvider:
    """Return configured StorageProvider matching STORAGE_BACKEND setting."""
    settings = get_settings()
    if settings.storage_backend == "s3":
        return _cached_s3_provider(
            settings.s3_endpoint_url,
            settings.s3_bucket,
            settings.s3_region,
            settings.s3_access_key_id,
            settings.s3_secret_access_key,
        )
    return _cached_local_provider(str(settings.resolved_local_storage_dir), settings.jwt_secret)
