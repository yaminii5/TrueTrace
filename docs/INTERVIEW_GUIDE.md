# ProductEnsure (TrueTrace) — Complete Interview Preparation Guide

> **Purpose:** End-to-end technical and architectural reference for explaining **ProductEnsure (TrueTrace)** in backend, full-stack, security, and system-design interviews. Every detail below is grounded directly in the repository implementation.

---

## 1. Elevator Pitch

### 30-Second Version
> *"ProductEnsure (TrueTrace) is a multi-tenant B2B2C product traceability and anti-counterfeit platform. Manufacturers generate cryptographically signed, serialized QR codes (with optional Copy-Detection Pattern microtextures), pack them into hierarchical containers (`INNER_BOX → MASTER_CARTON → PALLET → CONTAINER`), and track unit-level custody across a flexible 5-tier supply chain (`MANUFACTURER → DISTRIBUTOR → SUPPLIER → DEALER → RETAILER`) all the way to POS sale. Consumers scan on a zero-JS mobile web page with no app required, while an automated fraud rules engine detects cloning, impossible travel, missing-unit scans, and pre-retail leaks behind the scenes."*

### 2-Minute Version (Problem → Solution → Engineering Highlights)
- **Problem:** Physical goods (pharma, FMCG, electronics, automotive, luxury) suffer from counterfeiting, gray-market diversion, and supply-chain shrinkage. Plain sequential QR codes are trivial to guess or photocopy, and naive "already scanned = fake" warnings scare genuine buyers who rescan their own products.
- **Solution:** A **modular monolith** in FastAPI + PostgreSQL + React 18 using a **two-origin security architecture**:
  1. **`app.` / `api.` (B2B Portal & REST API):** Multi-tenant, role-gated workflows for brands, distributors, suppliers, dealers, retailers, and platform admins.
  2. **`verify.` (Consumer Origin):** Server-rendered zero-JS HTML (`GET /v/{path}`) plus a lightweight `/app/` camera PWA built to survive carrier CGNAT, messaging-app link previews, and synthetic clone attacks.
- **Standout Engineering Highlights:**
  - **Versioned HMAC-SHA256 QR tokens** with SHA-256 hashes at rest (plaintext tokens are never stored).
  - **Optional NeuralQR / Copy-Detection Pattern (CDP) embedding (`A0`/`A1`/`A2`)** that injects keyed binary microtextures inside ISO/IEC 18004 dark data modules and verifies captures statistically (`NCC`, high-frequency Laplacian energy ratio, `BER`) in pure Python + Pillow.
  - **Least-privilege PostgreSQL design** (`pe_migrator` for DDL vs `pe_app` with `SELECT, INSERT` only on append-only ledgers).
  - **In-memory JWTs with NO company-role claim** paired with `SameSite=Strict` rotating refresh cookies (family revocation on reuse).
  - **Atomic RFC 8785 idempotency** (`Idempotency-Key` UUID v4) on mutating B2B POST endpoints.
  - **Swappable runtime adapters** so local dev runs zero-Docker (`memory`, `background`, `local`, `console`) and production flips `.env` flags to `redis`, `celery`, `s3`, `msg91`, `smtp`.

---

## 2. High-Level Architecture

```mermaid
flowchart TB
    subgraph Consumer["Public Consumer Traffic (Mobile / CGNAT)"]
        CAM["Phone Camera / QR Scanner"]
        PWA["/app/ Camera PWA (verify.)"]
    end

    subgraph B2B["B2B & Admin Traffic (Desktop / Tablet)"]
        SPA["React 18 + Vite SPA (app.)\nPure CSS, In-Memory JWT"]
    end

    subgraph Edge["Edge & Reverse Proxy (Nginx + Cloudflare)"]
        NGX["Nginx TLS Reverse Proxy\nTwo-Origin Routing & Internal Block"]
    end

    subgraph Core["ProductEnsure Modular Monolith (FastAPI + Python 3.12)"]
        SSR["Public HTML SSR\n/v/{path}, /p/{path}, /report, /app/"]
        API["REST API (/api/v1/*)\nRFC 9457 Errors, Idempotency"]
        SVC["Domain Services\nauth, catalog, qr_crypto, cdp,\npackaging, custody, sales, verify, fraud_rules"]
        OPS["Ops Routes\n/healthz, /readyz, /metrics (internal)"]
    end

    subgraph Async["Async Workers (Optional Prod Parity)"]
        CEL["Celery Worker\nQR PDF Jobs"]
        BEAT["Celery Beat\nHourly PDF & Idempotency Cleanup"]
    end

    subgraph Data["Data & External Services"]
        PG[("PostgreSQL 16\n31 Tables, 31 Enums\npe_app / pe_migrator")]
        RD[("Redis 7\nCache, Rate Limits, Celery Broker")]
        S3[("Object Storage\nBackblaze B2 / MinIO / R2 / Local")]
        GEO["Offline MaxMind\nGeoLite2-City.mmdb"]
        MSG["SMS (MSG91/Console)\nEmail (SMTP/Console)"]
    end

    CAM -->|HTTPS GET /v/...| NGX
    PWA -->|Beacon + Verify| NGX
    SPA -->|HTTPS + Bearer + Cookie| NGX
    NGX -->|verify.*| SSR
    NGX -->|api.*| API
    SSR --> SVC
    API --> SVC
    SVC --> PG
    SVC --> RD
    SVC --> GEO
    SVC --> MSG
    SVC --> S3
    API -->|enqueue| CEL
    CEL --> PG
    CEL --> S3
    BEAT --> PG
    BEAT --> S3
```

