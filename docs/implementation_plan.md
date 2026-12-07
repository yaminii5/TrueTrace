# ProductEnsure — Implementation Plan (Native First → Docker Later)

**Baseline Specs:** [PRD.md](PRD.md) v2.1.3 · [database.md](database.md) v2.1.2 · [api-spec.md](api-spec.md) v1.1.2 · [FRONTEND.md](FRONTEND.md) v1.0.2 · [STATUS.md](STATUS.md)  
**Development Mode (Phases 0–8):** Native Windows local stack (**FastAPI + React/Vite + Local PostgreSQL 18.6**)  
**Production Parity & Pilot (Phase 9+):** Full **Docker** (`postgres`, `redis`, `minio`, `nginx` + `mkcert`, `celery`, cloud R2/S3, `MSG91`) switched via `.env` with **zero business-logic changes**.

---

## Live Phase Progress

| Phase | Scope | Status | Verification Snapshot |
|---|---|---|---|
| **Phase 0** | Host prerequisites, repo layout (`backend/src/productensure/`), `pyproject.toml`, `.env`, docs baseline | **Done** | Local PostgreSQL 18.6 (`127.0.0.1:5432`), Python `3.13.3` venv, Node `v25.8.2`, obsolete 0-byte files removed |
| **Phase 1** | Migration `001_initial_schema` (29 enums, 27 tables, `pe_migrator`/`pe_app`), idempotency, seeders, pure-CSS UI kit | **Done** | `alembic` upgrade/downgrade verified, append-only privilege tests pass, `region_centroids` + `categories` + `--demo` seeded |
| **Phase 2** | Auth, Mobile OTP, `TenantContext` + AST isolation guard, multi-brand partners, onboarding, Admin Core + dev previews | **Done** | `ruff check`, `mypy --strict`, `16/16` backend `pytest` tests, `8/8` frontend `vitest` tests & Vite build green |
| **Phase 3** | Admin categories, Product catalog, Batches, revocation & Unit inspection | **Done** | `ruff check`, `mypy --strict` (56 files), `18/18` backend `pytest` tests, `11/11` frontend `vitest` tests & Vite build green |
| **Phase 4** | Cryptographic QR generation (`qr_crypto`), reservation jobs, ReportLab + `segno` PDFs & signed local storage | **Done** | `ruff check`, `mypy --strict` (61 files), `21/21` backend `pytest` tests, `13/13` frontend `vitest` tests & Vite build green |
| **Phase 5** | Multi-tier Supply Chain Custody (`shipments`, dispatch/accept/cancel, rejections) & Stock 360° | **Done** | `ruff check`, `mypy --strict` (67 files), `23/23` backend `pytest` tests, `17/17` frontend `vitest` tests, live HTTP/DB E2E probe & Vite build green |
| **Phase 6** | Retailer Shelf Inventory & POS Scan-to-Sell Lock | **Done** | `ruff check`, `mypy --strict` (71 files), `24/24` backend `pytest` tests, `tsc --noEmit`, `21/21` frontend `vitest` tests & Vite build green |
| **Phase 7** | Customer Verify Origin (`/v/*` no-JS SSR, beacon, `/app/` PWA, GeoIP & OTP Fraud Reports) | **Done** | `ruff check`, `mypy --strict` (77 files), `25/25` backend `pytest` tests, `21/21` frontend `vitest` tests & Vite build, live Uvicorn HTTP wire probe green |
| **Phase 8** | Fraud Rules Engine, Investigation Queue, Device Blocklist & Manufacturer Read Views | **Done** | `ruff check`, `mypy --strict` (84 files), `26/26` backend `pytest` tests, `25/25` frontend `vitest` tests & Vite build green |
| **Phase 9** | Docker stack (Redis/Celery/MinIO/Nginx+mkcert), Playwright E2E, Print/Camera QA, Load/Pen-Test & Prod Cutover | Pending | — |

---

## Architecture Strategy: Zero-Rewrite `.env` Adapters

To develop smoothly on Windows today without Docker while keeping [PRD.md](PRD.md), [database.md](database.md), and [api-spec.md](api-spec.md) 100% intact, Phases 1–8 build behind five config-driven interfaces:

