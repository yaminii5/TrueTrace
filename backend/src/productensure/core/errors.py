"""RFC 9457 Problem Details error catalog and FastAPI exception handlers."""

import logging
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

PROBLEM_BASE_URL = "https://api.productensure.com/problems"


@dataclass(frozen=True, slots=True)
class ErrorSpec:
    """HTTP status, slug, title, and safe default detail for an API §12 error code."""

    http_status: int
    slug: str
    title: str
    default_detail: str


ERROR_CATALOG: dict[str, ErrorSpec] = {
    # 400
    "IDEMPOTENCY_KEY_MISSING": ErrorSpec(
        400,
        "idempotency-key-missing",
        "Idempotency key missing",
        "An Idempotency-Key UUID v4 header is required.",
    ),
    "RESET_TOKEN_INVALID": ErrorSpec(
        400,
        "reset-token-invalid",
        "Reset token invalid",
        "The password reset or invite token is invalid or expired.",
    ),
    "INVITE_TOKEN_INVALID": ErrorSpec(
        400,
        "invite-token-invalid",
        "Invite token invalid",
        "The partner invite token is invalid or revoked.",
    ),
    "INVALID_NONCE": ErrorSpec(
        400,
        "invalid-nonce",
        "Invalid nonce",
        "The scan nonce is invalid or expired.",
    ),
    # 401
    "INVALID_CREDENTIALS": ErrorSpec(
        401,
        "invalid-credentials",
        "Invalid credentials",
        "Invalid email or password.",
    ),
    "TOKEN_INVALID": ErrorSpec(
        401,
        "token-invalid",
        "Token invalid",
        "Authentication token is invalid or expired.",
    ),
    "LOGIN_TICKET_INVALID": ErrorSpec(
        401,
        "login-ticket-invalid",
        "Login ticket invalid",
        "The login ticket is invalid or expired.",
    ),
    "OTP_INVALID": ErrorSpec(
        401,
        "otp-invalid",
        "Invalid OTP",
        "The submitted OTP is invalid.",
    ),
    # 403
    "USER_SUSPENDED": ErrorSpec(
        403,
        "user-suspended",
        "User suspended",
        "This user account has been suspended.",
    ),
    "NO_MEMBERSHIP": ErrorSpec(
        403,
        "no-membership",
        "No membership",
        "This account does not belong to any active company.",
    ),
    "NOT_A_MEMBER": ErrorSpec(
        403,
        "not-a-member",
        "Not a member",
        "You are not a member of the selected company.",
    ),
    "NO_ACTIVE_COMPANY": ErrorSpec(
        403,
        "no-active-company",
        "No active company",
        "An active company context is required.",
    ),
    "COMPANY_SUSPENDED": ErrorSpec(
        403,
        "company-suspended",
        "Company suspended",
        "Your company account is currently suspended.",
    ),
    "COMPANY_TYPE_FORBIDDEN": ErrorSpec(
        403,
        "company-type-forbidden",
        "Company type forbidden",
        "Your company tier cannot perform this operation.",
    ),
    "BRAND_LINK_SUSPENDED": ErrorSpec(
        403,
        "brand-link-suspended",
        "Brand link suspended",
        "Authorization for this brand has been suspended.",
    ),
    "BRAND_LINK_REJECTED": ErrorSpec(
        403,
        "brand-link-rejected",
        "Brand link rejected",
        "Authorization for this brand has been rejected.",
    ),
    "BRAND_LINK_PENDING": ErrorSpec(
        403,
        "brand-link-pending",
        "Brand link pending",
        "Brand authorization is still pending approval.",
    ),
    "BRAND_LINK_NOT_FOUND": ErrorSpec(
        403,
        "brand-link-not-found",
        "Brand link not found",
        "No active brand authorization link exists.",
    ),
    "ROLE_FORBIDDEN": ErrorSpec(
        403,
        "role-forbidden",
        "Role forbidden",
        "Your company role lacks permission for this action.",
    ),
    "ADMIN_ONLY": ErrorSpec(
        403,
        "admin-only",
        "Platform admin only",
        "This endpoint requires a platform-mode token without a company claim.",
    ),
    "PLATFORM_ROLE_FORBIDDEN": ErrorSpec(
        403,
        "platform-role-forbidden",
        "Platform role forbidden",
        "Your platform role lacks permission for this action.",
    ),
    "ORIGIN_REJECTED": ErrorSpec(
        403,
        "origin-rejected",
        "Origin rejected",
        "Cross-origin or untrusted request origin rejected.",
    ),
    # 404
    "NOT_FOUND": ErrorSpec(
        404,
        "not-found",
        "Not found",
        "The requested resource was not found.",
    ),
    # 409
    "REQUEST_IN_PROGRESS": ErrorSpec(
        409,
        "request-in-progress",
        "Request in progress",
        "An identical request with this Idempotency-Key is currently executing.",
    ),
    "SKU_EXISTS": ErrorSpec(
        409,
        "sku-exists",
        "SKU already exists",
        "A product with this SKU already exists for your company.",
    ),
    "BATCH_EXISTS": ErrorSpec(
        409,
        "batch-exists",
        "Batch already exists",
        "A batch with this batch number already exists for this product.",
    ),
    "HAS_BATCHES": ErrorSpec(
        409,
        "has-batches",
        "Product has batches",
        "A product with existing batches cannot be deleted.",
    ),
    "ALREADY_MEMBER": ErrorSpec(
        409,
        "already-member",
        "Already a member",
        "User is already a member of this company.",
    ),
    "LAST_ADMIN": ErrorSpec(
        409,
        "last-admin",
        "Last company admin",
        "Cannot remove or demote the last company admin or yourself.",
    ),
    "PARTNER_LINK_EXISTS": ErrorSpec(
        409,
        "partner-link-exists",
        "Partner link exists",
        "An authorization link with this brand already exists.",
    ),
    "PARTNER_NOT_PENDING": ErrorSpec(
        409,
        "partner-not-pending",
        "Partner not pending",
        "The partner link is not pending approval.",
    ),
    "PREVIOUSLY_REJECTED": ErrorSpec(
        409,
        "previously-rejected",
        "Previously rejected",
        "This partner link was terminally rejected for this brand.",
    ),
    "ALREADY_REVOKED": ErrorSpec(
        409,
        "already-revoked",
        "Already revoked",
        "This resource has already been revoked.",
    ),
    "JOB_NOT_COMPLETED": ErrorSpec(
        409,
        "job-not-completed",
        "Job not completed",
        "The QR generation job has not completed yet.",
    ),
    "UNITS_NOT_AVAILABLE": ErrorSpec(
        409,
        "units-not-available",
        "Units not available",
        "One or more requested units are unavailable for dispatch.",
    ),
    "INSUFFICIENT_UNITS": ErrorSpec(
        409,
        "insufficient-units",
        "Insufficient units",
        "Not enough available units remain in the selected batch.",
    ),
    "SHIPMENT_NOT_DISPATCHED": ErrorSpec(
        409,
        "shipment-not-dispatched",
        "Shipment not dispatched",
        "The shipment is not currently in DISPATCHED state.",
    ),
    "ITEM_NOT_MISSING": ErrorSpec(
        409,
        "item-not-missing",
        "Item not missing",
        "The shipment item is not in MISSING state.",
    ),
    "UNIT_NOT_IN_INVENTORY": ErrorSpec(
        409,
        "unit-not-in-inventory",
        "Unit not in inventory",
        "The unit is not held at retail ready for sale.",
    ),
    "ALREADY_SOLD": ErrorSpec(
        409,
        "already-sold",
        "Already sold",
        "This unit has already been sold.",
    ),
    "UNIT_REVOKED": ErrorSpec(
        409,
        "unit-revoked",
        "Unit revoked",
        "This unit or its batch has been revoked.",
    ),
    "ALERT_TRANSITION_INVALID": ErrorSpec(
        409,
        "alert-transition-invalid",
        "Invalid alert transition",
        "Cannot apply the requested fraud alert transition.",
    ),
    "OTP_ALREADY_USED": ErrorSpec(
        409,
        "otp-already-used",
        "OTP already used",
        "This OTP challenge has already been consumed with a different payload.",
    ),
    # 410
    "PDF_EXPIRED": ErrorSpec(
        410,
        "pdf-expired",
        "PDF expired",
        "The QR label PDF has expired or been confirmed printed.",
    ),
    "OTP_EXPIRED": ErrorSpec(
        410,
        "otp-expired",
        "OTP expired",
        "The verification OTP has expired.",
    ),
    "INVITE_EXPIRED": ErrorSpec(
        410,
        "invite-expired",
        "Invite expired",
        "The partner invite link has expired or reached max uses.",
    ),
    # 422
    "VALIDATION_FAILED": ErrorSpec(
        422,
        "validation-failed",
        "Validation failed",
        "One or more input fields failed validation.",
    ),
    "IDEMPOTENCY_KEY_REUSED": ErrorSpec(
        422,
        "idempotency-key-reused",
        "Idempotency key reused",
        "This Idempotency-Key was previously used with a different request payload.",
    ),
    "PASSWORD_TOO_WEAK": ErrorSpec(
        422,
        "password-too-weak",
        "Password too weak",
        "Password must be at least 12 characters and not match known breached passwords.",
    ),
    "UNITS_EXCEED_BATCH": ErrorSpec(
        422,
        "units-exceed-batch",
        "Units exceed batch",
        "Requested units exceed remaining batch capacity.",
    ),
    "RECEIVER_NOT_ACTIVE": ErrorSpec(
        422,
        "receiver-not-active",
        "Receiver not active",
        "The receiving company was not found or is suspended.",
    ),
    "INVALID_TIER_DIRECTION": ErrorSpec(
        422,
        "invalid-tier-direction",
        "Invalid tier direction",
        "Shipments must flow strictly downstream in tier order.",
    ),
    "MIXED_BRAND_SHIPMENT": ErrorSpec(
        422,
        "mixed-brand-shipment",
        "Mixed brand shipment",
        "All units in a single shipment must belong to one brand.",
    ),
    "GSTIN_CONFLICT": ErrorSpec(
        422,
        "gstin-conflict",
        "GSTIN conflict",
        "Submitted business details conflict with an existing GSTIN record.",
    ),
    "MISSING_NOT_CONFIRMED": ErrorSpec(
        422,
        "missing-not-confirmed",
        "Missing units not confirmed",
        "Shipment has unscanned units; confirm_missing=true is required to proceed.",
    ),
    "INVALID_CODE": ErrorSpec(
        422,
        "invalid-code",
        "Invalid QR code",
        "The submitted QR code failed format or signature verification.",
    ),
    "DEVICE_NOT_IN_ALERT": ErrorSpec(
        422,
        "device-not-in-alert",
        "Device not in alert",
        "One or more device hashes do not appear in this alert's scan window.",
    ),
    # 429
    "RATE_LIMITED": ErrorSpec(
        429,
        "rate-limited",
        "Rate limited",
        "Too many requests; retry later.",
    ),
    "LOGIN_THROTTLED": ErrorSpec(
        429,
        "login-throttled",
        "Login throttled",
        "Too many failed login attempts; please try again later.",
    ),
    "OTP_COOLDOWN": ErrorSpec(
        429,
        "otp-cooldown",
        "OTP cooldown active",
        "Please wait before requesting another OTP.",
    ),
    "OTP_RATE_LIMITED": ErrorSpec(
        429,
        "otp-rate-limited",
        "OTP rate limit reached",
        "Maximum OTP requests reached for this period.",
    ),
    "OTP_ATTEMPTS_EXCEEDED": ErrorSpec(
        429,
        "otp-attempts-exceeded",
        "OTP attempts exceeded",
        "Maximum OTP verification attempts exceeded.",
    ),
    "REPORT_LIMIT_REACHED": ErrorSpec(
        429,
        "report-limit-reached",
        "Report limit reached",
        "Daily fraud report submission limit reached.",
    ),
    # 500
    "INTERNAL": ErrorSpec(
        500,
        "internal-error",
        "Internal server error",
        "An unexpected internal error occurred.",
    ),
}


