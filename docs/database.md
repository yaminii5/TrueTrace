# ProductEnsure — Database Specification v2.1.2

| | |
|---|---|
| **Status** | Final & Categorized. Complete schema for Migration 001: **any column not listed here does not exist.** |
| **Date** | 2026-12-03 |
| **Supersedes** | DB Spec v1.1, v2.0.2, v2.0.3, v2.1.0, v2.1.1, and every schema change in v1.3, B8, v1.3.1, PRD v2.0–v2.1.2 |
| **Behaviour** | [PRD.md](PRD.md) v2.1.3 |
| **Database** | PostgreSQL 15+, SQLAlchemy 2.x, Alembic |

---

## 1. Conventions

- Primary keys are UUIDs (v4) unless stated otherwise.
- **Every timestamp is timezone-aware and stored in UTC.** Set once, globally, on the SQLAlchemy Base type map. No column overrides it.
- Every table has `created_at` (default `now()`). Tables whose rows change also have `updated_at`.
- Hashes: SHA-256 for QR tokens and invite/password tokens; HMAC-SHA256 with a dedicated server secret ("peppered") for phone numbers (`otp_challenges`, `fraud_reports`), device IDs, IP prefixes, unresolved reported codes, and consumed report-request fingerprints.
- Raw QR tokens, raw device IDs, raw IP addresses, raw fraud-reporter phone numbers, raw password/invite tokens, and raw unresolved reported codes are **never stored**. (`users.phone` stores business login phones for B2B partners; customer fraud-report phones remain hashed only.)

