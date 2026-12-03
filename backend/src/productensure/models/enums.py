"""All 29 PostgreSQL enums matching docs/database.md §2 verbatim."""

from enum import StrEnum

from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM


class PlatformRole(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    PLATFORM_OPS = "PLATFORM_OPS"
    FRAUD_ANALYST = "FRAUD_ANALYST"
    SUPPORT = "SUPPORT"
    NONE = "NONE"


class UserStatus(StrEnum):
    INVITED = "INVITED"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class CompanyType(StrEnum):
    MANUFACTURER = "MANUFACTURER"
    DISTRIBUTOR = "DISTRIBUTOR"
    SUPPLIER = "SUPPLIER"
    DEALER = "DEALER"
    RETAILER = "RETAILER"


COMPANY_TIER_RANK: dict[CompanyType, int] = {
    CompanyType.MANUFACTURER: 1,
    CompanyType.DISTRIBUTOR: 2,
    CompanyType.SUPPLIER: 3,
    CompanyType.DEALER: 4,
    CompanyType.RETAILER: 5,
}


class CompanyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class PartnerLinkStatus(StrEnum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    REJECTED = "REJECTED"


class CompanyRole(StrEnum):
    COMPANY_ADMIN = "COMPANY_ADMIN"
    MANAGER = "MANAGER"
    STAFF = "STAFF"


class UnitStatus(StrEnum):
    MANUFACTURED = "MANUFACTURED"
    IN_TRANSIT = "IN_TRANSIT"
    IN_CUSTODY = "IN_CUSTODY"
    AT_RETAILER = "AT_RETAILER"
    SOLD = "SOLD"
    MISSING = "MISSING"
    REVOKED = "REVOKED"


class UnitAction(StrEnum):
    GENERATE = "GENERATE"
    DISPATCH = "DISPATCH"
    CANCEL_DISPATCH = "CANCEL_DISPATCH"
    ACCEPT = "ACCEPT"
    MARK_MISSING = "MARK_MISSING"
    RESOLVE_FOUND = "RESOLVE_FOUND"
    RESOLVE_LOST = "RESOLVE_LOST"
    SELL = "SELL"
    REVOKE = "REVOKE"


class ActorType(StrEnum):
    USER = "USER"
    ADMIN = "ADMIN"
    SYSTEM = "SYSTEM"


class JobStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ShipmentStatus(StrEnum):
    DISPATCHED = "DISPATCHED"
    RECEIVED = "RECEIVED"
    RECEIVED_WITH_DISCREPANCY = "RECEIVED_WITH_DISCREPANCY"
    CANCELLED = "CANCELLED"


class ShipmentItemStatus(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    MISSING = "MISSING"


class MissingResolution(StrEnum):
    FOUND = "FOUND"
    LOST = "LOST"


class RejectionReason(StrEnum):
    INVALID_CODE = "INVALID_CODE"
    ALREADY_IN_SHIPMENT = "ALREADY_IN_SHIPMENT"
    WRONG_STATUS = "WRONG_STATUS"
    FOREIGN_UNIT = "FOREIGN_UNIT"
    ALREADY_HELD = "ALREADY_HELD"


class InventoryStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class InventoryEventType(StrEnum):
    RECEIVED = "RECEIVED"
    DISPATCHED = "DISPATCHED"
    RESTOCKED = "RESTOCKED"
    SOLD = "SOLD"
    DAMAGED = "DAMAGED"


class ScanSource(StrEnum):
    IN_APP = "IN_APP"
    WEB_BEACON = "WEB_BEACON"


class ScanResult(StrEnum):
    VERIFIED = "VERIFIED"
    VERIFIED_WARNING = "VERIFIED_WARNING"
    INVALID = "INVALID"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class ExclusionReason(StrEnum):
    NO_DEVICE = "NO_DEVICE"
    BOT_USER_AGENT = "BOT_USER_AGENT"
    DATACENTER_IP = "DATACENTER_IP"
    DUPLICATE_WINDOW = "DUPLICATE_WINDOW"
    OVER_RATE_LIMIT = "OVER_RATE_LIMIT"


class LocationSource(StrEnum):
    IP = "IP"


class AlertType(StrEnum):
    MULTI_DEVICE = "MULTI_DEVICE"
    IMPOSSIBLE_TRAVEL = "IMPOSSIBLE_TRAVEL"
    SCANNED_MISSING_UNIT = "SCANNED_MISSING_UNIT"
    SCANNED_PRE_RETAIL_UNIT = "SCANNED_PRE_RETAIL_UNIT"
    UNEXPECTED_UNIT_IN_DELIVERY = "UNEXPECTED_UNIT_IN_DELIVERY"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class Confidence(StrEnum):
    LOW = "LOW"
    HIGH = "HIGH"


class AlertStatus(StrEnum):
    DETECTED = "DETECTED"
    INVESTIGATING = "INVESTIGATING"
    RESOLVED = "RESOLVED"


class AlertDisposition(StrEnum):
    GENUINE_ISSUE = "GENUINE_ISSUE"
    FALSE_POSITIVE = "FALSE_POSITIVE"
    ATTACK_MANUFACTURED = "ATTACK_MANUFACTURED"


class ReportStatus(StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"


class IdempotencyStatus(StrEnum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"


class OtpPurpose(StrEnum):
    FRAUD_REPORT = "FRAUD_REPORT"
    PARTNER_ONBOARDING = "PARTNER_ONBOARDING"
    AUTH_LOGIN = "AUTH_LOGIN"


class PasswordTokenPurpose(StrEnum):
    INVITE = "INVITE"
    RESET = "RESET"


ENUM_SPECS: list[tuple[str, type[StrEnum]]] = [
    ("platform_role", PlatformRole),
    ("user_status", UserStatus),
    ("company_type", CompanyType),
    ("company_status", CompanyStatus),
    ("partner_link_status", PartnerLinkStatus),
    ("company_role", CompanyRole),
    ("unit_status", UnitStatus),
    ("unit_action", UnitAction),
    ("actor_type", ActorType),
    ("job_status", JobStatus),
    ("shipment_status", ShipmentStatus),
    ("shipment_item_status", ShipmentItemStatus),
    ("missing_resolution", MissingResolution),
    ("rejection_reason", RejectionReason),
    ("inventory_status", InventoryStatus),
    ("inventory_event_type", InventoryEventType),
    ("scan_source", ScanSource),
    ("scan_result", ScanResult),
    ("exclusion_reason", ExclusionReason),
    ("location_source", LocationSource),
    ("alert_type", AlertType),
    ("severity", Severity),
    ("confidence", Confidence),
    ("alert_status", AlertStatus),
    ("alert_disposition", AlertDisposition),
    ("report_status", ReportStatus),
    ("idempotency_status", IdempotencyStatus),
    ("otp_purpose", OtpPurpose),
    ("password_token_purpose", PasswordTokenPurpose),
]


def pg_enum(enum_cls: type[StrEnum], pg_name: str) -> PG_ENUM:
    """Bind a StrEnum to an explicitly migrated PostgreSQL enum (create_type=False)."""
    return PG_ENUM(
        enum_cls,
        name=pg_name,
        values_callable=lambda obj: [member.value for member in obj],
        create_type=False,
    )
