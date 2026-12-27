"""Public session-bound NeuralQR optical capture API (Phase 2 baseline).

Endpoints (no auth, rate-limited, short-lived session nonce in CacheBackend):
- POST /api/v1/public/verification-sessions
- POST /api/v1/public/verification-sessions/{session_id}/capture
- GET  /api/v1/public/verification-sessions/{session_id}/result
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.errors import AppError
from productensure.services.cdp_generator import (
    EmbeddingProfile,
    resolve_printer_profile,
    select_cdp_key,
)
from productensure.services.cdp_verifier import (
    MAX_CAPTURE_BYTES,
    OpticalVerdict,
    assess_captured_label,
)
from productensure.services.public_security import extract_client_ip

router = APIRouter(prefix="/public/verification-sessions", tags=["neuralqr-verify"])

SESSION_TTL_SECONDS = 300
RESULT_TTL_SECONDS = 300
CAPTURE_RL_PER_MIN = 30


class CreateCaptureSessionRequest(BaseModel):
    verify_url: str = Field(min_length=8, max_length=256)
    unit_id: uuid.UUID
    embedding_profile: EmbeddingProfile = "A1"
    printer_profile_id: str = Field(default="LASER_600DPI_20MM", max_length=64)


class CaptureSessionResponse(BaseModel):
    session_id: uuid.UUID
    expires_in_seconds: int
    embedding_profile: EmbeddingProfile
    printer_profile_id: str


class CaptureResultResponse(BaseModel):
    session_id: uuid.UUID
    verdict: OpticalVerdict
    reason_code: str
    quality_passed: bool
    quality_reason: str | None = None


def _enforce_capture_rl(cache: CacheBackend, client_ip: str | None) -> None:
    key = f"cdp_cap_rl:{client_ip or 'unknown'}"
    count, ttl = cache.incr_with_ttl(key, ttl_seconds=60)
    if count > CAPTURE_RL_PER_MIN:
        raise AppError("RATE_LIMITED", headers={"Retry-After": str(ttl)})


@router.post("", response_model=CaptureSessionResponse, status_code=201)
def create_capture_session(
    body: CreateCaptureSessionRequest,
    request: Request,
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CaptureSessionResponse:
    """Create a short-lived single-use optical capture verification session."""
    _enforce_capture_rl(cache, extract_client_ip(request))
    resolve_printer_profile(body.printer_profile_id)

    cdp_key_version: int | None = None
    if body.embedding_profile in ("A1", "A2"):
        try:
            cdp_key_version = select_cdp_key(settings).cv
        except RuntimeError as exc:
            raise AppError(
                "VALIDATION_FAILED",
                detail=f"{exc}. Optical capture requires an ACTIVE CDP key.",
            ) from exc

    session_id = uuid.uuid4()
    payload = {
        "verify_url": body.verify_url,
        "unit_id": str(body.unit_id),
        "embedding_profile": body.embedding_profile,
        "printer_profile_id": body.printer_profile_id,
        "cdp_key_version": cdp_key_version,
    }
    cache.set(
        f"cdp_sess:{session_id}",
        json.dumps(payload),
        ttl_seconds=SESSION_TTL_SECONDS,
    )
    return CaptureSessionResponse(
        session_id=session_id,
        expires_in_seconds=SESSION_TTL_SECONDS,
        embedding_profile=body.embedding_profile,
        printer_profile_id=body.printer_profile_id,
    )


@router.post("/{session_id}/capture", response_model=CaptureResultResponse)
async def upload_capture(
    session_id: uuid.UUID,
    request: Request,
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CaptureResultResponse:
    """Consume the session nonce atomically, analyze the raw image body, and return verdict."""
    _enforce_capture_rl(cache, extract_client_ip(request))

    raw_session = cache.get_and_delete(f"cdp_sess:{session_id}")
    if raw_session is None:
        raise AppError("NOT_FOUND", detail="Verification session expired or already used.")

    content_len = request.headers.get("content-length")
    if content_len is not None and content_len.isdigit() and int(content_len) > MAX_CAPTURE_BYTES:
        raise AppError("VALIDATION_FAILED", detail="Capture image exceeds 5 MB limit.")

    raw_bytes = await request.body()
    if len(raw_bytes) > MAX_CAPTURE_BYTES:
        raise AppError("VALIDATION_FAILED", detail="Capture image exceeds 5 MB limit.")

    sess = json.loads(raw_session)

    emb_profile: EmbeddingProfile = sess["embedding_profile"]
    cdp_secret = ""
    cdp_kv = 1
    if emb_profile in ("A1", "A2"):
        cdp_key = select_cdp_key(settings, key_version=sess["cdp_key_version"])
        cdp_secret = cdp_key.secret
        cdp_kv = cdp_key.cv

    assessment = assess_captured_label(
        capture_bytes=raw_bytes,
        verify_url=str(sess["verify_url"]),
        unit_id=str(sess["unit_id"]),
        embedding_profile=emb_profile,
        printer_profile_id=str(sess["printer_profile_id"]),
        cdp_secret=cdp_secret,
        key_version=cdp_kv,
    )
    result = CaptureResultResponse(
        session_id=session_id,
        verdict=assessment.verdict,
        reason_code=assessment.reason_code,
        quality_passed=assessment.quality.passed,
        quality_reason=assessment.quality.reason_code,
    )
    cache.set(
        f"cdp_res:{session_id}",
        result.model_dump_json(),
        ttl_seconds=RESULT_TTL_SECONDS,
    )
    return result


@router.get("/{session_id}/result", response_model=CaptureResultResponse)
def get_capture_result(
    session_id: uuid.UUID,
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
) -> CaptureResultResponse:
    """Fetch a previously computed optical verification result while within TTL."""
    raw = cache.get(f"cdp_res:{session_id}")
    if raw is None:
        raise AppError("NOT_FOUND", detail="Verification result not found or expired.")
    return CaptureResultResponse.model_validate_json(raw)
