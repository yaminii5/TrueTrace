"""Public Verify Origin HTML SSR routes, Customer PWA app shell, /report, and /privacy."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.security import hash_ip_prefix
from productensure.services.public_security import (
    PE_DEVICE_COOKIE,
    attach_device_cookie,
    extract_client_ip,
    mint_device_cookie_value,
    parse_and_hash_device_cookie,
)
from productensure.services.verify import prepare_verify_page

VERIFY_DIR = Path(__file__).resolve().parents[1] / "verify"
VERIFY_STATIC_DIR = VERIFY_DIR / "static"
TEMPLATES = Jinja2Templates(directory=str(VERIFY_DIR / "templates"))

VERIFY_CSP = (
    "default-src 'self'; img-src 'self' blob:; script-src 'self'; object-src 'none'; frame-ancestors 'none'"
)

router = APIRouter(tags=["public-verify-html"])


def _apply_verify_headers(response: Response, *, no_store: bool = True) -> None:
    response.headers["Content-Security-Policy"] = VERIFY_CSP
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if no_store:
        response.headers["Cache-Control"] = "no-store, private"


@router.get("/")
def verify_root_redirect() -> RedirectResponse:
    """Redirect bare Verify Origin `/` cleanly to the Customer QR Scanner PWA `/app/`."""
    return RedirectResponse(url="/app/", status_code=307)


@router.head("/v/{path:path}")
def verify_head_route(path: str) -> Response:
    """Return security headers only without cookies, nonces, or DB/Redis writes (§10.2)."""
    del path
    resp = Response(status_code=200)
    _apply_verify_headers(resp)
    return resp


@router.get("/v/{path:path}", response_class=HTMLResponse)
def verify_page_route(
    path: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
    pe_device: Annotated[str | None, Cookie(alias=PE_DEVICE_COOKIE)] = None,
) -> Response:
    """Server-render zero-JS customer verification result page always returning 200 (§10.1)."""
    ctx = prepare_verify_page(
        db,
        settings=settings,
        cache=cache,
        raw_path=path,
        client_ip=extract_client_ip(request),
        raw_device_cookie=pe_device,
    )
    resp = TEMPLATES.TemplateResponse(
        request=request,
        name="verify_result.html",
        context={
            "outcome": ctx.outcome,
            "nonce": ctx.nonce,
            "prefill_code": ctx.prefill_code,
        },
        status_code=200,
    )
    _apply_verify_headers(resp)
    if ctx.new_device_cookie is not None:
        attach_device_cookie(resp, settings, ctx.new_device_cookie)
    return resp


@router.get("/p/{path:path}", response_class=HTMLResponse)
def package_qr_notice_route(path: str, request: Request) -> Response:
    """Explain B2B logistics packaging QRs cleanly when opened in a consumer browser."""
    del path
    resp = TEMPLATES.TemplateResponse(
        request=request,
        name="package_notice.html",
        context={},
        status_code=200,
    )
    _apply_verify_headers(resp, no_store=False)
    return resp


@router.get("/report", response_class=HTMLResponse)
def public_report_page(
    request: Request,
    code: Annotated[str | None, Query(max_length=200)] = None,
) -> Response:
    """Render public OTP fraud-report submission page (§7 & FRONTEND §B.3)."""
    resp = TEMPLATES.TemplateResponse(
        request=request,
        name="report.html",
        context={"prefill_code": (code or "").strip()},
        status_code=200,
    )
    _apply_verify_headers(resp)
    return resp


@router.get("/privacy", response_class=HTMLResponse)
def public_privacy_page(request: Request) -> Response:
    """Render public privacy notice & GeoLite2 CC BY-SA 4.0 attribution."""
    resp = TEMPLATES.TemplateResponse(
        request=request,
        name="privacy.html",
        context={},
        status_code=200,
    )
    _apply_verify_headers(resp, no_store=False)
    return resp


@router.get("/app")
def pwa_redirect() -> RedirectResponse:
    """Redirect bare `/app` path cleanly to `/app/` for service-worker scope parity."""
    return RedirectResponse(url="/app/", status_code=307)


@router.head("/app/")
def pwa_shell_head() -> Response:
    """Support HEAD health/PWA checks cleanly without minting cookies."""
    resp = Response(status_code=200, media_type="text/html; charset=utf-8")
    _apply_verify_headers(resp, no_store=False)
    return resp


@router.get("/app/", response_class=HTMLResponse)
def pwa_shell_page(
    request: Request,
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
    pe_device: Annotated[str | None, Cookie(alias=PE_DEVICE_COOKIE)] = None,
) -> Response:
    """Serve Customer PWA scanner shell & issue `pe_device` cookie when missing under limits."""
    resp = TEMPLATES.TemplateResponse(
        request=request,
        name="pwa_app.html",
        context={},
        status_code=200,
    )
    _apply_verify_headers(resp, no_store=False)
    if parse_and_hash_device_cookie(settings, pe_device) is None:
        ip_pfx_hash = hash_ip_prefix(settings, extract_client_ip(request))
        count, _ = cache.incr_with_ttl(f"verify:new_cookie:{ip_pfx_hash}", ttl_seconds=60)
        if count <= settings.verify_new_cookie_prefix_per_min:
            new_cookie, _ = mint_device_cookie_value(settings)
            attach_device_cookie(resp, settings, new_cookie)
    return resp


@router.head("/app/manifest.webmanifest")
def pwa_manifest_head() -> Response:
    """Support HEAD requests for PWA manifest cleanly."""
    return Response(status_code=200, media_type="application/manifest+json")


@router.get("/app/manifest.webmanifest")
def pwa_manifest_route() -> FileResponse:
    """Serve PWA web app manifest from Verify Origin."""
    return FileResponse(
        VERIFY_STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


@router.head("/app/sw.js")
def pwa_service_worker_head() -> Response:
    """Support HEAD requests for PWA service worker cleanly."""
    return Response(
        status_code=200,
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/app/",
            "Cache-Control": "no-cache",
        },
    )


@router.get("/app/sw.js")
def pwa_service_worker_route() -> FileResponse:
    """Serve PWA Service Worker scoped cleanly to `/app/` without caching verification APIs."""
    return FileResponse(
        VERIFY_STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/app/",
            "Cache-Control": "no-cache",
        },
    )