| Capability | Phases 0–8 (Local FastAPI + React + Postgres) | Phase 9+ (Docker / Staging / Prod) | `.env` Toggle |
|---|---|---|---|
| **Database** | Local Windows **PostgreSQL 15+** (`citext`, `pe_migrator`, `pe_app`) | Postgres container / Managed RDS | `DATABASE_URL`, `MIGRATOR_DATABASE_URL` |
| **Cache & Rate Limits** | `InMemoryCacheBackend` (single-process TTL cache & sliding counters for dev) | `RedisCacheBackend` (`redis://...`) | `CACHE_BACKEND=memory\|redis` |
| **Async QR Jobs & Cleanup** | `BackgroundTaskJobRunner` (FastAPI `BackgroundTasks` running the worker service cleanly on Windows) | `CeleryJobRunner` (Linux Celery worker + Beat) | `JOB_RUNNER=background\|celery` |
| **QR PDF Object Storage** | `LocalDiskStorageProvider` (`backend/.local_storage/` + HMAC-signed `<= 5 min` download URL endpoint) | `S3StorageProvider` (`boto3` MinIO / Cloudflare R2 / AWS S3) | `STORAGE_BACKEND=local\|s3` |
| **SMS / OTP Delivery** | `ConsoleSMSProvider` (console logs + `dev_otp` helper preview in `ENVIRONMENT=dev` + `DEV_EXPOSE_OTP=true`) | `MSG91Provider` (India DLT live templates) | `SMS_PROVIDER=console\|msg91` |
| **Email / Invite Links** | `ConsoleEmailProvider` (console logs + `dev_invite_url` preview in `ENVIRONMENT=dev` + `DEV_EXPOSE_OTP=true`) | SMTP / Transactional Email Provider | `ENVIRONMENT` + `DEV_EXPOSE_OTP` |
| **Origins & Cookies** | Vite `/api` proxy (`http://127.0.0.1:5173` → `:8000`) + FastAPI Verify (`http://127.0.0.1:8000`), `COOKIE_SECURE=false` | Nginx + HTTPS `app.`, `api.`, `verify.`, `COOKIE_SECURE=true` | `VERIFY_ORIGIN`, `ALLOWED_B2B_ORIGIN`, `COOKIE_SECURE` |