class AppError(Exception):
    """Domain or HTTP error carrying a stable code from api-spec §12."""

    def __init__(
        self,
        code: str,
        *,
        detail: str | None = None,
        errors: list[dict[str, str]] | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        if code not in ERROR_CATALOG:
            raise ValueError(f"Unknown API error code: {code}")
        self.code = code
        self.spec = ERROR_CATALOG[code]
        self.detail = detail or self.spec.default_detail
        self.errors = errors
        self.extra = extra or {}
        self.headers = headers or {}
        super().__init__(self.detail)

    def to_problem_dict(self, instance: str) -> dict[str, Any]:
        """Build an RFC 9457 Problem Details JSON body."""
        body: dict[str, Any] = {
            "type": f"{PROBLEM_BASE_URL}/{self.spec.slug}",
            "title": self.spec.title,
            "status": self.spec.http_status,
            "code": self.code,
            "detail": self.detail,
            "instance": instance,
        }
        if self.code == "VALIDATION_FAILED":
            body["errors"] = self.errors or []
        for key, value in self.extra.items():
            if key not in body:
                body[key] = value
        return body


def register_exception_handlers(app: FastAPI) -> None:
    """Attach RFC 9457 Problem Details handlers to FastAPI."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.spec.http_status,
            content=exc.to_problem_dict(request.url.path),
            media_type="application/problem+json",
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors: list[dict[str, str]] = []
        for err in exc.errors():
            loc_parts = [str(part) for part in err.get("loc", ()) if part != "body"]
            field = ".".join(loc_parts) if loc_parts else "body"
            # Never echo rejected raw secrets or QR strings in error messages.
            msg = str(err.get("msg", "Invalid value."))
            sanitized_errors.append({"field": field, "message": msg})
        app_err = AppError("VALIDATION_FAILED", errors=sanitized_errors)
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=app_err.to_problem_dict(request.url.path),
            media_type="application/problem+json",
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "INTERNAL"
        detail = ERROR_CATALOG[code].default_detail if code == "INTERNAL" else None
        app_err = AppError(code, detail=detail)
        return JSONResponse(
            status_code=app_err.spec.http_status,
            content=app_err.to_problem_dict(request.url.path),
            media_type="application/problem+json",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception on path %s", request.url.path)
        app_err = AppError("INTERNAL")
        return JSONResponse(
            status_code=500,
            content=app_err.to_problem_dict(request.url.path),
            media_type="application/problem+json",
        )