### Why Modular Monolith (Not Microservices)?
Captured in [001-modular-monolith-and-two-origin-architecture.md](file:///opt/TrueTrace/docs/adr/001-modular-monolith-and-two-origin-architecture.md):
- Supply-chain acceptance, POS sales, and custody transfers require **single-database ACID transactions** and row-level locking (`SELECT ... FOR UPDATE`). Splitting them into microservices would introduce distributed transactions / sagas for zero benefit at MVP scale.
- Clean layering (`api/` → `services/` → `repositories/` → `models/`) gives clear module boundaries so services could be extracted later if a single component (e.g., QR PDF rendering or optical CDP verification) becomes a bottleneck.

### Why Two-Origin Separation (`app.`/`api.` vs `verify.`)?
- **Cookie & SameSite conflict:** B2B refresh cookies must be `SameSite=Strict` to stop CSRF. Consumer `pe_device` cookies *must* be `SameSite=Lax` because consumers arrive via cross-app links (WhatsApp, camera app); `SameSite=Strict` would omit/reset the device cookie and generate false `MULTI_DEVICE` fraud alerts.
- **CSP & XSS blast radius:** `verify.` enforces `Content-Security-Policy: default-src 'self'; img-src 'self' blob:; script-src 'self'; object-src 'none'; frame-ancestors 'none'`, `X-Robots-Tag: noindex, nofollow`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store, private`.
- **No-JS requirement:** `GET /v/{path}` renders server-side HTML via Jinja2 so basic phones and link scanners work instantaneously with JS disabled.

---

## 3. Tech Stack & Justification

| Layer | Technology | Why It Was Chosen |
|---|---|---|
| **Backend API** | Python 3.12, FastAPI, Pydantic v2, Uvicorn | Fast async-capable HTTP layer, strict typing, auto-generated OpenAPI schema checked in CI for drift (`scripts.export_openapi --check`). |
| **ORM & Migrations** | SQLAlchemy 2.0 (typed `Mapped[]`), Alembic, `psycopg` v3 | Explicit schema control, PostgreSQL-native features (partial unique indexes, `CITEXT`, `JSONB`, `NULLS NOT DISTINCT`, `CHECK` constraints). |
| **Database** | PostgreSQL 15/16 | Strong ACID guarantees, append-only ledger enforcement via DB roles, complex relational integrity across custody graphs. |
| **Cache / Broker** | Redis 7 (or in-memory adapter in dev) | 30s auth-context caching, sliding-window rate limits, replay alarm counters, Celery broker/result backend. |
| **Background Jobs** | Celery + Beat (or FastAPI background tasks in dev) | Offloads CPU-heavy QR generation & ReportLab PDF creation; hourly Beat jobs purge expired QR PDFs and 24h idempotency records. |
| **Crypto & Security** | `argon2-cffi`, `PyJWT`, stdlib `hmac`/`hashlib`/`secrets`, `rfc8785` | Argon2id password hashing, HS256 JWTs, HMAC-SHA256 QR/nonce/CDP signing, RFC 8785 canonical JSON hashing for idempotency. |
| **PDF & QR / CDP** | `segno`, `ReportLab`, `Pillow` | Vector/raster QR rendering, multi-format label PDFs (`A4_4x10`, `THERMAL_50x25`, `THERMAL_38x25`, `CUSTOM`), pure-Python CDP microtexture generation and statistical verification (no heavy OpenCV/ML runtime needed). |
| **Geolocation** | Offline MaxMind `GeoLite2-City.mmdb` (`geoip2`) | Zero external API latency/cost, privacy-preserving coarse region centroid mapping without storing raw IPs. |
| **Storage** | `boto3` S3v4 (Backblaze B2 / Cloudflare R2 / MinIO / local) | Private buckets, short-TTL presigned URLs (`300s`), lifecycle auto-purge (`PDF_RETENTION_DAYS=90`). |
| **Messaging** | MSG91 (India DLT SMS) + SMTP email (console adapters in dev) | Compliance with Indian DLT SMS regulations; zero-cost local dev with optional `DEV_EXPOSE_OTP`. |
| **Frontend (B2B)** | React 18, TypeScript 5.6, Vite 6, React Router 6, Pure CSS | Zero Tailwind/runtime CSS bloat; design tokens in `globals.css`; `@zxing/browser` for live camera scanning; `pdfjs-dist` for PDF handling; self-hosted fonts (`@fontsource/dm-sans`, `dm-mono`). |
| **Observability** | Prometheus (`prometheus-client`), structured logging | `/healthz` (public liveness), `/readyz` & `/metrics` (internal-only, blocked by Nginx & Cloudflare WAF). |
| **Infra & CI** | Docker Compose, Nginx 1.27, Terraform (Cloudflare + B2), GitHub Actions | Reproducible prod parity; CI runs Alembic migrations, `ruff`, `mypy --strict`, OpenAPI drift check, `pytest`, `tsc --noEmit`, `vitest`, and `vite build`. |

---

## 4. Deep-Dive Technical Flows

### 4.1 Authentication, Session & Multi-Company Tenancy

Key files: [security.py](file:///opt/TrueTrace/backend/src/productensure/core/security.py), [tenancy.py](file:///opt/TrueTrace/backend/src/productensure/core/tenancy.py), [AuthContext.tsx](file:///opt/TrueTrace/frontend/src/features/auth/AuthContext.tsx), [api.ts](file:///opt/TrueTrace/frontend/src/lib/api.ts).

```mermaid
sequenceDiagram
    actor User
    participant SPA as React SPA (app.)
    participant API as FastAPI (api.)
    participant Cache as Cache (<=30s)
    participant DB as PostgreSQL

    User->>SPA: Login (email+password OR mobile OTP)
    SPA->>API: POST /api/v1/auth/login (or /otp/verify)
    API->>DB: Verify Argon2id hash (or OTP hash, <=3 attempts)
    alt Multiple companies
        API-->>SPA: 5-min single-use login_ticket JWT + memberships[]
        User->>SPA: Pick company
        SPA->>API: POST /api/v1/auth/select-company
    end
    API->>DB: Create refresh_token row (family_id, SHA-256 hash)
    API-->>SPA: 15-min Access JWT (sub, cid, prole, jti — NO company role!)\n+ Set-Cookie: pe_refresh (HttpOnly; Secure; SameSite=Strict)
    Note over SPA: Access JWT stored ONLY in JS memory (never localStorage)
    SPA->>API: API call with Bearer JWT + Idempotency-Key (UUID v4)
    API->>Cache: Lookup auth_ctx:{sub}:{cid} (30s TTL)
    Cache-->>API: Miss → load User + Company + CompanyMember from DB
    API-->>SPA: 200 OK (or 401 → auto /refresh & retry once)
```

**Why these choices impress interviewers:**
1. **No company-role claim in JWT:** Role changes, suspensions, or member removals take effect within **30 seconds** (or immediately via `invalidate_auth_cache`), not after JWT expiry.
2. **Rotating refresh tokens with family revocation:** Every refresh rotates the token inside `refresh_tokens` sharing a `family_id`. Presenting an already-used/revoked token triggers **reuse detection** and revokes the whole family.
3. **Refresh cookie scoping:** `pe_refresh` uses `Path=/api/v1/auth`, `HttpOnly`, `Secure`, `SameSite=Strict` — never returned in a JSON body, neutralizing XSS token theft.
4. **Password policy:** `>= 12` characters + local breached-password dictionary check (`fixtures/breached_passwords.txt`) + Argon2id hashing.
5. **Typed `TenantContext` capability token:** Tenant repository methods require a `TenantContext(user_id, company_id, company_type, company_role)` so forgetting a tenant filter is caught statically.
6. **File download CORS subtlety:** In `api.ts`, `downloadFileWithAuth()` uses `credentials: "omit"` so HTTP `302` redirects to cross-origin S3/B2/R2 presigned URLs don't fail CORS credential checks.

---

### 4.2 Cryptographic QR Codes & Versioned Key Ring

Key file: [qr_crypto.py](file:///opt/TrueTrace/backend/src/productensure/services/qr_crypto.py).

- **URL format:**
  - Unit QR: `https://verify.<domain>/v/{kv}.{token}.{sig}`
  - Package QR: `https://verify.<domain>/p/{kv}.{token}.{sig}`
- **Construction:**
  - `token`: 128 bits from CSPRNG (`secrets.token_bytes(16)`), Base62 zero-left-padded to fixed 22 chars.
  - `sig`: First 128 bits of `HMAC-SHA256(secret, "{prefix}|{kv}|{token}")` where `prefix` is `"pe1"` for units and `"pkg1"` for packages (domain separation prevents substituting a package QR for a unit QR!).
  - `kv`: Base62 key version referencing `QR_KEYS_JSON` (`ACTIVE`, `RETIRED`, `COMPROMISED`).
- **Storage:** Only `SHA-256(token)` (`public_token_hash`) and `key_version` are stored in `qr_units` / `packages`. Plaintext unit tokens are **never stored or logged**.
- **Verification:** Regex shape check → `kv` lookup (rejects `COMPROMISED`, accepts `ACTIVE` & `RETIRED` so old genuine products still verify forever!) → `hmac.compare_digest` constant-time signature check → SHA-256 DB lookup.
- **Deterministic Package QR Derivation:** Unlike random unit tokens, package label tokens (`derive_package_qr_token_and_url`) are deterministically derived via `HMAC-SHA256(secret, "pkg-token|{kv}|{package_id}")`. That allows on-demand re-printing of `GET /api/v1/packages/{package_id}/label.pdf` without persisting plaintext tokens!

---

### 4.3 NeuralQR / Copy-Detection Pattern (CDP) Anti-Copy Engine

Key files: [cdp_generator.py](file:///opt/TrueTrace/backend/src/productensure/services/cdp_generator.py), [cdp_verifier.py](file:///opt/TrueTrace/backend/src/productensure/services/cdp_verifier.py), [cdp_verify.py](file:///opt/TrueTrace/backend/src/productensure/api/v1/cdp_verify.py).

- **Problem:** A standard HMAC-signed QR stops *forged* codes, not *photocopied* genuine codes.
- **Solution (Zero heavy ML/OpenCV dependencies — pure Python + Pillow):**
  - Three embedding profiles (`qr_generation_jobs.embedding_profile`, added in migration `005`):
    - **`A0`:** Standard unmodified ISO/IEC 18004 control QR (identity-only).
    - **`A1`:** Sparse binary white-dot microtexture flipped strictly inside the 1-dot-protected interior of dark *data* modules.
    - **`A2`:** Controlled multiscale microtexture with calibrated 2×2 micro-void clusters designed to survive mild dot gain at ≥ 600 DPI.
  - **Keyed deterministic seed:** `HMAC-SHA256(cdp_secret, "cdp1|{cv}|{profile}|{printer_profile_id}|{unit_id}")` expanded per `(module_row, module_col)` via SHA-256.
  - **ISO/IEC 18004 Function Mask:** Finder patterns (+ separators), timing patterns, format info, dark module, alignment patterns (v2+), and version blocks (v7+) are **100% untouched** so normal phone cameras decode cleanly.
  - **Native-DPI 1-bit PNG:** Enforces `MIN_EMBEDDING_DOTS_PER_MODULE = 5` (so at least a 3×3 interior exists with a 1-dot solid outer rim) with zero dithering (`dither=Image.Dither.NONE`).
  - **Printer Profiles:** `EXPERIMENTAL_300DPI_20MM`, `LASER_600DPI_20MM` (certified), `PRESS_1200DPI_20MM` (certified).
  - **Tamper-evident hash:** `qr_units.template_hash` stores SHA-256 of the packed 1-bit grid.
- **Optical Baseline Verifier (`cdp_verifier.py`):**
  1. **Safe decode:** 5 MB upload ceiling, 16 MP decompression-bomb cap, format allowlist (`PNG`, `JPEG`, `WEBP`), strips all EXIF/metadata by rebuilding a fresh grayscale image from raw pixel bytes.
  2. **Quality gate:** Rejects tiny (`< 160px`), excessively glared (`> 85%` pixels ≥ 248), or blurry (Laplacian variance `< 25.0`) captures as `INCONCLUSIVE`.
  3. **Regenerate & compare** interior dark data-module pixels against the deterministic reference:
     - **NCC** (Normalized Cross-Correlation) ≥ `0.45`
     - **HF Energy Ratio** (4-neighbor Laplacian magnitude ratio) ≥ `0.35`
     - **BER** (Interior Bit-Error Rate) ≤ `0.25`
  4. **Fail-safe verdicts:** `LABEL_CHECK_PASSED` | `SUSPECTED_COPY` | `INCONCLUSIVE`. *(Note: thresholds are documented in code as initial statistical baselines to be calibrated on physical print-lab data at Gate G1.)*

---

### 4.4 Multi-Tier Supply Chain, Tier Topology & Hierarchical Packaging

Key files: [models/enums.py](file:///opt/TrueTrace/backend/src/productensure/models/enums.py), [models/supply_chain.py](file:///opt/TrueTrace/backend/src/productensure/models/supply_chain.py), [services/packaging.py](file:///opt/TrueTrace/backend/src/productensure/services/packaging.py), [migrations 003 & 004](file:///opt/TrueTrace/backend/alembic/versions/003_hierarchical_packaging.py).

- **Canonical Tier Order:**
  `MANUFACTURER (1) → DISTRIBUTOR (2) → SUPPLIER (3) → DEALER (4) → RETAILER (5)`
  Strict downstream invariant: `sender.tier_rank < receiver.tier_rank`.
- **Flexible Topology (Migration 004):**
  - `manufacturer_enabled_tiers`: Brands toggle which intermediate tiers exist in their channel (e.g., Manufacturer → Retailer direct, or full 5-tier).
  - `company_sales_capabilities`: Controls per-company `sell_to_distributors`, `sell_to_suppliers`, `sell_to_dealers`, `sell_to_retailers`, `sell_to_consumers` — even allowing a manufacturer or distributor to enable a POS channel (`RequireConsumerPos` in `router.tsx`)!
- **Delegated Partner Graph (`partner_brand_links` & `partner_invites`):**
  - Single B2B account per legal entity (deduplicated via `companies.gstin` partial unique index).
  - Multi-brand retailers link to multiple brands via `partner_brand_links` (`PENDING_APPROVAL`, `ACTIVE`, `SUSPENDED`, `REJECTED`).
  - **Blast-radius separation:** A brand can suspend/reject *only its own link* to a partner (`BRAND_LINK_SUSPENDED`), never lock the partner out of other brands! Only Platform Ops can trigger a global `companies.status = SUSPENDED` kill-switch.
- **Hierarchical Packaging (Migration 003):**
  - Levels: `INNER_BOX` (`BOX-...`) → `MASTER_CARTON` (`CTN-...`) → `PALLET` (`PLT-...`) → `CONTAINER` (`TRK-...`).
  - DB `CHECK` constraint enforces purity: `INNER_BOX` & `MASTER_CARTON` must have non-null `product_id` & `batch_id`; `CONTAINER` must have null `product_id`/`batch_id` (mixed load truck/container); `PALLET` can hold either.
  - Endpoints support `/pack`, `/pack-batch`, `/unpack`, `/dispatch-container`, `/scan-accept`, and on-demand `/label.pdf`.
- **Unit Lifecycle State Machine:**
  `MANUFACTURED → IN_TRANSIT → IN_CUSTODY → AT_RETAILER → SOLD`
  Plus branches: `IN_TRANSIT → MISSING` (resolved via `RESOLVE_FOUND` or `RESOLVE_LOST`) and any state → `REVOKED`.
  *`EXPIRED` is never stored as a unit status — it is derived dynamically from `batch.exp_date < today`.*
  *Batch revocation is also derived at read time (`batch.revoked_at IS NOT NULL`) rather than rewriting millions of `qr_units` rows!*
- **Active Inventory Invariant:** Partial unique index `uq_inventory_active_qr_unit` on `inventory (qr_unit_id) WHERE status = 'ACTIVE'` guarantees a physical unit can be actively held by **at most one company at any time** at the database level.
- **Sale Uniqueness Invariant:** `sales.qr_unit_id` has a `UNIQUE` constraint — impossible to double-sell a unit even under concurrent POS requests.

---

### 4.5 Public Consumer Verification & Visibility-Gated Beacon

Key files: [public_html.py](file:///opt/TrueTrace/backend/src/productensure/api/public_html.py), [public_security.py](file:///opt/TrueTrace/backend/src/productensure/services/public_security.py), [verify.py](file:///opt/TrueTrace/backend/src/productensure/services/verify.py).

**Two-Step Design (Zero DB Writes on `GET /v/{path}`!):**
1. **`GET /v/{path}` (always returns HTTP `200`, never `429`):**
   - Validates QR signature & looks up unit/batch/product/category/brand.
   - Evaluates exact **result priority order**:
     1. `INVALID` (bad regex, unknown `kv`, compromised key, bad HMAC, or unknown hash)
     2. `REVOKED` (unit revoked OR batch revoked)
     3. `VERIFIED_WARNING` (pre-retail `MANUFACTURED`/`IN_TRANSIT`/`IN_CUSTODY`, `MISSING`, or active/genuine fraud alert)
     4. `EXPIRED` (`batch.exp_date < today` on `AT_RETAILER` / `SOLD`)
     5. `VERIFIED` (with neutral label `IN_STOCK` or `SOLD` — *SOLD is genuine, never a warning!*)
   - Issues signed `pe_device` cookie (`HttpOnly; SameSite=Lax; Secure; max_age=1y`) if missing/invalid.
   - Issues short-lived (`600s`) HMAC-signed `scan_nonce` embedding `pe2|{nkv}|{subject}|{result_shown}|{ts}|{rand}.{sig}`.
   - Renders zero-JS HTML (`verify_result.html`) containing zero internal fraud signals, zero "fake"/"counterfeit" copy, and zero seller/city/sale-date leaks.
   - `HEAD /v/{path}` returns headers only (no cookies, nonces, or writes) for chat-app link previews.
2. **`POST /api/v1/scan-events` (Visibility-Gated Beacon):**
   - Enforces exact `VERIFY_ORIGIN` + `Sec-Fetch-Site: same-origin` header check.
   - Validates HMAC-signed `scan_nonce` + 10-minute TTL + single-use uniqueness (`scan_events.scan_nonce UNIQUE`).
   - Classifies non-counted exclusions *explicitly* (logged with `counted = false` and `exclusion_reason`): `NO_DEVICE`, `BOT_USER_AGENT`, `DATACENTER_IP`, `DUPLICATE_WINDOW` (10 min), `OVER_RATE_LIMIT`.
   - Resolves coarse region via offline MaxMind `GeoLite2-City.mmdb` → snaps to nearest `region_centroids` (rounded to 0.1° lat/long). **Raw IP is never stored** — only peppered HMAC of `/24` (IPv4) or `/48` (IPv6) prefix.
   - If `counted = true`, triggers the fraud rules engine.

---

### 4.6 Automated Fraud Rules Engine

Key file: [fraud_rules.py](file:///opt/TrueTrace/backend/src/productensure/services/rules/fraud_rules.py).

Evaluates only **counted, non-blocklisted** scans (`~device_id_hash.in_(device_blocklist)`), ignoring `REVOKED` units:

| Rule (`AlertType`) | Trigger Condition | Severity | Confidence |
|---|---|---|---|
| `MULTI_DEVICE` | Unit is `SOLD` and ≥ 3 distinct devices across ≥ 2 IP prefixes scan within 24h | `HIGH` | `HIGH` |
| `IMPOSSIBLE_TRAVEL` | Two geo-resolved scans ≥ 500 km apart (Haversine) in < 2 hours | `MEDIUM` | **`LOW`** (IP geo is coarse!) |
| `SCANNED_MISSING_UNIT` | Counted public scan on a `MISSING` unit | `HIGH` | `HIGH` |
| `SCANNED_PRE_RETAIL_UNIT` | Counted public scan while status ∈ (`MANUFACTURED`, `IN_TRANSIT`, `IN_CUSTODY`) | `MEDIUM` | `HIGH` |
| `UNEXPECTED_UNIT_IN_DELIVERY` | Triggered during shipment reconciliation when an unexpected unit is scanned | (Delivery rule) | `HIGH` |

- **Alert deduplication & concurrency safety:** Partial unique index `uq_open_fraud_alert_unit_type` on `fraud_alerts (qr_unit_id, alert_type) WHERE status <> 'RESOLVED' AND qr_unit_id IS NOT NULL` + `SELECT ... FOR UPDATE` + nested savepoint catching `IntegrityError`. Repeat anomalies append structured evidence lines onto the single open alert instead of spamming duplicates!
- **Privacy redaction:** Brand-facing alert/scan views strip `reason`, `disposition`, `device_id_hash`, `ip_prefix_hash`, and `exclusion_reason` — only Platform Fraud Analysts / Super Admins see raw forensics.

---

## 5. Database Design Highlights (31 Tables, 31 Enums)

*(Note: Early docs mention 27 tables / 29 enums; migrations `003`–`005` added hierarchical packaging, tier topology/sales capabilities, and NeuralQR CDP metadata.)*

| Domain | Tables |
|---|---|
| **Auth & API Infra (4)** | `users`, `refresh_tokens`, `idempotency_records`, `password_tokens` |
| **Tenancy & Partner Graph (7)** | `categories`, `companies`, `company_members`, `partner_brand_links`, `partner_invites`, `manufacturer_enabled_tiers`, `company_sales_capabilities` |
| **Catalog & QR Core (4)** | `products`, `batches`, `qr_units`, `qr_generation_jobs` |
| **Supply Chain & Packaging (8)** | `shipments`, `shipment_items`, `shipment_scan_rejections`, `inventory`, `inventory_events`, `sales`, `packages`, `shipment_packages` |
| **Verification & Fraud (4)** | `scan_events`, `fraud_alerts`, `fraud_reports`, `otp_challenges` |
| **Audit & Reference (4)** | `unit_status_events`, `audit_logs`, `device_blocklist`, `region_centroids` |

**Standout PostgreSQL patterns to mention in interviews:**
1. **Least-privilege roles (`pe_migrator` vs `pe_app`):** Runtime API and Celery workers run as `pe_app` — NO DDL privileges, `SELECT` only on `region_centroids`, and **`SELECT, INSERT` only** (no `UPDATE`/`DELETE`) on append-only ledgers (`audit_logs`, `unit_status_events`, `inventory_events`, `scan_events`, `otp_challenges`, `shipment_scan_rejections`). Gives database-enforced immutability without blockchain overhead.
2. **Composite tenant foreign keys:** `batches` references `products (company_id, id)` and `qr_units` / `qr_generation_jobs` reference `batches (company_id, id)` — physically preventing cross-tenant references even if application code has a bug!
3. **`NULLS NOT DISTINCT` unique constraint** on `idempotency_records (user_id, company_id, endpoint, idempotency_key)` so platform-admin actions (`company_id IS NULL`) still deduplicate properly.
4. **Partial unique indexes:**
   - `uq_companies_gstin_not_null` (deduplicates GSTIN when provided, allows multiple nulls)
   - `uq_inventory_active_qr_unit` (one active holder per unit)
   - `uq_open_fraud_alert_unit_type` (one open alert per unit + type)
5. **RFC 8785 (JCS) Idempotency:** Hashes `method + route_template + sorted path_params + sorted query + canonicalized JSON body` via SHA-256. Reusing a key with a *different* payload returns `IDEMPOTENCY_KEY_REUSED`; concurrent duplicate returns `REQUEST_IN_PROGRESS`; stale `PROCESSING` rows > 60s are reclaimed; 5xx errors delete the row so clients can retry; 2xx/4xx responses replay identically including `Location` header!
6. **Constraint-enforced state machines:** DB `CHECK` constraints enforce shipment quantity sums (`accepted_qty + missing_qty = expected_qty` when received), `fraud_alerts` resolution fields (`status='RESOLVED'` iff disposition/reason/resolved_at non-null), `otp_challenges.attempts BETWEEN 0 AND 3`, `fraud_reports` XOR (`qr_unit_id` vs `reported_code_hash`), and `partner_brand_links` status fields.

---

## 6. Security Controls Summary

- **RFC 9457 Problem Details** (`application/problem+json`) with unified error catalog in `core/errors.py`.
- **Two-origin cookie & CSP isolation** (`SameSite=Strict` refresh cookie vs `SameSite=Lax` `pe_device` cookie).
- **Peppered domain-separated HMACs** (`HMAC_PEPPERS_JSON`): separate peppers for `phone`, `device`, `ip_prefix`, `unresolved_code`, `report_fingerprint`, and `cookie`.
- **Anti-enumeration & disclosure resistance:** No 404 confirming unit existence on fraud reports or shipment acceptance; `fraud_reports` hashes reporter phone numbers; public verify never exposes internal status names (`unit_status`, `counted`).
- **Reverse proxy hardening:** `FORWARDED_ALLOW_IPS` scoped to trusted proxy subnet; Nginx & Cloudflare WAF block `/metrics`, `/readyz`, `/docs`, `/redoc`, `/openapi.json` externally.
- **No-429 rule on customer verify:** Carrier CGNAT shares one IP across thousands of users; rate limiting `GET /v/*` with 429 would block real customers. Instead, abnormal invalid bursts trigger Prometheus alarm counters (`productensure_verify_invalid_alarm_total`, `productensure_verify_beacon_replay_alarm_total`).
- **Automated security eval suite:** `backend/tests/eval/test_phase9_security_eval.py`.

---

## 7. Frontend Architecture Highlights

- **Pure CSS design system** (`src/styles/globals.css`) + self-hosted fonts (`@fontsource/dm-sans`, `@fontsource/dm-mono`). No Tailwind dependency.
- **Role-based route guards** in [router.tsx](file:///opt/TrueTrace/frontend/src/router.tsx):
  - `RequirePlatformAdmin` (supports `SUPER_ADMIN`, `PLATFORM_OPS`, `FRAUD_ANALYST`, `SUPPORT` — 4 specialized consoles)
  - `RequireCompanyTypes` (`MANUFACTURER` under `/manufacturer/*`, intermediaries `DISTRIBUTOR`/`SUPPLIER`/`DEALER` under `/custody/*`, `RETAILER` under `/retailer/*`)
  - `RequireConsumerPos` (unlocks POS & Sales History for any tier granted `sell_to_consumers`)
- **Feature-folder structure:** `admin`, `auth`, `batches`, `inventory`, `manufacturer`, `onboarding`, `packaging`, `partners`, `portal`, `products`, `retailer`, `scanner`, `shipments`, `team`, `units`.
- **API client ([api.ts](file:///opt/TrueTrace/frontend/src/lib/api.ts)):** Automatically attaches `Bearer` token from memory, auto-generates UUID v4 `Idempotency-Key` on non-auth/non-onboarding `POST` calls, silently refreshes access token once on `401`, and surfaces `COMPANY_SUSPENDED` / `BRAND_LINK_SUSPENDED` banners cleanly.
- **Hardware & Camera Scanning:** `ScannerInput.tsx` + `scanBuffer.ts` handles USB HID barcode/QR wedges; `DevQrScannerWidget.tsx` + `@zxing/browser` handles webcam/mobile camera scanning.

---

## 8. Key Design Trade-offs & Rejected Alternatives

| Decision / Rejected Idea | Why Rejected |
|---|---|
| **Blockchain ledger** | Append-only PostgreSQL tables enforced via `pe_app` (`SELECT, INSERT` only) give practical immutability without consensus latency, gas fees, or ops complexity. |
| **Microservices** | Modular monolith avoids distributed transactions for custody & POS locking while keeping clear module boundaries. |
| **Native iOS/Android apps** | No-JS SSR + `/app/` PWA + responsive B2B SPA cover both audiences with zero app-store friction. |
| **`SameSite=Strict` on `pe_device`** | Cross-app navigation (WhatsApp/camera) strips Strict cookies → resets device ID → causes false `MULTI_DEVICE` fraud alerts. |
| **HTTP `429` on verify page** | Carrier CGNAT shares IPs across thousands of legitimate buyers; 429 causes denial-of-service to real customers. |
| **Showing "COUNTERFEIT" or "ALREADY SOLD" warning** | Clones can trigger `MULTI_DEVICE` alerts silently; legitimate post-sale buyers rescanning their own purchase must see genuine `VERIFIED` + `SOLD`. |
| **Rewriting units on batch revocation / storing `EXPIRED`** | Deriving `REVOKED` (from `batch.revoked_at`) and `EXPIRED` (from `batch.exp_date < today`) at read time is $O(1)$ instead of rewriting millions of rows. |
| **Storing plaintext QR tokens for reprinting** | Massive blast radius on DB dump; PDFs are stored temporarily with signed URLs and purged after print/retention. (Packages use deterministic HMAC derivation instead.) |
| **Manual stock-override API (`stock-update`)** | Breaks unit-level chain of custody; every inventory change must trace to a shipment, sale, or resolution event. |
| **Brand-triggered global company suspension** | One brand must not lock a multi-brand shop out of other brands; brands suspend only their `partner_brand_link`. |
| **Deleting retired QR keys** | Old genuine expired/sold products would suddenly turn `INVALID`. |

---

## 9. DevOps, Testing & CI Pipeline

- **CI (`.github/workflows/ci.yml`):**
  - Backend (with Postgres 16 + Redis 7 services): creates `pe_app` role → `alembic upgrade head` → `ruff check` → `mypy --strict src scripts` → `python -m scripts.export_openapi --check` (OpenAPI drift check!) → `pytest`.
  - Frontend (Node 22): `npm ci` → `npm run typecheck` → `npm test -- --maxWorkers=1` → `npm run build`.
- **Test coverage structure:**
  - Backend unit (`tests/unit/`): QR crypto, CDP generator & verifier, Celery jobs, custody track, idempotency, packaging, SMTP, tenant route isolation, Phase 9 ops artifacts.
  - Backend integration (`tests/integration/`): migrations & DB role privileges (`pe_app` cannot UPDATE/DELETE append-only tables!), auth/tenancy/onboarding, catalog/batches/units, QR jobs/PDF/storage, custody/shipments/Stock 360, POS sales, public verify & reports, fraud & alerts, packaging signed QR, admin UX.
  - Security eval (`tests/eval/test_phase9_security_eval.py`) & load benchmark (`tests/load/benchmark_phase9.py`).
  - Frontend (`vitest` + Testing Library): 14 test suites across UI components, API client, and every major feature phase.
- **Infrastructure (`infra/`):**
  - `docker-compose.yml`: `postgres`, `redis` (profile), `minio` (profile), `backend`, `celery-worker`, `celery-beat`, `frontend`, `nginx`.
  - `main.tf`: Terraform blueprint for Cloudflare DNS/TLS/WAF + Backblaze B2 private S3 bucket with lifecycle retention & strict CORS.
  - `prometheus/`: scrape config & alert rules.
  - `scripts/backup_restore.{sh,ps1}`: Postgres backup/restore automation.

---

## 10. Likely Interview Questions & Strong Answers

### Architecture & System Design
1. **Q: Walk me through how you would scale TrueTrace to 100M+ scans/month.**
   - *A:* Start by separating read/write load: add PostgreSQL read replicas for `GET /v/*` and brand analytics (which already does zero DB writes on `GET /v/*`!). Partition `scan_events`, `audit_logs`, and `unit_status_events` by month (`created_at`). Cache hot product/batch metadata in Redis keyed by `batch_id` (invalidating on revocation). Horizontally scale stateless FastAPI workers and Celery PDF workers separately. Put Cloudflare edge caching strictly on `/static/verify/*` (never `/v/*` HTML).
2. **Q: Why did you choose a two-origin architecture instead of one SPA?**
   - *A:* Conflicting security and cookie policies: B2B needs `SameSite=Strict` refresh tokens and a full JS SPA, while consumer verification needs no-JS SSR, strict `default-src 'self'` CSP, and `SameSite=Lax` device cookies to prevent cross-app navigation from causing false `MULTI_DEVICE` fraud alerts.
3. **Q: How do you prevent double-selling or race conditions during concurrent shipments/sales?**
   - *A:* Combination of DB-level constraints and transactional locking: `sales.qr_unit_id` is `UNIQUE`, `inventory` has a partial unique index `WHERE status = 'ACTIVE'`, and shipment/sale handlers use PostgreSQL `SELECT ... FOR UPDATE` inside single ACID transactions.
4. **Q: How does your idempotency mechanism handle retries, payload mismatches, and crashes?**
   - *A:* Scoped to `(user_id, company_id, endpoint, idempotency_key)` with `NULLS NOT DISTINCT`. Body is canonicalized via RFC 8785 (JCS) and SHA-256 hashed. Identical retry replays exact 2xx/4xx status, body, and `Location` header. Mismatched hash returns `409 IDEMPOTENCY_KEY_REUSED`. Stuck `PROCESSING` rows > 60s are reclaimed. Unhandled `5xx` deletes the row so the client can safely retry.

### Security & Cryptography
5. **Q: How do you ensure a database leak doesn't let attackers print valid QR codes?**
   - *A:* Two layers: (1) `qr_units` only stores `SHA-256(token)` — never the raw token or HMAC signature; (2) signing keys live outside Postgres in `QR_KEYS_JSON` (versioned ring). Compromising the DB alone cannot forge new URLs.
6. **Q: Why store NO company role inside the JWT access token?**
   - *A:* If a manager is demoted or suspended, a role claim in a 15-min JWT remains stale until expiry. Instead, we put only `{sub, cid, prole, jti}` in the JWT and hydrate `CompanyMember.role` and `Company.status` from DB with a <= 30s cache that we explicitly invalidate on mutations.
7. **Q: How do you defend against attackers flooding fake scans to trigger false fraud alerts?**
   - *A:* Multi-layered: (1) Visibility-gated beacon requires exact `VERIFY_ORIGIN` + `Sec-Fetch-Site: same-origin` + signed single-use 10-min nonce; (2) bot User-Agents and datacenter CIDRs are logged with `counted=false`; (3) client-supplied device IDs are never trusted — only server-issued HMAC-signed `pe_device` cookies; (4) `DUPLICATE_WINDOW` (10 min) deduplicates refreshes; (5) `device_blocklist` excludes confirmed attack devices from rule evaluation.
8. **Q: Why don't you store raw IP addresses?**
   - *A:* Privacy minimization. We map IPs to coarse `region_centroids` (0.1° resolution) using offline MaxMind GeoLite2 and store only a peppered HMAC-SHA256 of the `/24` (IPv4) or `/48` (IPv6) prefix.

### Anti-Copy (CDP) & Computer Vision
9. **Q: HMAC stops forged QRs — what stops someone from photocopying a genuine label?**
   - *A:* Our NeuralQR / Copy-Detection Pattern (`A1`/`A2`) embeds keyed binary microtextures strictly inside dark ISO/IEC 18004 data modules while leaving finder/timing/alignment modules untouched. Printing and re-scanning/photocopying causes dot gain and high-frequency energy loss. Our verifier checks image quality (blur/glare/size) and computes `NCC`, Laplacian HF energy ratio, and `BER` against the deterministically regenerated reference — returning `LABEL_CHECK_PASSED`, `SUSPECTED_COPY`, or `INCONCLUSIVE`.
10. **Q: Why didn't you put OpenCV or a CNN inside the FastAPI backend?**
    - *A:* Pure Python + Pillow keeps the backend lightweight, fast to deploy, and deterministic for our statistical baseline. The architecture cleanly isolates `cdp_verifier.py`, so once real print-lab data is collected (Gate G1), an ML model can plug in behind the same `OpticalAssessment` interface.

### Database & Practical Engineering
11. **Q: How do you guarantee audit logs cannot be tampered with by application bugs?**
    - *A:* Two PostgreSQL roles: `pe_migrator` owns schema DDL, while the runtime app connects as `pe_app` with `SELECT, INSERT` only (no `UPDATE`/`DELETE`) on append-only ledgers (`audit_logs`, `unit_status_events`, `inventory_events`, `scan_events`, `otp_challenges`, `shipment_scan_rejections`). We even verify this in automated integration tests (`test_migration_and_privileges.py`).
12. **Q: Why derive `EXPIRED` and batch `REVOKED` instead of updating every unit row?**
    - *A:* A batch can have 1M+ units. Updating all rows takes locks, generates huge WAL amplification, and risks partial failures. Setting `batch.revoked_at` or checking `batch.exp_date < today` at read time is instantaneous and atomic.
13. **Q: What's the trickiest bug/edge case you thought through in this design?**
    - *A:* Good answers include:
      - *`302` presigned URL download failing CORS* → fixed via `credentials: "omit"` in `downloadFileWithAuth`.
      - *Concurrent fraud alert creation* → fixed via partial unique index `uq_open_fraud_alert_unit_type` + `SELECT FOR UPDATE` + savepoint fallback on `IntegrityError`.
      - *Cross-tenant FK leakage* → prevented structurally via composite foreign keys `(company_id, product_id)` and `(company_id, batch_id)`.
      - *CGNAT false positives / DoS* → avoided 429 on `/v/*`, used `/24`/`/48` prefix + device cookie + `MULTI_PREFIX` threshold.

### Behavioral / Process Questions
- **"How did you keep docs and code from drifting?"** → Single source of truth ADRs, CI checks OpenAPI drift via `scripts.export_openapi --check`, strict mypy + ruff + pytest across every phase (Phases 0–9 + packaging, tier topology, CDP).
- **"What would you improve next?"** → Calibrate CDP thresholds on physical print-lab scans (Gate G1) and train a lightweight CNN verifier; add PostgreSQL table partitioning on `scan_events`; implement deferred shop KYC photo uploads, WhatsApp OTP fallback, and ERP/SAP webhooks; enable PostgreSQL RLS as defense-in-depth.

---

## 11. Quick-Reference Cheat Sheet

| Metric / Fact | Value |
|---|---|
| Canonical Tier Order | `MANUFACTURER → DISTRIBUTOR → SUPPLIER → DEALER → RETAILER` |
| Database Schema | **31 tables**, **31 PostgreSQL enums**, **5 Alembic migrations** (`001`–`005`) |
| DB Roles | `pe_migrator` (DDL) / `pe_app` (runtime, append-only ledger enforcement) |
| Access JWT TTL | `900s` (15 min), in-memory only, **no company-role claim** |
| Refresh Token TTL | `30 days`, `HttpOnly; Secure; SameSite=Strict`, family revocation |
| Login Ticket TTL | `300s` (5 min) single-use for multi-company selection |
| Auth Context Cache | `30s` (`auth_ctx:{sub}:{cid}`), explicitly invalidated on mutation |
| Scan Nonce TTL | `600s` (10 min), single-use (`scan_events.scan_nonce UNIQUE`) |
| `pe_device` Cookie | `HttpOnly; SameSite=Lax; Secure`, 1-year max age |
| Fraud Thresholds | Multi-device: `3` devices & `2` prefixes / `24h`; Travel: `500 km` / `2h` (`LOW` conf.) |
| Scan Dedup Window | `10 min` |
| Idempotency TTL | `24h` (stale `PROCESSING` reclaimed after `60s`), RFC 8785 JCS |
| PDF Presigned TTL / Retention | `300s` / `90 days` (hourly Beat cleanup) |
| CDP Profiles | `A0` (control), `A1` (sparse dots), `A2` (multiscale clusters), min `5` dots/module |
| CDP Thresholds | Max `5 MB`, `16 MP`, min `160px`, blur var `>= 25`, glare `<= 0.85`, NCC `>= 0.45`, HF `>= 0.35`, BER `<= 0.25` |
| Local Dev Mode | `CACHE_BACKEND=memory`, `JOB_RUNNER=background`, `STORAGE_BACKEND=local`, `SMS_PROVIDER=console` |
| Prod Mode | `redis`, `celery`, `s3` (B2/R2/MinIO), `msg91`, `smtp` |

### Key Files to Mention
- Backend entry & config: [main.py](file:///opt/TrueTrace/backend/src/productensure/main.py), [config.py](file:///opt/TrueTrace/backend/src/productensure/core/config.py), [security.py](file:///opt/TrueTrace/backend/src/productensure/core/security.py), [tenancy.py](file:///opt/TrueTrace/backend/src/productensure/core/tenancy.py)
- Core services: [qr_crypto.py](file:///opt/TrueTrace/backend/src/productensure/services/qr_crypto.py), [cdp_generator.py](file:///opt/TrueTrace/backend/src/productensure/services/cdp_generator.py), [cdp_verifier.py](file:///opt/TrueTrace/backend/src/productensure/services/cdp_verifier.py), [packaging.py](file:///opt/TrueTrace/backend/src/productensure/services/packaging.py), [verify.py](file:///opt/TrueTrace/backend/src/productensure/services/verify.py), [fraud_rules.py](file:///opt/TrueTrace/backend/src/productensure/services/rules/fraud_rules.py), [idempotency.py](file:///opt/TrueTrace/backend/src/productensure/services/idempotency.py), [admin.py](file:///opt/TrueTrace/backend/src/productensure/services/admin.py)
- Frontend core: [router.tsx](file:///opt/TrueTrace/frontend/src/router.tsx), [AuthContext.tsx](file:///opt/TrueTrace/frontend/src/features/auth/AuthContext.tsx), [api.ts](file:///opt/TrueTrace/frontend/src/lib/api.ts)
- Infra & CI: [docker-compose.yml](file:///opt/TrueTrace/infra/docker-compose.yml), [main.tf](file:///opt/TrueTrace/infra/main.tf), [ci.yml](file:///opt/TrueTrace/.github/workflows/ci.yml)