### Non-Negotiable Guardrails (All Phases)
Never introduce rejected patterns from [STATUS.md §5](STATUS.md#5-rejected--do-not-reintroduce) or [PRD.md §12](PRD.md):
- **No Tailwind CSS** (`globals.css` + CSS Modules mirroring `portal.css`), **no native mobile apps**, **no single SPA mixing `verify` and `app`**.
- **No external CDN fonts or inline `<script>`** on `/v/*` (CSP `default-src 'self'`; self-host `DM Sans` & `DM Mono`).
- **No `"fake"`, `"counterfeit"`, or `ALREADY_SOLD` warnings** to customers; no retailer/supplier/distributor/dealer names, cities, sale dates, unit statuses, or unit IDs in customer responses.
- **No `shop_photo_key` upload**, **no manual `stock-update`**, **no `dealer/returns` or `supplier/shortage`**, **no blockchain**, **no `429` on `/v/*` or `/api/v1/verify`**.
- **No `dev_otp` or `dev_invite_url` outside `ENVIRONMENT=dev` + `DEV_EXPOSE_OTP=true`**, preserving strict non-enumeration in `test`, `staging`, and `prod`.
- **Canonical 5-tier order everywhere:** `MANUFACTURER (1) < DISTRIBUTOR (2) < SUPPLIER (3) < DEALER (4) < RETAILER (5)`.

---

## Execution Roadmap

```text
[Phase 0: Local Prerequisites (Postgres 15+, Python, npm) & Repo Restructure]  [DONE]
   ▼
[Phase 1: Native Foundation — Migration 001 (29 Enums, 27 Tables), Adapters, Seed, React UI Kit]  [DONE]
   ▼
[Phase 2: Auth, Tenant Isolation, Delegated Onboarding & Admin Core]  [DONE]
   ├───► [Phase 3: Categories, Products, Batches & Unit Inspection]  [DONE]
   │        ▼
   │     [Phase 4: QR Crypto, Reservation Jobs, ReportLab+segno PDFs & Local Signed Storage]  [DONE]
   │        ▼
   │     [Phase 5: Multi-Tier Supply Chain Custody & Stock 360°]  [DONE]
   │        ▼
   │     [Phase 6: Retailer Shelf Inventory & POS Scan-to-Sell Lock]  [DONE]
   │        │
   └───► [Phase 7: Customer Verify (/v/* SSR, Beacon, /app/ PWA, GeoIP & OTP Fraud Reports)]  [DONE]
            ▼
         [Phase 8: Fraud Engine, Investigation Queue, Device Blocklist & Brand Read Views]  [DONE]
            ▼
         [Phase 9: Dockerization (Redis/Celery/MinIO/Nginx+mkcert), Playwright E2E, QA & Prod Cutover]
```

---

## Phase 0 — Local Prerequisites & Repository Restructure *(Done)*

### 0.1 Host Prerequisites
1. Local **PostgreSQL 18.6** running on `127.0.0.1:5432` with `productensure` DB created.
2. Python `3.13.3` virtual environment (`backend/.venv`) with `requires-python = ">=3.12"` in [../backend/pyproject.toml](../backend/pyproject.toml).
3. Node `v25.8.2` + `npm` (`pnpm` not needed).
4. Self-hosted `@fontsource/dm-sans` and `@fontsource/dm-mono` fonts bundled locally; prototype tokens mapped into pure CSS.
5. *(Parallel Lead-Time Prep)* Begin **MSG91 India DLT** registration (Entity, Sender ID, 3 OTP templates) and acquire MaxMind `GeoLite2-City.mmdb` ahead of Phase 9.

### 0.2 Repo Restructure & Config Contracts
- Removed obsolete 0-byte rejected files (`frontend/tailwind.config.ts`, `docs/design.md`, `docs/workflow.md`, `docs/api-spec.yaml` — OpenAPI spec will be generated from FastAPI in CI).
- Normalized layout: `backend/src/productensure/`, `infra/docker-compose.yml` reserved for Phase 9, [../backend/.env.example](../backend/.env.example), root [../Makefile](../Makefile), [../README.md](../README.md), and CI skeleton.

---

## Phase 1 — Native Foundation: Migration 001, Adapters, Seed & React UI Kit *(Done)*

### 1.1 Postgres Roles & Migration 001 (`backend/alembic/`)
- Database roles via `backend/scripts/init_db_roles.sql`: schema owner **`pe_migrator`** and least-privilege app role **`pe_app`**.
- **Migration `001_initial_schema` ([database.md §1.1 & §3.0](database.md)):**
  1. `CREATE EXTENSION IF NOT EXISTS citext;`
  2. All **29 PostgreSQL enums**.
  3. All **27 tables** in strict FK topological order **`Tier 1` → `Tier 8`**, composite FKs, `CHECK` constraints, `UNIQUE NULLS NOT DISTINCT` (`idempotency_records`), and partial unique indexes (`companies.gstin`, `inventory.qr_unit_id`, `fraud_alerts`).
  4. Exact least-privilege grants for `pe_app`: `INSERT, SELECT` only on 5 append-only tables (`unit_status_events`, `scan_events`, `audit_logs`, `inventory_events`, `shipment_scan_rejections`), `SELECT` only on `region_centroids`, and CRUD on the remaining 21 tables.
  5. Verified downgrade & re-upgrade path.

### 1.2 Backend Core, Models & Idempotency (`backend/src/productensure/`)
- `core/`: `config.py`, `database.py`, `errors.py` (RFC 9457 `application/problem+json` catalog), `logging.py`, `cache.py` (`InMemoryCacheBackend`), `jobs.py` (`BackgroundTaskJobRunner`).
- `models/`: All 27 ORM models (`auth.py`, `tenancy.py`, `catalog.py`, `supply_chain.py`, `verification.py`, `audit.py`).
- `services/idempotency.py`: Atomic `PROCESSING` claim, `rfc8785` canonical hashing, 60s stale reclaim, replay + deterministic `Location`, savepoint/error handling, `24h` cleanup.
- `api/ops.py`: `/healthz`, `/readyz`, `/metrics`.

### 1.3 Seed Scripts & React Pure-CSS Foundation
- [../backend/scripts/seed.py](../backend/scripts/seed.py): Seeds `region_centroids`, initial `categories`, and `--demo` 5-tier dataset (`admin@productensure.local` + Manufacturer → Distributor → Supplier → Dealer → Retailer).
- `frontend/`: `package.json`, `tsconfig.json` (`strict: true`), `vite.config.ts` (`/api` proxy to `127.0.0.1:8000`), `globals.css` (`<= 760px` mobile drawer), reusable UI primitives (`Button`, `Card`, `KPICard`, `Badge`, `DataTable`, `Callout`, `AlertRow`, `StockProgress`, `ChainStrip`, `Timeline`, `AppShell`, `PubShell`), and in-memory API/auth client.

---

## Phase 2 — Auth, Tenant Isolation, Delegated Onboarding & Admin Core *(Done)*

### 2.1 Auth, OTP, Cache Throttling & `TenantContext`
- **Auth & Tokens:** Argon2id hashing, min 12 chars + breached-password blocklist (`422 PASSWORD_TOO_WEAK`), access JWT (`15m`: `{sub, cid, prole, jti, exp}` with **no `company_role` claim**), `5m` `login_ticket`, `30d` rotating `pe_refresh` cookie (`HttpOnly; SameSite=Strict; Path=/api/v1/auth`) with reuse family revocation, origin alignment for `http://127.0.0.1:5173` and `http://localhost:5173`.
- **SMS / Email & Dev Previews:** `ConsoleSMSProvider` & `ConsoleEmailProvider` (plus `MSG91Provider` stub); E.164 normalization, peppered HMAC hashes, `5m` OTP TTL, `60s` cooldown, 3 attempts, 5/phone/day, 20/prefix/hr; login throttling (`10`/account/15m, `50`/IP/15m). `dev_otp` and `dev_invite_url` exposed **only** in `ENVIRONMENT=dev` + `DEV_EXPOSE_OTP=true`. `NormalizedEmail` supports `.local` demo domains in `dev`/`test` while preserving full RFC validation.
- **`TenantContext` & Isolation:** `get_current_user` (`<= 30s` `(sub, cid)` cache), `require_tenant` + `COMPANY_SUSPENDED` enforcement; AST/CI isolation tests verify tenant endpoints never query DB directly outside `repositories/tenancy_repo.py`.

### 2.2 APIs (`api-spec §1`, `§2`, `§9`) & Frontend Screens
- **Auth (`§1.1–1.10`):** `/auth/login`, `/auth/otp/{request,verify}`, `/auth/select-company`, `/auth/refresh`, `/auth/logout`, `/auth/password/{forgot,reset}`, `/me`, `/companies/current`.
- **Members, Partners & Self-Onboarding (`§2.1–2.14`):** `/company/members` (`LAST_ADMIN` guard), `/categories`, `/partners` directory & tier validation, GSTIN/contact shop deduplication, `/partners/{id}/{approve,reject,suspend,reactivate}` (brand-link isolation + terminal `REJECTED`), `/partner-invites`, `/onboarding/{otp,retailer}`.
- **Admin Core (`§9.1–9.6, §9.18, §9.22–9.25`):** Platform role matrix enforcement (`SUPER_ADMIN` only on `/admin/staff`), explicit audit `reason` on writes + auto-audited reads, `/admin/companies`, global suspend/reactivate, `clear-rejected`, `/admin/audit-logs`.
- **Frontend UI:** `LoginPage` (Password + Mobile OTP tabs with `DevOtpBanner`, zero demo-bypass buttons), `SelectCompanyPage`, `ForgotPasswordPage`, `ResetPasswordPage`, `RetailerOnboardingPage` (with `DevOtpBanner`), `AdminDashboardPage`, `AdminCompaniesPage` (with `Invite Member` + `DevInviteBanner`), `AdminStaffPage`, `AdminAuditLogsPage`, `TeamSettingsPage`, `PartnersPage`, and tier portals (`/manufacturer`, `/custody`, `/retailer`) with `COMPANY_SUSPENDED` notice.

### 2.3 Verification Gate
- `ruff check src scripts tests` and `mypy --strict src scripts` clean; `16/16` backend pytest unit & integration tests passing; `tsc --noEmit`, `8/8` Vitest tests, and Vite build passing (Playwright deferred to Phase 7/9).

---

## Phase 3 — Categories, Product Catalog, Production Batches & Unit Inspection *(Done)*

### 3.1 Backend Endpoints
- **Categories ([api-spec §9.19–9.21](api-spec.md)):** `GET/POST [I]/PATCH /api/v1/admin/categories` (`Ops` writes audited with `reason`).
- **Products (`§3.1–3.5`):** `GET/POST [I]/GET{id}/PATCH/DELETE /api/v1/products` (`category_id`, `pack_size`, `mrp`, `consumer_helpline`, `409 SKU_EXISTS`, `409 HAS_BATCHES`).
- **Batches (`§3.6–3.9`):** `GET/POST [I]/GET{id} /api/v1/batches` (`409 BATCH_EXISTS`, `exp_date >= mfg_date`), `POST [I] /api/v1/batches/{id}/revoke` (`CA` only, single row update + audit log, `0` `unit_status_events` rows).
- **Units (`§4.1–4.4`, `§9.7–9.8`):** `GET /api/v1/units`, `GET /api/v1/units/{id}` (`effective_status`, `expired`, hidden `current_shipment_id` for holders, chronological `history[]`), `POST /api/v1/units/lookup`, `POST [I] /api/v1/units/{id}/revoke`, plus Admin `GET/POST [I] /admin/companies/{cid}/units/{uid}(/revoke)`.

### 3.2 Frontend Screens
- `AdminCategoriesPage`, `ManufacturerProductsPage`, `ManufacturerBatchesPage` (CRUD, batch revocation confirmation modal, unit lookup & `Timeline` history drawer).

### 3.3 Exit Gate & Verification
- Composite FK DB tests confirm batches cannot reference cross-tenant products; batch revocation tests verify units effectively evaluate to `REVOKED` without per-unit row rewrites.

---

## Phase 4 — Cryptographic QR Generation, Background Jobs & PDF Storage *(Done)*

### 4.1 QR Crypto, PDF Renderer & `StorageProvider`
- **`services/qr_crypto.py`:** Config-loaded `key_versions` ring (`ACTIVE`, `RETIRED`, `COMPROMISED`; never stored in DB/logs/PDFs). Generates `https://verify.productensure.com/v/{kv}.{token}.{sig}` (128-bit Base62 token + 128-bit Base62 HMAC-SHA256 over `pe1|{kv}|{token}`). Constant-time 6-step verification parser.
- **`services/pdf_labels.py`:** Pure-Python **ReportLab + `segno`** label generator (`A4_4x10`, `THERMAL_50x25`, `THERMAL_38x25`, `CUSTOM` with `label_config`), always printing `SKU` + `Batch Number` (and optional `show_product_name`) below QR; raw token text never printed separately.
- **`services/storage.py` (`StorageProvider`):**
  - `LocalDiskStorageProvider` (Phases 4–8): writes PDFs under `backend/.local_storage/` and returns HMAC-signed short-lived (`<= 5 min`) local download URL served by FastAPI (`410 PDF_EXPIRED` when deleted/expired).
  - `S3StorageProvider` (Phase 9+): `boto3` presigned URLs for MinIO/R2/S3.

### 4.2 Reservation Endpoints & Worker Logic ([api-spec §5.1–5.4](api-spec.md))
- `POST [I] /api/v1/batches/{batch_id}/qr-jobs`: `FOR UPDATE` lock on `batches`, atomic reservation (`generated_units + requested_units <= total_units`, else `422 UNITS_EXCEED_BATCH`), rejects revoked batches (`409 ALREADY_REVOKED`), returns `202` + `Location`, enqueues worker via `JobRunner` (`BackgroundTaskJobRunner` locally).
- **Worker execution:** Mints `qr_units` (`SHA-256(token)`, `MANUFACTURED`, `current_holder_id = mfr`) + `GENERATE` `unit_status_events`, renders PDF, uploads via `StorageProvider` (`pdf_expires_at = now + 30d`), updates `COMPLETED`. On failure: refunds unminted reservation (`batches.generated_units -= (requested_units - progress)`).
- `GET /qr-jobs/{job_id}`, `GET /qr-jobs/{job_id}/pdf` (`302` signed URL `<= 5 min`, audited `QR_PDF_DOWNLOAD`, `409 JOB_NOT_COMPLETED`, `410 PDF_EXPIRED`), `POST [I] /qr-jobs/{job_id}/confirm-printed` (immediate deletion + expiry sweep utility).

### 4.3 Frontend (`ManufacturerBatchesPage` / QR Panel)
- QR job creation form (`requested_units`, `label_format`, `CUSTOM` mm dims, `show_product_name`), live status polling, **non-reprint warning modal** before download, and `Confirm Printed` control.

### 4.4 Exit Gate & Verification
- Concurrent Postgres reservation race test confirms `generated_units <= total_units`; failed-job refund test; `RETIRED`/`COMPROMISED` key tests; ReportLab PDF generation & scannable QR verification; `410 PDF_EXPIRED` & audit log tests.

---

## Phase 5 — Multi-Tier Supply Chain Custody & Stock 360° *(Done)*

### 5.1 Custody Engine & Shipments ([api-spec §6](api-spec.md), `§7.1–7.2`, `§3.10`, `§9.9`)
- **`POST [I] /api/v1/shipments` (6.2 — `Mfr | Dst | Sup | Dlr`):**
  - Supports mutually exclusive `qr_codes[]` (`<= 5,000`) or `batch_id` + `count` (`<= 5,000`, row-locked `ORDER BY created_at ASC, id ASC`).
  - Validates under `id`-ordered locks: active sender/receiver (`422 RECEIVER_NOT_ACTIVE`), strict `sender.tier_rank < receiver.tier_rank` (`422 INVALID_TIER_DIRECTION` — blocks backward, same-tier, and `RETAILER` dispatch), single brand (`422 MIXED_BRAND_SHIPMENT`), active `partner_brand_links` (`403 BRAND_LINK_*`), held status & unrevoked batch (`409 UNITS_NOT_AVAILABLE` / `INSUFFICIENT_UNITS`).
  - Moves units → `IN_TRANSIT`, sets `current_shipment_id`, creates `shipments` + `shipment_items`, appends `DISPATCH` `unit_status_events`, and deactivates intermediary sender's `inventory` (`DISPATCHED` event).
- **`GET /shipments`, `GET /shipments/{id}`, `POST [I] /shipments/{id}/cancel` (6.1, 6.3, 6.4):** Cancel restores `MANUFACTURED` (brand) or `IN_CUSTODY` + `ACTIVE` `inventory` (`RESTOCKED` event).
- **`POST [I] /api/v1/shipments/{id}/accept` (6.5 — `Dst | Sup | Dlr | Rtl`):**
  - Locks shipment then units in `id` order; enforces `ACTIVE` receiver, active `partner_brand_links`, and `DISPATCHED` status.
  - Deduplicates repeated codes at first index; requires `confirm_missing: true` when any item unscanned (`422 MISSING_NOT_CONFIRMED`).
  - Matching units → `IN_CUSTODY` or `AT_RETAILER`, upserts `ACTIVE` `inventory` (`RECEIVED` event); unscanned → `MISSING` (`MARK_MISSING`); non-matching/invalid → `shipment_scan_rejections` (`INVALID_CODE`, `ALREADY_IN_SHIPMENT`, `WRONG_STATUS`, `FOREIGN_UNIT`, `ALREADY_HELD`) + raises `UNEXPECTED_UNIT_IN_DELIVERY` alerts (`HIGH` for `INVALID_CODE`, `MEDIUM` for others, none for `ALREADY_HELD`).
- **Missing Resolution, Rejections, Inventory & Stock 360°:**
  - `POST [I] /shipments/{id}/items/{uid}/resolve-lost` (6.6, Brand/Admin), `POST [I] /admin/companies/{cid}/shipments/{id}/items/{uid}/resolve-found` (9.9, Admin Ops), `GET /shipments/{id}/rejections` (6.7), `GET /inventory` (7.1), `GET /inventory/summary` (7.2 — `available_qty`, `reserved_qty`, `total_qty`), `GET /stock-360` (3.10).

### 5.2 Frontend Screens
- Shared `ScannerInput` (`BarcodeDetector` + USB HID keyboard-wedge/paste entry) & `scanBuffer.ts` (`sessionStorage` scan buffer + `Idempotency-Key` rotation per `shipment_id`), plus `AcceptPage` (`confirm_missing` prompt & rejection breakdown).
- Shared `ShipmentsPage` & `DispatchPanel` (`/manufacturer/shipments`, `/custody/shipments`, `/custody/dispatch`, `/retailer/shipments`) with details modal, scan rejections (`qr_unit_id` masked for non-brand), `Cancel`, and Mfr `Resolve Lost`.
- Manufacturer: `Stock360Page` (`/manufacturer/stock-360` with `ChainStrip` + `StockProgress` + unit lookup) and updated `TierHomePage` / `PortalLayout` / `router.tsx`.
- Custody & Retailer Holders: `InventoryPage` (`/custody/inventory`, `/retailer/inventory` showing FEFO batch summary ordered `exp_date ASC` + serialized inventory ledger).

### 5.3 Exit Gate & Verification
- `test_phase5_five_tier_e2e_fefo_discrepancies_alerts_and_concurrency` & `test_phase5_revoked_in_transit_stays_revoked_and_authorized_brands`: 200-unit 5-tier custody chain (`Mfr → Dst → Sup → Dlr → Rtl`), direct hop (`Mfr → Rtl`), cancel+restock, FEFO ordering & `reserved_qty`, concurrent dispatch race (`201 + 409`), discrepancy `MISSING_NOT_CONFIRMED` -> `confirm_missing=true`, all 5 rejection reasons + `FraudAlert` rows, brand-only `qr_unit_id`, `resolve-lost`, admin `resolve-found`, revoked-in-transit preservation across accept/cancel, `/partners/brands` discovery, and brand-link suspension isolation.
- `ruff check src scripts tests`, `mypy --strict src scripts` (67 files), `23/23` backend `pytest` tests, live Vite+FastAPI+Postgres QA probe, `tsc --noEmit`, `17/17` frontend `vitest` tests (`--maxWorkers=1`), and Vite build all pass cleanly.

---

## Phase 6 — Retailer Shelf Inventory & POS Scan-to-Sell Lock *(Done)*

### 6.1 Backend POS Service ([api-spec §7.3–7.4](api-spec.md))
- `POST [I] /api/v1/sales` (Retailer `CA, MG, ST` only; non-retailers → `403 COMPANY_TYPE_FORBIDDEN`): validates/locks unit (`SalesRepository`), checks active retailer + active `partner_brand_links` (`BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED`) + `AT_RETAILER` ownership + unrevoked batch/unit (`UNIT_REVOKED`), inserts `sales` (`UNIQUE(qr_unit_id)` maps race violations to `409 ALREADY_SOLD`), updates unit → `SOLD`, writes `SELL` `unit_status_events`, marks `inventory` `INACTIVE` + `SOLD` `inventory_events`, and returns `201` + `Location: /api/v1/sales/{id}` (`SaleResponse` with nested brand/batch/product/MRP metadata).
- `GET /api/v1/sales?from&to`: Keyset cursor-paginated sales ledger ordered `sold_at DESC, id DESC`, supporting both `YYYY-MM-DD` date strings and ISO-8601 UTC timestamps (`from`/`to` range validation).

### 6.2 Frontend Retailer Portal (`SCR-RTL-01..04`)
- Extended shared `ScannerInput` (`singleMode` for USB HID Enter, camera `BarcodeDetector`, and pasted verify URL normalization) plus `SaleRecord` types and `/retailer/pos` & `/retailer/sales` navigation in `PortalLayout`, `TierHomePage`, and `router.tsx`.
- Built `POSPage` (`/retailer/pos`: scan-to-sell checkout, session billing KPIs, `SOLD` receipt callout, distinct `ALREADY_SOLD` / `UNIT_REVOKED` / `BRAND_LINK_SUSPENDED` / `UNIT_NOT_IN_INVENTORY` alerts, shift ledger) and `SalesHistoryPage` (`/retailer/sales`: `from`/`to` date filter, paginated sales table, mobile drawer compatibility).

### 6.3 Exit Gate & Verification
- `test_phase6_pos_sales_concurrency_isolation_and_history`: two-thread concurrent POS sale race → strictly `1 × 201` + `1 × 409 ALREADY_SOLD` (`1` `Sale` row), multi-brand suspension isolation, `BRAND_LINK_REJECTED`, unit/batch `UNIT_REVOKED`, `UNIT_NOT_IN_INVENTORY`, `COMPANY_SUSPENDED` kill-switch, idempotency replay, Stock 360° `sold` increment, and `GET /api/v1/sales?from&to` ordering + pagination.
- `phase6.test.tsx`: POS URL normalization + `SOLD` checkout, `ALREADY_SOLD`/`UNIT_REVOKED`/`BRAND_LINK_SUSPENDED`/`UNIT_NOT_IN_INVENTORY` callouts, `SalesHistoryPage` cursor pagination & date filter, `375×812` mobile drawer toggle & manufacturer route guard.
- `ruff check src scripts tests`, `mypy --strict src scripts` (71 files), `24/24` backend `pytest` tests, `tsc --noEmit`, `21/21` frontend `vitest` tests (`--maxWorkers=1`, 6 files), and Vite build all pass cleanly.

---

## Phase 7 — Customer Verify Origin (`/v/*` SSR, Beacon, `/app/` PWA & OTP Reports) *(Done)*

### 7.1 Public Security, Device Cookie, Nonce, GeoIP & Classification
- Implemented in [`public_security.py`](file:///e:/workspace2/TrueTrace/backend/src/productensure/services/public_security.py), [`verify_repo.py`](file:///e:/workspace2/TrueTrace/backend/src/productensure/repositories/verify_repo.py), and [`verify.py`](file:///e:/workspace2/TrueTrace/backend/src/productensure/services/verify.py):
  - **Origin Guard (`§10.3–10.6`):** Enforces exact configured `VERIFY_ORIGIN` + `Sec-Fetch-Site == same-origin` (`403 ORIGIN_REJECTED`, zero writes when missing/mismatched).
  - **`pe_device` & Scan Nonce:** Server-issued HMAC-signed 128-bit cookie (`HttpOnly; SameSite=Lax; Path=/; Max-Age=31536000; Secure=${COOKIE_SECURE}`) ignoring any client IDs, paired with signed `pe2|{nkv}|{token_hash or INVALID}|{result_shown}|{issued_at}|{rand}` nonces (`10m` life + `5m` skew) across configured `NONCE_KEYS_JSON` key ring.
  - **Limits, Classification (`PRD §5.7–5.8`) & Offline GeoIP:** Enforces per-IP/prefix GET/cookie/invalid/in-app counters via `CacheBackend` (**never `429`** on `/v/*` or `/api/v1/verify`) with Prometheus alarm metrics (`/metrics`), classification order (`OVER_RATE_LIMIT` → `NO_DEVICE` → `BOT_USER_AGENT` → `DATACENTER_IP` → 10m `DUPLICATE_WINDOW` → `counted=true`), and offline `GeoLite2-City.mmdb` coarse `RegionCentroid` resolution (graceful `null` in dev without raw IP storage).

### 7.2 Public Endpoints, No-JS SSR, Customer PWA & Reports ([api-spec §10](api-spec.md))
- **SSR Verify & Legal Pages ([`public_html.py`](file:///e:/workspace2/TrueTrace/backend/src/productensure/api/public_html.py), [`verify/`](file:///e:/workspace2/TrueTrace/backend/src/productensure/verify/templates/)):** `GET /v/{path}` & `HEAD /v/{path}` always return `200` with zero DB writes, strict `default-src 'self'` CSP, `no-store, private`, `noindex, nofollow`, generic `og:*` metadata, exact PRD §5.1–5.2 banner wording (`VERIFIED`, `VERIFIED_WARNING`, `EXPIRED`, `REVOKED`, `INVALID`), safe package card, self-hosted DM Sans/DM Mono `.woff2` fonts, visibility-gated `verify-beacon.js` (`1500ms` timer while visible), `/report` two-step OTP UI (`report.js`), and `/privacy` with `pe_device` & MaxMind CC BY-SA 4.0 attribution.
- **Public API & PWA ([`public_verify.py`](file:///e:/workspace2/TrueTrace/backend/src/productensure/api/v1/public_verify.py)):** `POST /api/v1/scan-events` (`204`, recomputes live DB `scan_result`, `UNIQUE(scan_nonce)` dedup + `>50/min/IP` replay alarm), `POST /api/v1/verify` (`200`, `IN_APP`, never leaks internals), `/app/` PWA (`manifest.webmanifest`, `sw.js` static shell cache bypassing `/v/*` & `/api/*`, local decode-first `BarcodeDetector` + client-only blur/brightness check in `pwa-scanner.js`), and `POST /api/v1/fraud-reports/otp` + `POST /api/v1/fraud-reports` (same-payload retry fingerprint, unknown code HMAC hash, no 404, 3 wrong attempts lockout, 5/phone/day limit).

### 7.3 Exit Gate & Verification
- `test_phase7_verify_ssr_beacon_classification_ratelimits_geoip_and_otp_reports`: covers all 5 SSR banners + `>128` char `200`, `HEAD`, zero GET DB writes, CSP/anti-leak checks, `ORIGIN_REJECTED`, `INVALID_NONCE` tamper/expiry, live revocation between GET and beacon, `UNIQUE(scan_nonce)` + `>50/min/IP` replay alarm, all classification exclusions (`NO_DEVICE`, `BOT_USER_AGENT`, `DATACENTER_IP`, `DUPLICATE_WINDOW`, `OVER_RATE_LIMIT`), non-429 rate-limit behavior, GeoIP fallback & `IN-MH-BOM` centroid mapping, and OTP fraud-report retry/lockout/daily cap.
- `ruff check src scripts tests`, `mypy --strict src scripts` (77 files), `25/25` backend `pytest` tests, `tsc --noEmit`, `21/21` frontend `vitest` tests (`--maxWorkers=1`, 6 files), Vite build, and live Uvicorn HTTP wire probe all pass cleanly (headful Playwright / Chrome DevTools visual JS-off run deferred to Phase 9 when Chrome remote debugging / Playwright is attached).

---

## Phase 8 — Fraud Engine, Investigation Queue, Blocklist & Brand Read Views *(Done)*

### 8.1 Fraud Rules Engine (`services/fraud_rules.py`)
- Evaluates only `scan_events` where `counted = true` AND `device_id_hash NOT IN (device_blocklist)`.
- Implements configurable rules (`PRD §6.2`):
  1. **`MULTI_DEVICE` (`HIGH`):** `SOLD` unit with `>= 3` distinct `device_id_hash` AND `>= 2` distinct `ip_prefix_hash` in 24h.
  2. **`IMPOSSIBLE_TRAVEL` (`MEDIUM`, `LOW` confidence):** 2 counted scans `>= 500 km` apart in `< 2h` via `region_centroids`.
  3. **`SCANNED_MISSING_UNIT` (`HIGH`):** Counted scan on `MISSING` unit.
  4. **`SCANNED_PRE_RETAIL_UNIT` (`MEDIUM`):** Counted scan on `MANUFACTURED`, `IN_TRANSIT`, or `IN_CUSTODY`.
- Upserts into `fraud_alerts` under Partial UQ (`qr_unit_id`, `alert_type`) `WHERE status <> 'RESOLVED'` — appends structured evidence to `reason`.

### 8.2 Admin Investigation, Blocklist & Manufacturer Read Views
- **Admin ([api-spec §9.10–9.17](api-spec.md)):** `GET /admin/alerts`, `GET /admin/alerts/{id}`, `GET /admin/alerts/{id}/scans` (`Fraud`), `PATCH /admin/alerts/{id}` (`DETECTED → INVESTIGATING → RESOLVED`; `ATTACK_MANUFACTURED` verifies & blocks `block_device_hashes` in `device_blocklist`, clearing `VERIFIED_WARNING` and past/future rule impact), `GET /admin/device-blocklist`, `POST [I] /admin/device-blocklist/{hash}/unblock`, `GET/PATCH /admin/fraud-reports`.
- **Manufacturer (`§8.1–8.3`):** `GET /api/v1/alerts`, `GET /api/v1/alerts/{id}` (no `reason` or `disposition`), `GET /api/v1/scan-events` (region code only; strips `device_id_hash`, `ip_prefix_hash`, `exclusion_reason`).
- **Frontend:** `AdminAlertsPage`, `AdminAlertDetailPage`, `AdminBlocklistPage`, `AdminFraudReportsPage`, `ManufacturerAlertsPage`.

### 8.3 Exit Gate & Verification
- `PRD §10` "Fraud and reports" suite passes: 3 devices on 1 prefix (no alert) vs 2+ prefixes, `IMPOSSIBLE_TRAVEL` distance & LOW confidence, `ATTACK_MANUFACTURED` device validation (`422 DEVICE_NOT_IN_ALERT`) + warning clearance, invalid transitions `409`, Manufacturer redaction checks.

---

## Phase 9 — Containerization (Docker), Pilot QA, Load/Pen-Test & Prod Cutover

> Now flip `.env` switches from local dev adapters to containerized & cloud production backends — **with zero application code rewrites**.

### 9.1 Full Container Stack & HTTPS Multi-Origin Parity (`infra/`)
- Finalize `infra/docker-compose.yml` (`postgres:15+`, `redis:7`, `minio`, `backend`, `celery-worker`, `celery-beat`, `frontend`, `nginx`), generate `mkcert` certs for `verify.localhost`, `app.localhost`, `api.localhost`.
- Switch `.env` adapters: `CACHE_BACKEND=redis`, `JOB_RUNNER=celery`, `STORAGE_BACKEND=s3`, `COOKIE_SECURE=true`, `ALLOWED_B2B_ORIGIN=https://app.localhost`, `VERIFY_ORIGIN=https://verify.localhost`.
- Verify full multi-origin browser parity: `pe_device` `SameSite=Lax; Secure` on `verify.`, `pe_refresh` `SameSite=Strict; Secure` across `app.` → `api.`, CSP `default-src 'self'`, and Nginx blocking external access to `/readyz` and `/metrics`.

### 9.2 Physical Print/Camera QA, Pen-Test & Load Benchmarks (`PRD §9.9`)
- **Physical QR QA:** Print real `A4_4x10`, `THERMAL_50x25`, and `THERMAL_38x25` label sheets; test native iOS Camera, Android Google Lens, WhatsApp browser, `/app/` PWA, and USB HID scanners.
- **Security & Pen-Test (`tests/eval/`, `SECURITY.md`, `docs/adr/`):** Manufactured-device attack test (`0` counted devices), brute-force invalid-code rate/alarm check, `COMPROMISED` QR key drill (`REVOKED` not `INVALID`), OpenAPI CI drift generation (`docs/api-spec.yaml`).
- **Load Testing (k6 / Locust):** Parallel 5,000-unit Celery QR PDF jobs + MinIO/R2 upload; `< 1.5s` p95 on `GET /v/{path}` under `> 600 req/min` prefix CGNAT traffic; bulk `5,000`-unit dispatch/accept and concurrent POS `/sales`.

### 9.3 Cloud Provisioning & DLT Cutover (`infra/main.tf`, `infra/variables.tf`)
- Provision managed PostgreSQL 15+, Redis, Cloudflare R2 / AWS S3 private buckets (30d backup lifecycle), Cloudflare WAF rules, and Prometheus alerts (`invalid > 30/min/IP`, `replay > 50/min/IP`).
- Mount licensed `GeoLite2-City.mmdb`, switch `SMS_PROVIDER=msg91` with approved India DLT Sender ID & templates, seed production `region_centroids` + `categories` + initial `SUPER_ADMIN`, test backup/restore, and sign off every `PRD §10` acceptance gate.
