"""Signed local-disk PDF download endpoint used when STORAGE_BACKEND=local (Phases 4–8)."""

import time
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from productensure.core.config import Settings, get_settings
from productensure.core.errors import AppError
from productensure.services.storage import (
    StorageProvider,
    get_storage_provider,
    verify_local_storage_signature,
)

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])


@router.get("/local/{file_key:path}")
def download_local_signed_pdf(
    file_key: str,
    expires: Annotated[int, Query()],
    sig: Annotated[str, Query()],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[StorageProvider, Depends(get_storage_provider)],
) -> Response:
    """Serve HMAC-signed local PDF within <= 5-minute TTL cleanly."""
    if not verify_local_storage_signature(settings, key=file_key, expires_unix=expires, sig=sig):
        raise AppError("TOKEN_INVALID", detail="Invalid storage signature.")
    if int(time.time()) > expires:
        raise AppError("PDF_EXPIRED", detail="Signed download link has expired.")

    data = storage.get_pdf_bytes(file_key)
    if data is None:
        raise AppError("PDF_EXPIRED")

    filename = file_key.rsplit("/", 1)[-1] or "qr-labels.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store, private",
        },
    )