### 1.1 Migration 001 checklist
1. Create the `citext` extension **by hand, first** (Alembic autogenerate won't).
2. Create all **29 enums** in §2 explicitly, before any table uses them. Column definitions must not create enum types themselves.
3. Create all **27 tables** in the FK-safe topological order defined in §3.0 (`Tier 1` → `Tier 8`) with every constraint in §3.
4. Grant privileges per §5 (`pe_app` cannot `UPDATE`/`DELETE` append-only tables or modify `region_centroids`).
5. Downgrade drops tables in reverse order (`Tier 8` → `Tier 1`), then drops the 29 enum types. Adding an enum value later needs a hand-written migration.

Review: confirm `citext`, timezone-aware timestamps, every CHECK, every named UNIQUE, every composite foreign key, and the partial unique indexes on `companies`, `inventory`, and `fraud_alerts`.

### 1.2 Database roles
- `pe_migrator` owns the schema and runs Alembic.
- `pe_app` is what the application connects as. It never owns tables.

---

## 2. Enums (29)

| Enum | Values |
|---|---|
| `platform_role` | `SUPER_ADMIN`, `PLATFORM_OPS`, `FRAUD_ANALYST`, `SUPPORT`, `NONE` |
| `user_status` | `INVITED`, `ACTIVE`, `SUSPENDED` |
| `company_type` | `MANUFACTURER`, `DISTRIBUTOR`, `SUPPLIER`, `DEALER`, `RETAILER` |
| `company_status` | `ACTIVE`, `SUSPENDED` |
| `partner_link_status` | `PENDING_APPROVAL`, `ACTIVE`, `SUSPENDED`, `REJECTED` |
| `company_role` | `COMPANY_ADMIN`, `MANAGER`, `STAFF` |
| `unit_status` | `MANUFACTURED`, `IN_TRANSIT`, `IN_CUSTODY`, `AT_RETAILER`, `SOLD`, `MISSING`, `REVOKED` |
| `unit_action` | `GENERATE`, `DISPATCH`, `CANCEL_DISPATCH`, `ACCEPT`, `MARK_MISSING`, `RESOLVE_FOUND`, `RESOLVE_LOST`, `SELL`, `REVOKE` |
| `actor_type` | `USER`, `ADMIN`, `SYSTEM` |
| `job_status` | `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED` |
| `shipment_status` | `DISPATCHED`, `RECEIVED`, `RECEIVED_WITH_DISCREPANCY`, `CANCELLED` |
| `shipment_item_status` | `PENDING`, `ACCEPTED`, `MISSING` |
| `missing_resolution` | `FOUND`, `LOST` |
| `rejection_reason` | `INVALID_CODE`, `ALREADY_IN_SHIPMENT`, `WRONG_STATUS`, `FOREIGN_UNIT`, `ALREADY_HELD` |
| `inventory_status` | `ACTIVE`, `INACTIVE` |
| `inventory_event_type` | `RECEIVED`, `DISPATCHED`, `RESTOCKED`, `SOLD`, `DAMAGED` |
| `scan_source` | `IN_APP`, `WEB_BEACON` |
| `scan_result` | `VERIFIED`, `VERIFIED_WARNING`, `INVALID`, `REVOKED`, `EXPIRED` |
| `exclusion_reason` | `NO_DEVICE`, `BOT_USER_AGENT`, `DATACENTER_IP`, `DUPLICATE_WINDOW`, `OVER_RATE_LIMIT` |
| `location_source` | `IP` |
| `alert_type` | `MULTI_DEVICE`, `IMPOSSIBLE_TRAVEL`, `SCANNED_MISSING_UNIT`, `SCANNED_PRE_RETAIL_UNIT`, `UNEXPECTED_UNIT_IN_DELIVERY` |
| `severity` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `confidence` | `LOW`, `HIGH` |
| `alert_status` | `DETECTED`, `INVESTIGATING`, `RESOLVED` |
| `alert_disposition` | `GENUINE_ISSUE`, `FALSE_POSITIVE`, `ATTACK_MANUFACTURED` |
| `report_status` | `OPEN`, `RESOLVED` |
| `idempotency_status` | `PROCESSING`, `COMPLETED` |
| `otp_purpose` | `FRAUD_REPORT`, `PARTNER_ONBOARDING`, `AUTH_LOGIN` |
| `password_token_purpose` | `INVITE`, `RESET` |

---

## 3. Tables (27)

Notation: **PK** primary key · **FK** foreign key · **UQ** unique · *nullable* marked explicitly; everything else is NOT NULL.

### 3.0 Table Categorization & Migration 001 Order

All **27 tables** are grouped into **6 domain categories** (`§3.1`–`§3.6`) and **5 mutability classes**:
- **Core State (15):** Mutable business entities/lifecycle tables (`SELECT, INSERT, UPDATE, DELETE` for `pe_app`; soft-suspended/revoked/resolved in business logic rather than hard-deleted).
- **Insert-Once Fact (1):** `sales` (`UNIQUE(qr_unit_id)`, immutable once recorded).
- **Ephemeral / Token / TTL (5):** Short-lived session, invite, OTP, and idempotency records.
- **Append-Only Ledger (5):** Immutable event logs (`pe_app` granted **`INSERT, SELECT` only** — `UPDATE`/`DELETE`/`TRUNCATE` raise `InsufficientPrivilege`).
- **Seed Reference (1):** Geographic lookup data (`pe_app` granted **`SELECT` only**).

| # | Table | Domain Category | Mutability Class | Primary Writer(s) | FK Tier |
|---|---|---|---|---|---|
| 1 | `users` | §3.1 Auth & Infra | Core State | Auth / Admin / Onboarding | Tier 1 |
| 2 | `refresh_tokens` | §3.1 Auth & Infra | Ephemeral / Token | Auth Service | Tier 3 |
| 3 | `idempotency_records` | §3.1 Auth & Infra | Ephemeral / TTL (24h) | API Middleware | Tier 3 |
| 4 | `password_tokens` | §3.1 Auth & Infra | Ephemeral / Token | Auth / Admin / Invites | Tier 3 |
| 5 | `categories` | §3.2 Tenancy & Partners | Core State | Platform Admin (`Ops`) | Tier 1 |
| 6 | `companies` | §3.2 Tenancy & Partners | Core State | Admin / Partner Onboarding | Tier 2 |
| 7 | `company_members` | §3.2 Tenancy & Partners | Core State | Company Admin / Admin | Tier 3 |
| 8 | `partner_brand_links` | §3.2 Tenancy & Partners | Core State | Brand Mfr / Dst / Sup / Onboarding | Tier 3 |
| 9 | `partner_invites` | §3.2 Tenancy & Partners | Ephemeral / Token | Mfr / Dst / Sup / Dlr | Tier 3 |
| 10 | `products` | §3.3 Catalog & QR | Core State | Manufacturer (`CA`, `MG`) | Tier 3 |
| 11 | `batches` | §3.3 Catalog & QR | Core State | Manufacturer (`CA`, `MG`) | Tier 4 |
| 12 | `qr_units` | §3.3 Catalog & QR | Core State | QR Worker / Custody Engine | Tier 6 |
| 13 | `qr_generation_jobs` | §3.3 Catalog & QR | Core State | Manufacturer / QR Worker | Tier 5 |
| 14 | `shipments` | §3.4 Supply Chain & POS | Core State | Mfr / Dst / Sup / Dlr / Rtl | Tier 5 |
| 15 | `shipment_items` | §3.4 Supply Chain & POS | Core State | Shipment Dispatch & Accept | Tier 7 |
| 16 | `shipment_scan_rejections` | §3.4 Supply Chain & POS | **Append-Only Ledger** | Shipment Accept | Tier 7 |
| 17 | `inventory` | §3.4 Supply Chain & POS | Core State | Shipment Accept / Dispatch / Sale | Tier 7 |
| 18 | `inventory_events` | §3.4 Supply Chain & POS | **Append-Only Ledger** | Inventory Transitions | Tier 8 |
| 19 | `sales` | §3.4 Supply Chain & POS | Insert-Once Fact | Retailer POS (`POST /sales`) | Tier 7 |
| 20 | `scan_events` | §3.5 Verify, Fraud & OTP | **Append-Only Ledger** | Public Beacon & In-App Verify | Tier 7 |
| 21 | `fraud_alerts` | §3.5 Verify, Fraud & OTP | Core State | Fraud Rules / Delivery Rejections | Tier 7 |
| 22 | `fraud_reports` | §3.5 Verify, Fraud & OTP | Core State | Public Report / Fraud Analyst | Tier 7 |
| 23 | `otp_challenges` | §3.5 Verify, Fraud & OTP | Ephemeral / Token (5m) | Public Report / OTP Auth | Tier 8 |
| 24 | `unit_status_events` | §3.6 Audit, Blocklist & Ref | **Append-Only Ledger** | QR / Custody / POS / Admin | Tier 8 |
| 25 | `audit_logs` | §3.6 Audit, Blocklist & Ref | **Append-Only Ledger** | Admin / Auth / Brand Actions | Tier 3 |
| 26 | `device_blocklist` | §3.6 Audit, Blocklist & Ref | Core State | Fraud Analyst (`ALERT_RESOLVED`) | Tier 8 |
| 27 | `region_centroids` | §3.6 Audit, Blocklist & Ref | **Seed Reference** | Migration / Seed Script | Tier 1 |

**Migration 001 FK-Safe Creation Order (`Tier 1` → `Tier 8`):**
1. **Tier 1 (no FKs):** `users`, `categories`, `region_centroids`
2. **Tier 2:** `companies` (`→ categories`)
3. **Tier 3:** `refresh_tokens`, `password_tokens`, `idempotency_records`, `company_members`, `partner_brand_links`, `partner_invites`, `products`, `audit_logs`
4. **Tier 4:** `batches` (`→ products, companies, users`)
5. **Tier 5:** `qr_generation_jobs` (`→ batches`), `shipments` (`→ companies, users` — created **before** `qr_units` because `qr_units.current_shipment_id → shipments`)
6. **Tier 6:** `qr_units` (`→ batches, companies, shipments`)
7. **Tier 7:** `shipment_items`, `shipment_scan_rejections`, `inventory`, `sales`, `scan_events`, `fraud_alerts`, `fraud_reports`
8. **Tier 8:** `inventory_events` (`→ inventory`), `otp_challenges` (`→ fraud_reports`), `unit_status_events` (`→ qr_units, shipments, sales`), `device_blocklist` (`→ fraud_alerts`)

### 3.1 Auth and API infrastructure (4 tables)

**1. `users`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `email` | citext | *nullable*, UQ |
| `phone` | text | *nullable*, UQ. E.164 normalized (`^\+[1-9]\d{6,14}$`) when present |
| `password_hash` | text | *nullable* (null while `INVITED` or OTP-only retailer). Argon2id |
| `platform_role` | `platform_role` | default `NONE` |
| `status` | `user_status` | |
| `created_at`, `updated_at` | timestamptz | |

Constraint: CHECK `email IS NOT NULL OR phone IS NOT NULL`.

**2. `refresh_tokens`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `user_id` | uuid | FK users, ON DELETE CASCADE |
| `company_id` | uuid | *nullable*, FK companies. The `cid` the token is tied to |
| `token_hash` | text | SHA-256, indexed |
| `family_id` | uuid | indexed |
| `expires_at` | timestamptz | |
| `revoked_at` | timestamptz | *nullable* |
| `created_at` | timestamptz | |

**3. `idempotency_records`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `user_id` | uuid | FK users |
| `company_id` | uuid | *nullable*, FK companies. Null only for platform-mode requests |
| `endpoint` | text | method + route template |
| `idempotency_key` | uuid | |
| `request_hash` | text | SHA-256 of uppercase method, route template, canonically serialized path parameters, query parameters sorted by name (repeated-value order preserved), and RFC 8785-canonicalized JSON body |
| `status` | `idempotency_status` | |
| `response_status` | integer | *nullable* |
| `response_body` | jsonb | *nullable* |
| `created_at` | timestamptz | |
| `expires_at` | timestamptz | created + 24 hours, indexed |

Constraint: **UQ NULLS NOT DISTINCT** (`user_id`, `company_id`, `endpoint`, `idempotency_key`). `company_id` is the active company scope; a null value is the distinct platform-mode scope, not a wildcard.

**4. `password_tokens`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `user_id` | uuid | FK users, ON DELETE CASCADE |
| `token_hash` | text | SHA-256, UQ |
| `purpose` | `password_token_purpose` | |
| `expires_at` | timestamptz | invite: +7 days; reset: +1 hour |
| `used_at` | timestamptz | *nullable* |
| `created_at` | timestamptz | |

### 3.2 Tenancy, categories, and delegated partner graph (5 tables)

**5. `categories`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `name` | citext | UQ |
| `slug` | text | UQ |
| `description` | text | *nullable* |
| `is_active` | boolean | default `true` |
| `created_at`, `updated_at` | timestamptz | |

**6. `companies`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `name` | text | |
| `type` | `company_type` | |
| `gstin` | text | *nullable*. CHECK: matches the 15-character GSTIN format when present |
| `primary_category_id` | uuid | *nullable*, FK categories |
| `city` | text | *nullable* |
| `state` | text | *nullable* |
| `shop_photo_key` | text | *nullable*. Reserved for Phase 2 KYC photo upload; unused in MVP |
| `status` | `company_status` | Global platform status (Admin-controlled only) |
| `created_at`, `updated_at` | timestamptz | |

Constraint: **Partial UQ** (`gstin`) `WHERE gstin IS NOT NULL` — enforces one company account per GSTIN across brands.

**7. `company_members`**

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid | PK (part), FK users |
| `company_id` | uuid | PK (part), FK companies |
| `role` | `company_role` | |
| `created_at` | timestamptz | |

**8. `partner_brand_links`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `brand_company_id` | uuid | FK companies (must be `MANUFACTURER`) |
| `partner_company_id` | uuid | FK companies (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`, or `RETAILER`) |
| `invited_by_company_id` | uuid | *nullable*, FK companies |
| `invited_by_user_id` | uuid | *nullable*, FK users |
| `status` | `partner_link_status` | |
| `approved_by` | uuid | *nullable*, FK users |
| `approved_at` | timestamptz | *nullable* |
| `suspended_by` | uuid | *nullable*, FK users |
| `suspended_at` | timestamptz | *nullable* |
| `suspension_reason` | text | *nullable* |
| `rejected_by` | uuid | *nullable*, FK users |
| `rejected_at` | timestamptz | *nullable* |
| `rejection_reason` | text | *nullable* |
| `created_at`, `updated_at` | timestamptz | |

Constraints:
- **UQ** (`brand_company_id`, `partner_company_id`)
- CHECK `brand_company_id <> partner_company_id`
- CHECK: `status = 'SUSPENDED'` sets `suspended_at` and `suspension_reason`; `status = 'ACTIVE'` has `suspended_at IS NULL` and `rejected_at IS NULL`; `status = 'REJECTED'` sets `rejected_at` and `rejection_reason` (terminal unless cleared by Platform Admin override)

**9. `partner_invites`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `token_hash` | text | SHA-256, UQ |
| `brand_company_id` | uuid | FK companies (`MANUFACTURER`) |
| `inviter_company_id` | uuid | FK companies |
| `target_type` | `company_type` | CHECK `target_type <> 'MANUFACTURER'` |
| `invited_email` | citext | *nullable* |
| `invited_phone` | text | *nullable*. E.164 normalized when present |
| `max_uses` | integer | default 1, CHECK `> 0` |
| `used_count` | integer | default 0, CHECK `used_count BETWEEN 0 AND max_uses` |
| `expires_at` | timestamptz | default created + 7 days |
| `revoked_at` | timestamptz | *nullable* |
| `created_by` | uuid | FK users |
| `created_at` | timestamptz | |

### 3.3 Manufacturer catalog and QR core (4 tables)

**10. `products`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | FK companies |
| `category_id` | uuid | FK categories |
| `sku` | text | |
| `name` | text | |
| `pack_size` | text | *nullable* (e.g. `"4 Litres"`, `"10 Tablets"`) |
| `mrp` | numeric(12,2) | CHECK `mrp >= 0` |
| `description` | text | *nullable* |
| `consumer_helpline` | text | *nullable* |
| `created_at`, `updated_at` | timestamptz | |

Constraints: **UQ** (`company_id`, `sku`); **UQ** (`company_id`, `id`) named `uq_product_company_id`.

**11. `batches`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | FK companies |
| `product_id` | uuid | |
| `batch_number` | text | |
| `mfg_date` | date | |
| `exp_date` | date | |
| `total_units` | integer | |
| `generated_units` | integer | default 0. Means **units reserved** |
| `revoked_at` | timestamptz | *nullable* |
| `revoked_by` | uuid | *nullable*, FK users |
| `revoked_reason` | text | *nullable* |
| `created_at` | timestamptz | |

Constraints:
- **UQ** (`product_id`, `batch_number`)
- **UQ** (`company_id`, `id`) named `uq_batch_company_id`
- CHECK `total_units > 0`
- CHECK `exp_date > mfg_date`
- CHECK `generated_units BETWEEN 0 AND total_units`
- CHECK revocation fields are all null or `revoked_at` and `revoked_reason` both set
- Composite **FK** (`company_id`, `product_id`) → `products(company_id, id)`

**12. `qr_units`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | Owning manufacturer (brand); never changes |
| `batch_id` | uuid | |
| `public_token_hash` | text | SHA-256 of the token, UQ |
| `key_version` | integer | |
| `status` | `unit_status` | indexed |
| `current_holder_id` | uuid | FK companies. Brand at generation; updated to `receiver_company_id` on shipment acceptance (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`, or `RETAILER`) |
| `current_shipment_id` | uuid | *nullable*, FK shipments |
| `created_at`, `updated_at` | timestamptz | |

Constraint: composite **FK** (`company_id`, `batch_id`) → `batches(company_id, id)`. Invariant: a unit can never be moved to another company's batch.

**13. `qr_generation_jobs`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | |
| `batch_id` | uuid | |
| `requested_units` | integer | CHECK `> 0` |
| `label_format` | text | default `'A4_4x10'` (`A4_4x10` \| `THERMAL_50x25` \| `THERMAL_38x25` \| `CUSTOM`) |
| `label_config` | jsonb | *nullable* (custom dimensions and `show_product_name`) |
| `status` | `job_status` | |
| `progress` | integer | default 0; units created so far |
| `retry_count` | integer | default 0 |
| `failure_reason` | text | *nullable* |
| `output_pdf_key` | text | *nullable*. Object-storage key, never a public URL |
| `pdf_expires_at` | timestamptz | *nullable*. Completion + 30 days |
| `pdf_deleted_at` | timestamptz | *nullable* |
| `created_by` | uuid | FK users |
| `created_at` | timestamptz | |
| `completed_at` | timestamptz | *nullable* |

Constraints: composite **FK** (`company_id`, `batch_id`) → `batches(company_id, id)`; CHECK `progress BETWEEN 0 AND requested_units`; CHECK `label_format IN ('A4_4x10', 'THERMAL_50x25', 'THERMAL_38x25', 'CUSTOM')`.

### 3.4 Multi-tier supply chain, custody, and POS (6 tables)

**14. `shipments`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `brand_company_id` | uuid | FK companies (`MANUFACTURER`). Owning brand of every unit in this shipment |
| `sender_company_id` | uuid | FK companies |
| `receiver_company_id` | uuid | FK companies |
| `status` | `shipment_status` | |
| `expected_qty` | integer | CHECK `> 0` |
| `accepted_qty` | integer | default 0 |
| `missing_qty` | integer | default 0 |
| `dispatched_at` | timestamptz | |
| `dispatched_by` | uuid | FK users |
| `accepted_at` | timestamptz | *nullable* |
| `accepted_by` | uuid | *nullable*, FK users |
| `cancelled_at` | timestamptz | *nullable* |
| `created_at` | timestamptz | |

Constraints:
- CHECK `sender_company_id <> receiver_company_id`
- CHECK `brand_company_id <> receiver_company_id`
- CHECK `accepted_qty >= 0 AND missing_qty >= 0`
- CHECK: if `status` is `RECEIVED` or `RECEIVED_WITH_DISCREPANCY` then `accepted_qty + missing_qty = expected_qty`; otherwise both are 0

**15. `shipment_items`**

| Column | Type | Notes |
|---|---|---|
| `shipment_id` | uuid | PK (part), FK shipments |
| `qr_unit_id` | uuid | PK (part), FK qr_units |
| `status` | `shipment_item_status` | |
| `resolution` | `missing_resolution` | *nullable* |
| `resolved_at` | timestamptz | *nullable* |
| `resolved_by` | uuid | *nullable*, FK users |

**16. `shipment_scan_rejections`** (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `shipment_id` | uuid | FK shipments |
| `qr_unit_id` | uuid | *nullable*, FK qr_units (null for `INVALID_CODE`) |
| `scanned_by` | uuid | FK users |
| `reason` | `rejection_reason` | |
| `created_at` | timestamptz | |

**17. `inventory`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | FK companies (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`, or `RETAILER`) |
| `qr_unit_id` | uuid | FK qr_units |
| `status` | `inventory_status` | |
| `created_at`, `updated_at` | timestamptz | |

Constraints:
- **UQ** (`company_id`, `qr_unit_id`) — at most one inventory record per holder and unit.
- **Partial UQ** (`qr_unit_id`) `WHERE status = 'ACTIVE'` — at most one company holds a unit as active inventory at any time.

**18. `inventory_events`** (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `inventory_id` | uuid | FK inventory |
| `company_id` | uuid | FK companies (copied for tenant filtering) |
| `event_type` | `inventory_event_type` | |
| `actor_user_id` | uuid | *nullable*, FK users |
| `created_at` | timestamptz | |

**19. `sales`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `retailer_id` | uuid | FK companies (`RETAILER` only) |
| `qr_unit_id` | uuid | FK qr_units, **UQ** (prevents double sale) |
| `sold_by` | uuid | FK users |
| `sold_at` | timestamptz | default `now()` |

### 3.5 Verification, fraud detection, and OTP (4 tables)

**20. `scan_events`** (append-only; public and customer scans only)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `qr_unit_id` | uuid | *nullable*, FK qr_units (null for INVALID) |
| `company_id` | uuid | *nullable*, FK companies. The unit's manufacturer |
| `source` | `scan_source` | |
| `scan_nonce` | text | *nullable* (null for `IN_APP`), **UQ** |
| `counted` | boolean | |
| `exclusion_reason` | `exclusion_reason` | *nullable* |
| `result_shown` | `scan_result` | |
| `scan_result` | `scan_result` | Recomputed at write time; the only value rules read |
| `device_id_hash` | text | *nullable* |
| `ip_prefix_hash` | text | |
| `location_source` | `location_source` | *nullable* |
| `region_code` | text | *nullable*, FK region_centroids |
| `region_lat` | numeric(5,1) | *nullable*, rounded region-centroid latitude derived from IP; never client coordinates |
| `region_long` | numeric(5,1) | *nullable*, rounded region-centroid longitude derived from IP; never client coordinates |
| `created_at` | timestamptz | |

Indexes: (`qr_unit_id`, `counted`, `created_at`); (`device_id_hash`).
CHECK: `counted = false` exactly when `exclusion_reason` is set.

Staff scans are recorded in shipments, sales and rejections, never here.

**21. `fraud_alerts`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `company_id` | uuid | FK companies. The unit's (or shipment's) owning brand manufacturer |
| `qr_unit_id` | uuid | *nullable*, FK qr_units |
| `shipment_id` | uuid | *nullable*, FK shipments |
| `alert_type` | `alert_type` | |
| `severity` | `severity` | |
| `confidence` | `confidence` | |
| `reason` | text | Always filled in; new evidence is appended |
| `status` | `alert_status` | |
| `disposition` | `alert_disposition` | *nullable* |
| `assigned_to` | uuid | *nullable*, FK users |
| `resolution_reason` | text | *nullable* |
| `detected_at` | timestamptz | |
| `resolved_at` | timestamptz | *nullable* |
| `updated_at` | timestamptz | |

Constraints:
- CHECK `qr_unit_id IS NOT NULL OR shipment_id IS NOT NULL`
- CHECK: `status = 'RESOLVED'` exactly when `disposition`, `resolution_reason` and `resolved_at` are all set
- **Partial UQ** (`qr_unit_id`, `alert_type`) WHERE `status <> 'RESOLVED' AND qr_unit_id IS NOT NULL` — one open alert per unit and type

**22. `fraud_reports`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `qr_unit_id` | uuid | *nullable*, FK qr_units |
| `reported_code_hash` | text | *nullable*, 64-character hex HMAC-SHA256 with a dedicated server secret, over the normalized code. Only when a submitted code doesn't resolve to a unit; raw code is never stored |
| `reporter_phone_hash` | text | peppered HMAC |
| `description` | text | max 2,000 characters |
| `status` | `report_status` | |
| `created_at`, `updated_at` | timestamptz | |

CHECK: `qr_unit_id` and `reported_code_hash` are never both set.

**23. `otp_challenges`**

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `phone_hash` | text | peppered HMAC, indexed |
| `code_hash` | text | |
| `purpose` | `otp_purpose` | |
| `attempts` | integer | default 0, CHECK `0..3` |
| `expires_at` | timestamptz | created + 5 minutes |
| `last_sent_at` | timestamptz | |
| `consumed_at` | timestamptz | *nullable* |
| `consumed_report_id` | uuid | *nullable*, FK fraud_reports (`FRAUD_REPORT` only) |
| `consumed_payload_hash` | text | *nullable*, HMAC-SHA256 with a dedicated server secret of the canonical report request, including the OTP, for same-payload retry detection (`FRAUD_REPORT` only); raw request data is not duplicated here |
| `ip_prefix_hash` | text | |
| `created_at` | timestamptz | |

CHECK: `consumed_report_id` and `consumed_payload_hash` are both null or both set.

### 3.6 Immutable audit, blocklist, and reference data (4 tables)

**24. `unit_status_events`** (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `qr_unit_id` | uuid | FK qr_units, indexed |
| `previous_status` | `unit_status` | *nullable* (first event) |
| `new_status` | `unit_status` | |
| `action` | `unit_action` | |
| `actor_type` | `actor_type` | |
| `actor_user_id` | uuid | *nullable* (SYSTEM) |
| `company_id` | uuid | The acting company; for admin actions, the company acted on |
| `shipment_id` | uuid | *nullable*, FK shipments |
| `sale_id` | uuid | *nullable*, FK sales |
| `reason` | text | *nullable* |
| `created_at` | timestamptz | |

**25. `audit_logs`** (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `actor_user_id` | uuid | *nullable* |
| `actor_type` | `actor_type` | |
| `company_id` | uuid | *nullable* |
| `action` | text | e.g. `QR_PDF_DOWNLOAD`, `BATCH_REVOKE`, `PARTNER_LINK_SUSPEND`, `ADMIN_READ` |
| `entity_type` | text | |
| `entity_id` | uuid | *nullable* |
| `previous_value` | jsonb | *nullable* |
| `new_value` | jsonb | *nullable* |
| `reason` | text | *nullable* (required by the app for admin writes) |
| `created_at` | timestamptz | indexed |

**26. `device_blocklist`**

| Column | Type | Notes |
|---|---|---|
| `device_id_hash` | text | PK |
| `reason` | text | |
| `alert_id` | uuid | FK fraud_alerts |
| `created_by` | uuid | FK users |
| `created_at` | timestamptz | |

**27. `region_centroids`** (seed data)

| Column | Type | Notes |
|---|---|---|
| `region_code` | text | PK |
| `name` | text | |
| `lat` | numeric(7,4) | |
| `long` | numeric(7,4) | |

### 3.7 Not in the database
- `key_versions` (QR keys) and nonce key versions — config plus secret storage.
- Rate-limit and brute-force counters — Redis.
- Bot user-agent and datacenter IP lists — config, updatable without a deploy.

---

## 4. Tenant predicate per table

| Table | Predicate |
|---|---|
| `categories` | Shared reference data: readable by all authenticated users; writable by Platform Admin (`SUPER_ADMIN`, `PLATFORM_OPS`) only |
| `companies` | `id = active_company` |
| `company_members`, `products`, `batches`, `qr_generation_jobs` | `company_id = active_company` |
| `partner_brand_links` | Brand or Partner: `brand_company_id = active_company OR partner_company_id = active_company`. Upstream inviter: `invited_by_company_id = active_company` (read). Approve/reject/suspend/reactivate: `brand_company_id = active_company` only (Admin Ops may reset `REJECTED` links) |
| `partner_invites` | `inviter_company_id = active_company OR brand_company_id = active_company` |
| `qr_units` | Brand Manufacturer: `company_id = active_company`. Current Holder (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`, `RETAILER`): `current_holder_id = active_company` |
| `shipments` | Read: `brand_company_id = active OR sender_company_id = active OR receiver_company_id = active`. Dispatch, cancel: `sender_company_id = active`. Accept: `receiver_company_id = active`. Resolve-lost: `brand_company_id = active` (Manufacturer) |
| `shipment_items`, `shipment_scan_rejections` | Through the parent shipment. Unit IDs on rejections are visible to `brand_company_id` (and Admins) only |
| `inventory`, `inventory_events` | `company_id = active_company` |
| `sales` | `retailer_id = active_company` |
| `scan_events`, `fraud_alerts` | Brand Manufacturer: `company_id = active_company`, read only, limited fields. `company_id IS NULL`: admins only. Intermediaries & retailers: no access |
| `unit_status_events` | `qr_unit_id IN (units where qr_units.company_id = active)` **OR** `unit_status_events.company_id = active` |
| `fraud_reports`, `otp_challenges`, `audit_logs`, `device_blocklist` | Platform roles only (OTP rows: service code only) |
| `users`, `refresh_tokens`, `password_tokens` | `user_id = current_user` |
| `idempotency_records` | `user_id = current_user AND company_id IS NOT DISTINCT FROM active_company` |
| `region_centroids` | Not tenant data |
| **Partner Directory** | ACTIVE Manufacturers see partners linked to their brand (`partner_brand_links`). ACTIVE Intermediaries (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`) may read ACTIVE downstream partners sharing an `ACTIVE` `partner_brand_links` row for the dispatched brand (`id`, `name`, `type`, `city`, `state` only) |

Cross-tenant lookups return 404.

---

## 5. Privileges

| Tables | `pe_app` privileges |
|---|---|
| `unit_status_events`, `scan_events`, `audit_logs`, `inventory_events`, `shipment_scan_rejections` | **INSERT, SELECT only.** No UPDATE, DELETE or TRUNCATE |
| `region_centroids` | SELECT only |
| All other tables (21 tables) | SELECT, INSERT, UPDATE, DELETE |

A test attempts `UPDATE` and `DELETE` on each append-only table as `pe_app` and expects PostgreSQL's `InsufficientPrivilege`.

---

## 6. Integrity summary

- `companies` partial UQ (`gstin`) `WHERE gstin IS NOT NULL` — one company account per GSTIN across brands.
- `partner_brand_links` UQ (`brand_company_id`, `partner_company_id`) — one brand authorization link per brand-partner pair.
- `inventory` UQ (`company_id`, `qr_unit_id`) + partial UQ (`qr_unit_id`) `WHERE status = 'ACTIVE'` — at most one active custody holder per unit at any time.
- `sales` UQ (`qr_unit_id`) — no double sale.
- `qr_units.current_shipment_id` plus the dispatch precondition — at most one active shipment per unit.
- `shipments.brand_company_id` + downstream `tier_rank` validation — single-brand acyclic custody flow.
- Composite FKs — products, batches, units and jobs can never cross companies.
- `batches.generated_units ≤ total_units` — enforced together with reservation under a row lock.
- Partial UQ on open alerts — one open alert per unit and type.
- `scan_events.scan_nonce` UQ — each nonce counts once.
- `idempotency_records` UQ NULLS NOT DISTINCT (`user_id`, `company_id`, `endpoint`, `idempotency_key`) — atomic claim scoped to the active company or platform mode.
