"""Initial schema: citext, 29 enums, 27 tables (Tier 1 -> Tier 8), and pe_app privileges.

Revision ID: 001_initial_schema
Revises:
Create Date: 2026-12-03 12:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUM_DEFINITIONS: list[tuple[str, tuple[str, ...]]] = [
    ("platform_role", ("SUPER_ADMIN", "PLATFORM_OPS", "FRAUD_ANALYST", "SUPPORT", "NONE")),
    ("user_status", ("INVITED", "ACTIVE", "SUSPENDED")),
    ("company_type", ("MANUFACTURER", "DISTRIBUTOR", "SUPPLIER", "DEALER", "RETAILER")),
    ("company_status", ("ACTIVE", "SUSPENDED")),
    ("partner_link_status", ("PENDING_APPROVAL", "ACTIVE", "SUSPENDED", "REJECTED")),
    ("company_role", ("COMPANY_ADMIN", "MANAGER", "STAFF")),
    (
        "unit_status",
        (
            "MANUFACTURED",
            "IN_TRANSIT",
            "IN_CUSTODY",
            "AT_RETAILER",
            "SOLD",
            "MISSING",
            "REVOKED",
        ),
    ),
    (
        "unit_action",
        (
            "GENERATE",
            "DISPATCH",
            "CANCEL_DISPATCH",
            "ACCEPT",
            "MARK_MISSING",
            "RESOLVE_FOUND",
            "RESOLVE_LOST",
            "SELL",
            "REVOKE",
        ),
    ),
    ("actor_type", ("USER", "ADMIN", "SYSTEM")),
    ("job_status", ("PENDING", "PROCESSING", "COMPLETED", "FAILED")),
    (
        "shipment_status",
        ("DISPATCHED", "RECEIVED", "RECEIVED_WITH_DISCREPANCY", "CANCELLED"),
    ),
    ("shipment_item_status", ("PENDING", "ACCEPTED", "MISSING")),
    ("missing_resolution", ("FOUND", "LOST")),
    (
        "rejection_reason",
        (
            "INVALID_CODE",
            "ALREADY_IN_SHIPMENT",
            "WRONG_STATUS",
            "FOREIGN_UNIT",
            "ALREADY_HELD",
        ),
    ),
    ("inventory_status", ("ACTIVE", "INACTIVE")),
    (
        "inventory_event_type",
        ("RECEIVED", "DISPATCHED", "RESTOCKED", "SOLD", "DAMAGED"),
    ),
    ("scan_source", ("IN_APP", "WEB_BEACON")),
    ("scan_result", ("VERIFIED", "VERIFIED_WARNING", "INVALID", "REVOKED", "EXPIRED")),
    (
        "exclusion_reason",
        (
            "NO_DEVICE",
            "BOT_USER_AGENT",
            "DATACENTER_IP",
            "DUPLICATE_WINDOW",
            "OVER_RATE_LIMIT",
        ),
    ),
    ("location_source", ("IP",)),
    (
        "alert_type",
        (
            "MULTI_DEVICE",
            "IMPOSSIBLE_TRAVEL",
            "SCANNED_MISSING_UNIT",
            "SCANNED_PRE_RETAIL_UNIT",
            "UNEXPECTED_UNIT_IN_DELIVERY",
        ),
    ),
    ("severity", ("LOW", "MEDIUM", "HIGH", "CRITICAL")),
    ("confidence", ("LOW", "HIGH")),
    ("alert_status", ("DETECTED", "INVESTIGATING", "RESOLVED")),
    (
        "alert_disposition",
        ("GENUINE_ISSUE", "FALSE_POSITIVE", "ATTACK_MANUFACTURED"),
    ),
    ("report_status", ("OPEN", "RESOLVED")),
    ("idempotency_status", ("PROCESSING", "COMPLETED")),
    ("otp_purpose", ("FRAUD_REPORT", "PARTNER_ONBOARDING", "AUTH_LOGIN")),
    ("password_token_purpose", ("INVITE", "RESET")),
]

APPEND_ONLY_TABLES: tuple[str, ...] = (
    "unit_status_events",
    "scan_events",
    "audit_logs",
    "inventory_events",
    "shipment_scan_rejections",
)

READ_ONLY_TABLES: tuple[str, ...] = ("region_centroids",)

READ_WRITE_TABLES: tuple[str, ...] = (
    "users",
    "refresh_tokens",
    "idempotency_records",
    "password_tokens",
    "categories",
    "companies",
    "company_members",
    "partner_brand_links",
    "partner_invites",
    "products",
    "batches",
    "qr_units",
    "qr_generation_jobs",
    "shipments",
    "shipment_items",
    "inventory",
    "sales",
    "fraud_alerts",
    "fraud_reports",
    "otp_challenges",
    "device_blocklist",
)

# Exact reverse creation order: Tier 8 -> Tier 1
DROP_ORDER_TIER_8_TO_1: tuple[str, ...] = (
    # Tier 8
    "device_blocklist",
    "unit_status_events",
    "otp_challenges",
    "inventory_events",
    # Tier 7
    "fraud_reports",
    "fraud_alerts",
    "scan_events",
    "sales",
    "inventory",
    "shipment_scan_rejections",
    "shipment_items",
    # Tier 6
    "qr_units",
    # Tier 5
    "shipments",
    "qr_generation_jobs",
    # Tier 4
    "batches",
    # Tier 3
    "audit_logs",
    "products",
    "partner_invites",
    "partner_brand_links",
    "company_members",
    "idempotency_records",
    "password_tokens",
    "refresh_tokens",
    # Tier 2
    "companies",
    # Tier 1
    "region_centroids",
    "categories",
    "users",
)


def _enum(name: str) -> postgresql.ENUM:
    values = dict(ENUM_DEFINITIONS)[name]
    return postgresql.ENUM(*values, name=name, create_type=False)


def _tz() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    # 1. Create citext extension explicitly before tables
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    # 2. Create all 29 PostgreSQL enums explicitly
    for enum_name, values in ENUM_DEFINITIONS:
        quoted = ", ".join(f"'{v}'" for v in values)
        op.execute(f"CREATE TYPE {enum_name} AS ENUM ({quoted})")

    # 3. Create all 27 tables in FK-safe topological order (Tier 1 -> Tier 8)
    # --- Tier 1 (no FKs) ---
    op.create_table(
        "users",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column(
            "platform_role",
            _enum("platform_role"),
            server_default=sa.text("'NONE'"),
            nullable=False,
        ),
        sa.Column("status", _enum("user_status"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("phone"),
        sa.CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="ck_users_contact_required"),
        sa.CheckConstraint(
            r"phone IS NULL OR phone ~ '^\+[1-9][0-9]{6,14}$'",
            name="ck_users_phone_e164",
        ),
    )

    op.create_table(
        "categories",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", postgresql.CITEXT(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "region_centroids",
        sa.Column("region_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("lat", sa.Numeric(7, 4), nullable=False),
        sa.Column("long", sa.Numeric(7, 4), nullable=False),
        sa.PrimaryKeyConstraint("region_code"),
    )

    # --- Tier 2 ---
    op.create_table(
        "companies",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", _enum("company_type"), nullable=False),
        sa.Column("gstin", sa.Text(), nullable=True),
        sa.Column("primary_category_id", _uuid(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("shop_photo_key", sa.Text(), nullable=True),
        sa.Column("status", _enum("company_status"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["primary_category_id"], ["categories.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            r"gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$'",
            name="ck_companies_gstin_format",
        ),
    )
    op.create_index(
        "uq_companies_gstin_not_null",
        "companies",
        ["gstin"],
        unique=True,
        postgresql_where=sa.text("gstin IS NOT NULL"),
    )

    # --- Tier 3 ---
    op.create_table(
        "refresh_tokens",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("company_id", _uuid(), nullable=True),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("family_id", _uuid(), nullable=False),
        sa.Column("expires_at", _tz(), nullable=False),
        sa.Column("revoked_at", _tz(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    op.create_table(
        "password_tokens",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("purpose", _enum("password_token_purpose"), nullable=False),
        sa.Column("expires_at", _tz(), nullable=False),
        sa.Column("used_at", _tz(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )

    op.create_table(
        "idempotency_records",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("company_id", _uuid(), nullable=True),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("idempotency_key", _uuid(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("status", _enum("idempotency_status"), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", _tz(), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "company_id",
            "endpoint",
            "idempotency_key",
            postgresql_nulls_not_distinct=True,
            name="uq_idempotency_scope_key",
        ),
    )
    op.create_index("ix_idempotency_records_expires_at", "idempotency_records", ["expires_at"])

    op.create_table(
        "company_members",
        sa.Column("user_id", _uuid(), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("role", _enum("company_role"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("user_id", "company_id"),
    )

    op.create_table(
        "partner_brand_links",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("brand_company_id", _uuid(), nullable=False),
        sa.Column("partner_company_id", _uuid(), nullable=False),
        sa.Column("invited_by_company_id", _uuid(), nullable=True),
        sa.Column("invited_by_user_id", _uuid(), nullable=True),
        sa.Column("status", _enum("partner_link_status"), nullable=False),
        sa.Column("approved_by", _uuid(), nullable=True),
        sa.Column("approved_at", _tz(), nullable=True),
        sa.Column("suspended_by", _uuid(), nullable=True),
        sa.Column("suspended_at", _tz(), nullable=True),
        sa.Column("suspension_reason", sa.Text(), nullable=True),
        sa.Column("rejected_by", _uuid(), nullable=True),
        sa.Column("rejected_at", _tz(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["brand_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["invited_by_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["partner_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["rejected_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["suspended_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("brand_company_id", "partner_company_id", name="uq_brand_partner_link"),
        sa.CheckConstraint("brand_company_id <> partner_company_id", name="ck_pbl_distinct_parties"),
        sa.CheckConstraint(
            "(status <> 'SUSPENDED' OR "
            "(suspended_at IS NOT NULL AND suspension_reason IS NOT NULL)) "
            "AND (status <> 'ACTIVE' OR (suspended_at IS NULL AND rejected_at IS NULL)) "
            "AND (status <> 'REJECTED' OR "
            "(rejected_at IS NOT NULL AND rejection_reason IS NOT NULL))",
            name="ck_pbl_status_fields",
        ),
    )

    op.create_table(
        "partner_invites",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("brand_company_id", _uuid(), nullable=False),
        sa.Column("inviter_company_id", _uuid(), nullable=False),
        sa.Column("target_type", _enum("company_type"), nullable=False),
        sa.Column("invited_email", postgresql.CITEXT(), nullable=True),
        sa.Column("invited_phone", sa.Text(), nullable=True),
        sa.Column("max_uses", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("used_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "expires_at",
            _tz(),
            server_default=sa.text("now() + interval '7 days'"),
            nullable=False,
        ),
        sa.Column("revoked_at", _tz(), nullable=True),
        sa.Column("created_by", _uuid(), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["brand_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["inviter_company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
        sa.CheckConstraint("target_type <> 'MANUFACTURER'", name="ck_invite_not_manufacturer"),
        sa.CheckConstraint(
            r"invited_phone IS NULL OR invited_phone ~ '^\+[1-9][0-9]{6,14}$'",
            name="ck_invite_phone_e164",
        ),
        sa.CheckConstraint("max_uses > 0", name="ck_invite_max_uses_pos"),
        sa.CheckConstraint("used_count BETWEEN 0 AND max_uses", name="ck_invite_used_bounds"),
    )

    op.create_table(
        "products",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("category_id", _uuid(), nullable=False),
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("pack_size", sa.Text(), nullable=True),
        sa.Column("mrp", sa.Numeric(12, 2), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("consumer_helpline", sa.Text(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"]),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "sku", name="uq_products_company_sku"),
        sa.UniqueConstraint("company_id", "id", name="uq_product_company_id"),
        sa.CheckConstraint("mrp >= 0", name="ck_products_mrp_non_negative"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("actor_user_id", _uuid(), nullable=True),
        sa.Column("actor_type", _enum("actor_type"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", _uuid(), nullable=True),
        sa.Column("previous_value", postgresql.JSONB(), nullable=True),
        sa.Column("new_value", postgresql.JSONB(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])

    # --- Tier 4 ---
    op.create_table(
        "batches",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("product_id", _uuid(), nullable=False),
        sa.Column("batch_number", sa.Text(), nullable=False),
        sa.Column("mfg_date", sa.Date(), nullable=False),
        sa.Column("exp_date", sa.Date(), nullable=False),
        sa.Column("total_units", sa.Integer(), nullable=False),
        sa.Column("generated_units", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("revoked_at", _tz(), nullable=True),
        sa.Column("revoked_by", _uuid(), nullable=True),
        sa.Column("revoked_reason", sa.Text(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["company_id", "product_id"],
            ["products.company_id", "products.id"],
            name="fk_batches_company_product",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "batch_number", name="uq_batches_product_batch_number"),
        sa.UniqueConstraint("company_id", "id", name="uq_batch_company_id"),
        sa.CheckConstraint("total_units > 0", name="ck_batches_total_units_pos"),
        sa.CheckConstraint("exp_date > mfg_date", name="ck_batches_exp_after_mfg"),
        sa.CheckConstraint(
            "generated_units BETWEEN 0 AND total_units",
            name="ck_batches_generated_bounds",
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL AND revoked_by IS NULL AND revoked_reason IS NULL) "
            "OR (revoked_at IS NOT NULL AND revoked_reason IS NOT NULL)",
            name="ck_batches_revocation_fields",
        ),
    )

    # --- Tier 5 (shipments BEFORE qr_units because qr_units.current_shipment_id -> shipments) ---
    op.create_table(
        "qr_generation_jobs",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("batch_id", _uuid(), nullable=False),
        sa.Column("requested_units", sa.Integer(), nullable=False),
        sa.Column(
            "label_format",
            sa.Text(),
            server_default=sa.text("'A4_4x10'"),
            nullable=False,
        ),
        sa.Column("label_config", postgresql.JSONB(), nullable=True),
        sa.Column("status", _enum("job_status"), nullable=False),
        sa.Column("progress", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("output_pdf_key", sa.Text(), nullable=True),
        sa.Column("pdf_expires_at", _tz(), nullable=True),
        sa.Column("pdf_deleted_at", _tz(), nullable=True),
        sa.Column("created_by", _uuid(), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", _tz(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["company_id", "batch_id"],
            ["batches.company_id", "batches.id"],
            name="fk_qr_jobs_company_batch",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("requested_units > 0", name="ck_qr_jobs_requested_pos"),
        sa.CheckConstraint(
            "progress BETWEEN 0 AND requested_units",
            name="ck_qr_jobs_progress_bounds",
        ),
        sa.CheckConstraint(
            "label_format IN ('A4_4x10', 'THERMAL_50x25', 'THERMAL_38x25', 'CUSTOM')",
            name="ck_qr_jobs_label_format",
        ),
    )

    op.create_table(
        "shipments",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("brand_company_id", _uuid(), nullable=False),
        sa.Column("sender_company_id", _uuid(), nullable=False),
        sa.Column("receiver_company_id", _uuid(), nullable=False),
        sa.Column("status", _enum("shipment_status"), nullable=False),
        sa.Column("expected_qty", sa.Integer(), nullable=False),
        sa.Column("accepted_qty", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("missing_qty", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("dispatched_at", _tz(), nullable=False),
        sa.Column("dispatched_by", _uuid(), nullable=False),
        sa.Column("accepted_at", _tz(), nullable=True),
        sa.Column("accepted_by", _uuid(), nullable=True),
        sa.Column("cancelled_at", _tz(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["accepted_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["brand_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["dispatched_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["receiver_company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["sender_company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "sender_company_id <> receiver_company_id",
            name="ck_shipments_distinct_sender_receiver",
        ),
        sa.CheckConstraint(
            "brand_company_id <> receiver_company_id",
            name="ck_shipments_brand_not_receiver",
        ),
        sa.CheckConstraint("expected_qty > 0", name="ck_shipments_expected_pos"),
        sa.CheckConstraint(
            "accepted_qty >= 0 AND missing_qty >= 0",
            name="ck_shipments_qty_non_negative",
        ),
        sa.CheckConstraint(
            "(status IN ('RECEIVED', 'RECEIVED_WITH_DISCREPANCY') "
            "AND accepted_qty + missing_qty = expected_qty) "
            "OR (status NOT IN ('RECEIVED', 'RECEIVED_WITH_DISCREPANCY') "
            "AND accepted_qty = 0 AND missing_qty = 0)",
            name="ck_shipments_status_qtys",
        ),
    )

    # --- Tier 6 ---
    op.create_table(
        "qr_units",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("batch_id", _uuid(), nullable=False),
        sa.Column("public_token_hash", sa.Text(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("status", _enum("unit_status"), nullable=False),
        sa.Column("current_holder_id", _uuid(), nullable=False),
        sa.Column("current_shipment_id", _uuid(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["current_holder_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["current_shipment_id"], ["shipments.id"]),
        sa.ForeignKeyConstraint(
            ["company_id", "batch_id"],
            ["batches.company_id", "batches.id"],
            name="fk_qr_units_company_batch",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("public_token_hash"),
    )
    op.create_index("ix_qr_units_status", "qr_units", ["status"])

    # --- Tier 7 ---
    op.create_table(
        "shipment_items",
        sa.Column("shipment_id", _uuid(), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=False),
        sa.Column("status", _enum("shipment_item_status"), nullable=False),
        sa.Column("resolution", _enum("missing_resolution"), nullable=True),
        sa.Column("resolved_at", _tz(), nullable=True),
        sa.Column("resolved_by", _uuid(), nullable=True),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["resolved_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
        sa.PrimaryKeyConstraint("shipment_id", "qr_unit_id"),
    )

    op.create_table(
        "shipment_scan_rejections",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("shipment_id", _uuid(), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=True),
        sa.Column("scanned_by", _uuid(), nullable=False),
        sa.Column("reason", _enum("rejection_reason"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["scanned_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "inventory",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=False),
        sa.Column("status", _enum("inventory_status"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "qr_unit_id", name="uq_inventory_company_unit"),
    )
    op.create_index(
        "uq_inventory_active_qr_unit",
        "inventory",
        ["qr_unit_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "sales",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("retailer_id", _uuid(), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=False),
        sa.Column("sold_by", _uuid(), nullable=False),
        sa.Column("sold_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["retailer_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["sold_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("qr_unit_id"),
    )

    op.create_table(
        "scan_events",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=True),
        sa.Column("company_id", _uuid(), nullable=True),
        sa.Column("source", _enum("scan_source"), nullable=False),
        sa.Column("scan_nonce", sa.Text(), nullable=True),
        sa.Column("counted", sa.Boolean(), nullable=False),
        sa.Column("exclusion_reason", _enum("exclusion_reason"), nullable=True),
        sa.Column("result_shown", _enum("scan_result"), nullable=False),
        sa.Column("scan_result", _enum("scan_result"), nullable=False),
        sa.Column("device_id_hash", sa.Text(), nullable=True),
        sa.Column("ip_prefix_hash", sa.Text(), nullable=False),
        sa.Column("location_source", _enum("location_source"), nullable=True),
        sa.Column("region_code", sa.Text(), nullable=True),
        sa.Column("region_lat", sa.Numeric(5, 1), nullable=True),
        sa.Column("region_long", sa.Numeric(5, 1), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["region_code"], ["region_centroids.region_code"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scan_nonce"),
        sa.CheckConstraint(
            "(counted = false AND exclusion_reason IS NOT NULL) "
            "OR (counted = true AND exclusion_reason IS NULL)",
            name="ck_scan_events_counted_exclusion",
        ),
    )
    op.create_index(
        "ix_scan_events_unit_counted_created",
        "scan_events",
        ["qr_unit_id", "counted", "created_at"],
    )
    op.create_index("ix_scan_events_device_id_hash", "scan_events", ["device_id_hash"])

    op.create_table(
        "fraud_alerts",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=True),
        sa.Column("shipment_id", _uuid(), nullable=True),
        sa.Column("alert_type", _enum("alert_type"), nullable=False),
        sa.Column("severity", _enum("severity"), nullable=False),
        sa.Column("confidence", _enum("confidence"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", _enum("alert_status"), nullable=False),
        sa.Column("disposition", _enum("alert_disposition"), nullable=True),
        sa.Column("assigned_to", _uuid(), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("detected_at", _tz(), nullable=False),
        sa.Column("resolved_at", _tz(), nullable=True),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["assigned_to"], ["users.id"]),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "qr_unit_id IS NOT NULL OR shipment_id IS NOT NULL",
            name="ck_fraud_alerts_subject_required",
        ),
        sa.CheckConstraint(
            "(status = 'RESOLVED' AND disposition IS NOT NULL "
            "AND resolution_reason IS NOT NULL AND resolved_at IS NOT NULL) "
            "OR (status <> 'RESOLVED' AND disposition IS NULL "
            "AND resolution_reason IS NULL AND resolved_at IS NULL)",
            name="ck_fraud_alerts_resolved_fields",
        ),
    )
    op.create_index(
        "uq_open_fraud_alert_unit_type",
        "fraud_alerts",
        ["qr_unit_id", "alert_type"],
        unique=True,
        postgresql_where=sa.text("status <> 'RESOLVED' AND qr_unit_id IS NOT NULL"),
    )

    op.create_table(
        "fraud_reports",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=True),
        sa.Column("reported_code_hash", sa.Text(), nullable=True),
        sa.Column("reporter_phone_hash", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", _enum("report_status"), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "NOT (qr_unit_id IS NOT NULL AND reported_code_hash IS NOT NULL)",
            name="ck_fraud_reports_unit_xor_code",
        ),
    )

    # --- Tier 8 ---
    op.create_table(
        "inventory_events",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("inventory_id", _uuid(), nullable=False),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("event_type", _enum("inventory_event_type"), nullable=False),
        sa.Column("actor_user_id", _uuid(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "otp_challenges",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("phone_hash", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("purpose", _enum("otp_purpose"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", _tz(), nullable=False),
        sa.Column("last_sent_at", _tz(), nullable=False),
        sa.Column("consumed_at", _tz(), nullable=True),
        sa.Column("consumed_report_id", _uuid(), nullable=True),
        sa.Column("consumed_payload_hash", sa.Text(), nullable=True),
        sa.Column("ip_prefix_hash", sa.Text(), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["consumed_report_id"], ["fraud_reports.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 3", name="ck_otp_challenges_attempts"),
        sa.CheckConstraint(
            "(consumed_report_id IS NULL AND consumed_payload_hash IS NULL) "
            "OR (consumed_report_id IS NOT NULL AND consumed_payload_hash IS NOT NULL)",
            name="ck_otp_challenges_consumed_pair",
        ),
    )
    op.create_index("ix_otp_challenges_phone_hash", "otp_challenges", ["phone_hash"])

    op.create_table(
        "unit_status_events",
        sa.Column("id", _uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("qr_unit_id", _uuid(), nullable=False),
        sa.Column("previous_status", _enum("unit_status"), nullable=True),
        sa.Column("new_status", _enum("unit_status"), nullable=False),
        sa.Column("action", _enum("unit_action"), nullable=False),
        sa.Column("actor_type", _enum("actor_type"), nullable=False),
        sa.Column("actor_user_id", _uuid(), nullable=True),
        sa.Column("company_id", _uuid(), nullable=False),
        sa.Column("shipment_id", _uuid(), nullable=True),
        sa.Column("sale_id", _uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["qr_unit_id"], ["qr_units.id"]),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"]),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_unit_status_events_qr_unit_id", "unit_status_events", ["qr_unit_id"])

    op.create_table(
        "device_blocklist",
        sa.Column("device_id_hash", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("alert_id", _uuid(), nullable=False),
        sa.Column("created_by", _uuid(), nullable=False),
        sa.Column("created_at", _tz(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["alert_id"], ["fraud_alerts.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("device_id_hash"),
    )

    # 4. Enforce least-privilege grants per database.md §5
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM pe_app")
    op.execute("GRANT USAGE ON SCHEMA public TO pe_app")

    for tbl in APPEND_ONLY_TABLES:
        op.execute(f"GRANT SELECT, INSERT ON TABLE {tbl} TO pe_app")

    for tbl in READ_ONLY_TABLES:
        op.execute(f"GRANT SELECT ON TABLE {tbl} TO pe_app")

    for tbl in READ_WRITE_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {tbl} TO pe_app")


def downgrade() -> None:
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM pe_app")

    for tbl in DROP_ORDER_TIER_8_TO_1:
        op.drop_table(tbl)

    for enum_name, _ in reversed(ENUM_DEFINITIONS):
        op.execute(f"DROP TYPE {enum_name}")
