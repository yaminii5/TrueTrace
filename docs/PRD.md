# ProductEnsure — Product Requirements Document v2.1.3

| | |
|---|---|
| **Status** | Final. Single source of truth for product behaviour. |
| **Date** | 2026-12-03 |
| **Supersedes** | PRD v1.2, DB Spec v1.1, v1.3 amendment (B1–B7), B8 rev 1 and rev 2, v1.3.1, PRD v2.0–v2.1.2 |
| **Companion documents** | [database.md](database.md) v2.1.2 (complete schema), [api-spec.md](api-spec.md) v1.1.2, [FRONTEND.md](FRONTEND.md) v1.0.2, [STATUS.md](STATUS.md) (ledger) |
| **Stack** | Python 3.12, FastAPI, React 18 + TypeScript + Vite (pure CSS), PostgreSQL 15+, SQLAlchemy 2.x, Alembic, Celery, Redis, ReportLab + `segno`, MinIO/S3/R2, MSG91, GeoLite2. Modular monolith. |
| **Audience** | Coding agent and development team |

> Not to be confused with the separate "ProductEnsure PRD v2.0" (`productensure-prd.html`) bundled with the static prototype portal. Where the prototype conflicts with this document (e.g., reversed Dealer/Supplier tier order, `counterfeit`/`already-sold` customer warnings, manual `stock-update`, browser fingerprinting, or blockchain), this specification is authoritative. See [STATUS.md](STATUS.md).

---

## 1. Executive Summary

ProductEnsure is a B2B2C traceability and anti-counterfeit risk platform. Each manufactured unit carries a cryptographically signed QR code. The platform tracks each unit across a **flexible multi-tier custody chain** from manufacturer through distributors, suppliers, and dealers to retailers and end-customer sale. Customers can verify a product without logging in, and scan anomalies raise investigation signals for analysts.

**Supply chain model (flexible custody chain):**
- Five B2B company tiers, strictly ordered downstream:
  1. `MANUFACTURER` (Brand / Factory)
  2. `DISTRIBUTOR` (Regional / City Stockist)
  3. `SUPPLIER` (Sub-Stockist / Local Bulk Supplier)
  4. `DEALER` (Sub-Dealer / Local Wholesaler)
  5. `RETAILER` (Final Shop / POS)
- **Flexible hops:** A shipment can move from any higher-ranked tier to any lower-ranked authorized tier (`sender.tier_rank < receiver.tier_rank`). Both full 5-hop flows (e.g., `Manufacturer → Distributor → Supplier → Dealer → Retailer`) and direct flows (`Manufacturer → Distributor → Retailer` or `Manufacturer → Retailer`) run on the exact same custody engine.
- **Multi-brand retailers & partners:** One shop or wholesaler holds **one** company account across multiple brands via explicit brand authorization links (`partner_brand_links`).

**Core principles**
1. **Authentication is separate from lifecycle.** A SOLD product is still genuine.
2. **A risk signal is never shown to a customer as "fake".** It is an investigation signal for admins.
3. **The backend never trusts the frontend** for any security decision.
4. **No customer is ever denied a verification result.** Abuse controls only decide whether a scan is *counted*.
5. **Global suspension is Admin-only; brands control only their own links.** One brand cannot lock a multi-brand retailer out of selling other brands.

### 1.1 Vision, Target Industries & Strategic Goals

**Vision:** *"Every manufactured unit carries an unforgeable cryptographic identity from factory creation to customer purchase—giving brands real-time custody visibility, consumers instant no-login verification, and investigators deterministic fraud signals."*

**Target industries:** Multi-category SaaS supporting **Automotive Lubricants**, **Pharmaceuticals**, **FMCG**, **Agrochemicals**, **Food & Beverages**, **Medical Devices**, and **Consumer Electronics** via Admin-managed product `categories`.

| Strategic Goal | Target / Invariant |
|---|---|
| Eliminate QR forgery & enumeration | Unguessable 128-bit tokens + HMAC-SHA256; 0 forged codes verify as genuine |
| Prevent double-selling at POS | DB-level `UNIQUE(qr_unit_id)` on `sales` + row-locked `AT_RETAILER → SOLD` |
| End-to-end multi-tier custody | 100% unit accountability across `MANUFACTURER → DISTRIBUTOR → SUPPLIER → DEALER → RETAILER` |
| Scalable zero-bottleneck onboarding | Delegated partner invites + Mobile OTP self-onboarding; GSTIN/phone deduplication |
| Fast, zero-friction customer verify | `< 1.5s` mobile page load in bare browser with JS off; zero login required |

### 1.2 UI Architecture: Mobile vs. Website Decision

ProductEnsure serves **both mobile and web users** via **two distinct web applications on two separate origins**—with **no native iOS/Android mobile apps** in the MVP (see [FRONTEND.md §B.1](FRONTEND.md)).

| Audience | UI | Origin | Purpose & Behaviour |
|---|---|---|---|
| **Customers** (consumers scanning a QR) | **Mobile-first web page + installable PWA** | `https://verify.productensure.com` | Server-rendered HTML at `GET /v/{kv}.{token}.{sig}` (works with **JS off**) + optional PWA scanner at `/app/` (camera decode + client-only image quality check). |
| **B2B Users** (Admin, Manufacturer, Distributor, Supplier, Dealer, Retailer) | **Desktop-first responsive web SPA** | `https://app.productensure.com` | React 18 + TypeScript + Vite dashboard built for desktop operations (tables, bulk dispatch, Stock 360°, alert queue) and **responsive on mobile browsers** for Retailer POS `scan-sale` and shipment acceptance. |

**Why two origins:**
- `verify.productensure.com` shares one origin across the verify page (`/v/...`), the PWA (`/app/`), and public APIs (`/api/v1/scan-events`, `/api/v1/verify`, `/api/v1/fraud-reports/*`), ensuring the `pe_device` cookie (`SameSite=Lax`) works seamlessly under a strict `default-src 'self'` CSP with self-hosted fonts and zero third-party scripts.
- `app.productensure.com` isolates authenticated B2B operations (access token in JS memory + `HttpOnly; SameSite=Strict` `pe_refresh` cookie against `https://api.productensure.com`).

**Explicitly rejected UI options:**
- Native mobile apps (iOS/Android) — PWA + bare-browser verify cover mobile without app-store overhead.
- Single SPA serving both customers and B2B — verify must work with JS off and needs separate cookie/CSP isolation.
- PWA hosted on `app.productensure.com` — `pe_device` cookie would be cross-site and dropped.
- SPA-rendered verify page — breaks the bare-camera no-JS requirement.

### 1.3 Technology Stack (MVP Modular Monolith)

| Layer | Technology | Notes |
|---|---|---|
| **Backend API & Workers** | Python 3.12 (local `.venv` & Docker), FastAPI, Celery, Redis | Modular monolith (`backend/src/productensure/`) |
| **Primary Database** | PostgreSQL 15+, SQLAlchemy 2.x, Alembic | Strict `pe_migrator` vs `pe_app` least-privilege roles |
| **B2B Web Dashboard** | React 18, TypeScript (`strict`), Vite, **pure CSS (`globals.css`)** | Desktop-first responsive SPA (`portal.css` design system, zero Tailwind) |
| **Customer Verify & PWA** | FastAPI SSR HTML + PWA (`/app/`) | Self-hosted `DM Sans` / `DM Mono`; zero external CDN fonts/scripts |
| **QR PDF Generation** | **ReportLab + `segno`** (pure Python) | Deterministic Celery PDF output; configurable label sheet/thermal layouts |
| **Object Storage** | **MinIO** (local Docker), **Cloudflare R2 / AWS S3** (prod) via `boto3` | Private bucket, SSE-S3/R2 encryption, short-lived presigned URLs (≤ 5 min PDFs) |
| **SMS / OTP Provider** | **`SMSProvider` protocol** (`ConsoleSMSProvider` dev/CI, **`MSG91`** India prod) | DLT compliance built into MSG91; register sender ID & OTP template before pilot |
| **IP Geolocation** | Offline **MaxMind `GeoLite2-City.mmdb`** → `region_centroids` | Zero runtime API calls; rounded to 0.1°; CC BY-SA 4.0 attribution in privacy/about page |
| **Edge / Dev Origins** | Cloudflare/WAF + **Nginx + `mkcert` HTTPS** | Routes `verify.localhost`, `app.localhost`, `api.localhost` in dev; `.productensure.com` in prod |

### 1.4 Documentation Suite

| Document | Scope | Status |
|---|---|---|
| [PRD.md](PRD.md) | Product behaviour, security, lifecycle, UI decision, role modules, acceptance criteria | Authoritative (`v2.1.3`) |
| [database.md](database.md) | Complete PostgreSQL schema (27 tables, enums, constraints, predicates, privileges) | Authoritative (`v2.1.2`) |
| [api-spec.md](api-spec.md) | Complete REST/JSON HTTP contracts, schemas, error codes | Authoritative (`v1.1.2`) |
| [FRONTEND.md](FRONTEND.md) | Two-origin UI architecture, `portal.css` design tokens, PWA/verify & B2B screen specs | Authoritative (`v1.0.2`) |
| [STATUS.md](STATUS.md) | Decisions ledger, prototype remediation checklist (`D2`), deferred & rejected items | Authoritative |
| `SECURITY.md`, `docs/adr/` | Threat model, key-compromise runbooks, ADRs | Planned |
| `docs/api-spec.yaml` | OpenAPI spec generated from FastAPI at build time (never hand-maintained) | Planned |

---

## 2. Security

### 2.1 QR token format

```
https://verify.productensure.com/v/{kv}.{token}.{sig}
```

| Part | Definition |
|---|---|
| `kv` | Key version, a small positive integer in Base62 |
| `token` | 128-bit cryptographically secure random value, Base62 (about 22 characters) |
| `sig` | HMAC-SHA256 with key `kv` over `pe1\|{kv}\|{token}`, first 128 bits, Base62 |

`pe1|` is a domain separator, so these signatures are never valid in any other context.

**Verification order (fixed)**
1. Parse the path against a strict pattern. Malformed → **INVALID**, no database query.
2. Look up `kv` in the key ring. Unknown → **INVALID**.
3. Recompute the signature and compare in constant time. Mismatch → **INVALID**.
4. SHA-256 the token and look up `qr_units.public_token_hash`. Not found → **INVALID**.
5. Check `qr_units.key_version == kv`. Mismatch → **INVALID** (defence in depth).
6. Work out the result (§5.1).

**QR key management**
- Key material lives only in backend secret storage. Never in the database, logs, frontend or a PDF.
- `key_versions` lives in **config**, not the database: `kv`, `status` (`ACTIVE`, `RETIRED`, `COMPROMISED`), `created_at`. Exactly one key is `ACTIVE` for signing new units.
- **A QR key is never deleted, under any condition.** Deleting it would make genuine (even expired) products verify as INVALID. Retiring a key only stops it signing new units.
- **Compromise runbook:**
  1. Mark the key `COMPROMISED`; it stops signing.
  2. Each affected manufacturer decides to revoke and reprint.
  3. Units are set to `REVOKED` with reason `KEY_COMPROMISE`.
  4. The key stays in the ring, so those units show **REVOKED**, not **INVALID**.
- The signature is not stored (it can be recomputed). `key_version` is stored.
- **Raw tokens are never stored**, only their hash. The generated PDF is the only copy of the tokens, so labels can't be reprinted later (§4.6).

### 2.2 Tenant isolation

- Every repository function takes a **required `TenantContext` argument**. Enforced by `mypy --strict` in CI and by a test that fails if any route under the tenant router reaches the database without a tenant-scoped repository.
- Every query applies the table's tenant predicate ([database.md §4](database.md)).
- A lookup into another tenant's data returns **404**, never 403, so existence is never revealed.
- Platform-wide access goes only through the admin router (§2.4).
- **Cross-tenant partner visibility:**
  - Members of an ACTIVE manufacturer see only partners linked to their brand (`partner_brand_links.brand_company_id = active_company`), plus shipment summaries/units belonging to their own brand (`qr_units.company_id = active_company`).
  - Members of an ACTIVE intermediary (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`) can search ACTIVE downstream partners that share an `ACTIVE` `partner_brand_links` row with the brand being dispatched (`id`, `name`, `type`, `city`, `state` only), and never see upstream inventories or other brands' shipments.
  - `categories` is shared reference data (readable by any authenticated user; writable only by Admin).
- PostgreSQL row-level security is a post-MVP hardening step.

### 2.3 Roles

- **Platform roles:** `SUPER_ADMIN`, `PLATFORM_OPS`, `FRAUD_ANALYST`, `SUPPORT`, `NONE`.
- **Company roles:** `COMPANY_ADMIN`, `MANAGER`, `STAFF`.
- A user may belong to several companies through `company_members`.

**Platform-role permissions**

| Capability | SUPER_ADMIN | PLATFORM_OPS | FRAUD_ANALYST | SUPPORT |
|---|---|---|---|---|
| Read companies, categories, units, shipments | ✓ | ✓ | ✓ | ✓ |
| Manage categories; create, suspend, reactivate a company; invite company members | ✓ | ✓ | — | — |
| Manage internal platform staff (`platform_role`) | ✓ | — | — | — |
| Revoke a unit (emergency); resolve-found | ✓ | ✓ | — | — |
| Read alerts and fraud reports | ✓ | ✓ | ✓ | ✓ |
| Update or resolve alerts and reports; see an alert's scans (device hashes); manage the blocklist | ✓ | — | ✓ | — |
| Read audit logs | ✓ | ✓ | — | — |

Admin **writes** require a `reason`. Admin **reads** are audited automatically, without a reason.

### 2.4 Authentication, active company, and delegated onboarding

**Single login with role routing**
1. Password login (`POST /auth/login` with email + password, Argon2id) or Mobile OTP login (`POST /auth/otp/request` → `POST /auth/otp/verify` with E.164 phone + OTP) returns the user's `platform_role` and `memberships[]`.
2. Exactly one membership → a company-scoped token pair is issued immediately.
3. No memberships but `platform_role ≠ NONE` → a platform token (no `cid`) is issued.
4. Several memberships, or a platform role plus memberships → a single-use `login_ticket` (5 minutes); the client calls `POST /auth/select-company`.
5. No memberships and `platform_role = NONE` → 403 `NO_MEMBERSHIP`.
6. Switching company calls `select-company` again: a new pair is issued and the old refresh token family revoked.
7. Reusing a revoked refresh token revokes its whole family.

**Tokens**
- Access token: 15 minutes, `Authorization: Bearer`. Claims: `sub`, `cid`, `prole`, `jti`, `exp`. **No company-role claim**; the role is always read from `company_members`.
- Refresh token: 30 days, rotated on every use. **Never in a response body.** Sent as cookie `pe_refresh`: `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` on `api.productensure.com`. Tied to its `cid`.
- Platform tokens (no `cid`) reach only the admin router.

**`get_current_user`** runs on every request. It reads the database, with a cache of at most 30 seconds keyed by `(sub, cid)`; up to 30 seconds of staleness after a suspension is accepted.
1. The user exists and is `ACTIVE`.
2. A `company_members` row exists for (`sub`, `cid`); the role comes from that row.
3. The company is `ACTIVE`.

**Suspended company (global platform kill-switch):** 403 `COMPANY_SUSPENDED` on every tenant endpoint except `GET /me` (works with or without `cid`) and `GET /companies/current` (requires `cid`). Only Platform Admin (`SUPER_ADMIN` / `PLATFORM_OPS`) can globally suspend or reactivate a company (`companies.status`); audit history is never deleted.

**Suspended or rejected brand link:**
- **Suspended (`SUSPENDED`, reversible brand-level kill-switch):** A Manufacturer may suspend or reactivate its own `partner_brand_links` row with any downstream partner. Suspending a brand link blocks dispatching, accepting, and selling units belonging to **that brand** (`403 BRAND_LINK_SUSPENDED`), without locking a multi-brand partner out of other brands' operations.
- **Rejected (`REJECTED`, terminal):** A Manufacturer (or Admin) may reject a `PENDING_APPROVAL` `partner_brand_links` row with a required `reason` (audited). Rejected links cannot be reactivated by the brand, cannot receive/dispatch/sell for that brand (`403 BRAND_LINK_REJECTED`), and any re-onboarding attempt by the same GSTIN/phone for that brand returns `409 PREVIOUSLY_REJECTED` (reversible only via a Platform Admin manual override).

**Admin router**
- Requires `platform_role ≠ NONE`; a company-scoped token gets 403.
- Operations on a company take an explicit `company_id` path parameter. The `TenantContext` is built from that parameter, **never** from a token claim.
- Every admin action is recorded in `audit_logs` with `company_id` set (when applicable).

**Delegated onboarding hierarchy & deduplication**
- **Admin → Manufacturers & internal staff:** Platform Ops creates client `MANUFACTURER` companies (and invites their first `COMPANY_ADMIN`). `SUPER_ADMIN` manages internal platform staff (`platform_role`). Admins do not manually onboard downstream distributors, suppliers, dealers, or retailers in normal operations.
- **Manufacturer → Distributors (and direct Suppliers):** `COMPANY_ADMIN` / `MANAGER` of a Manufacturer adds or invites `DISTRIBUTOR` (and direct `SUPPLIER`) partners directly (`partner_brand_links` starts `ACTIVE`), and approves, rejects, or suspends downstream `SUPPLIER`, `DEALER`, and `RETAILER` links.
- **Distributor / Supplier → Downstream Suppliers & Dealers:** `COMPANY_ADMIN` / `MANAGER` of an ACTIVE `DISTRIBUTOR` submits `SUPPLIER` or `DEALER` partners (and an ACTIVE `SUPPLIER` submits `DEALER` partners) with business name, `gstin`, `city`, `state`, and owner phone/email for a brand on which it holds an `ACTIVE` link (`sender.tier_rank < target_type.tier_rank`). The brand link starts `PENDING_APPROVAL` until the Brand Manufacturer approves (`ACTIVE`) or rejects (`REJECTED`) it.
- **Upstream → Retailers (self-onboarding invite link):** `COMPANY_ADMIN` / `MANAGER` of an ACTIVE `DEALER`, `SUPPLIER`, `DISTRIBUTOR`, or `MANUFACTURER` generates a single-use or bounded-use `partner_invites` link (`target_type = RETAILER`) for its brand. The shopkeeper verifies their phone via OTP (`POST /onboarding/otp` → `POST /onboarding/retailer`), submits shop name, optional `gstin`, `city`, and `state`, and receives an `ACTIVE` link to that brand immediately. *(Shop KYC photo upload is deferred to Phase 2.)*
- **OTP-based `INVITED` user activation:** On the first successful `POST /auth/otp/verify` for a user with `status = INVITED`, the backend transitions `users.status` to `ACTIVE`, writes an `audit_logs` row (`action = USER_ACTIVATED_VIA_OTP`), and issues tokens. Subsequent OTP logins for `ACTIVE` users simply issue tokens; `SUSPENDED` users are rejected (`403 USER_SUSPENDED`).
- **Multi-brand deduplication (One Account per Business):** Before creating a new partner `companies` row (or retailer `users` row), onboarding matches by normalized `gstin` (when present) or verified `phone`/`email`. If the partner company already exists on the platform, it is **reused** and a new `partner_brand_links` row is added for the inviting brand—never creating duplicate companies or multiple logins for one shop.
- **Same-company team invites & passwords:** Company admins invite members into their own company. Inviting someone who has no account creates an `INVITED` user with no password. Invite tokens last 7 days, reset tokens 1 hour. Each works once. Only token hashes are stored. Responses to "add member", "forgot password", and `/auth/otp/request` never reveal whether an email/phone exists.
- **Password policy:** at least 12 characters; reject passwords found in a known breached-password list.
- **Login throttling:** 10 failures per account in 15 minutes → 429 for 15 minutes (same message whether or not the email/phone exists); 50 failures per IP in 15 minutes → 429. OTP auth enforces the same rate-limit bounds as §7 (5 OTPs/phone/day, 20/IP prefix/hour, 60s cooldown, 3 attempts, 5-min expiry). Accounts are never permanently locked.

### 2.5 Web security for the verify origin

- **One origin**, `https://verify.productensure.com`, serves the verify page (`/v/...`), the customer PWA, and the public APIs. One device cookie therefore works on every path. The B2B dashboard (`app.productensure.com`) and B2B API (`api.productensure.com`) are separate.
- **Content Security Policy:** `default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'`. No inline scripts, no third-party scripts, **no externally hosted fonts**. Every inserted value is escaped.
- **Origin check** on every public `POST`:
  - If `Origin` is present, it must equal the verify origin exactly.
  - If `Sec-Fetch-Site` is present, it must be `same-origin`.
  - If both are absent, reject.
  - A rejected request is not stored.

---

## 3. Data Model

The complete schema (27 tables, every column, every constraint, enums, privileges and tenant predicates) is in **[database.md](database.md)**. It replaces DB Spec v1.1 entirely: a column that isn't listed there doesn't exist.

### 3.1 Unit lifecycle

**Stored statuses:** `MANUFACTURED`, `IN_TRANSIT`, `IN_CUSTODY`, `AT_RETAILER`, `SOLD`, `MISSING`, `REVOKED`.

**Worked out at read time, never stored:**
- **EXPIRED** — from `batch.exp_date`.
- **Batch-revoked** — a unit counts as REVOKED if its batch has `revoked_at` set.

**LOST is an action, not a status.**

**Allowed transitions.** Anything else → 409. Every transition writes exactly one `unit_status_events` row.

| Action | From | To |
|---|---|---|
| GENERATE | — | MANUFACTURED |
| DISPATCH | MANUFACTURED (brand) or IN_CUSTODY (intermediary) | IN_TRANSIT |
| CANCEL_DISPATCH | IN_TRANSIT | MANUFACTURED (brand) or IN_CUSTODY (intermediary) |
| ACCEPT | IN_TRANSIT | IN_CUSTODY (Distributor/Supplier/Dealer) or AT_RETAILER (Retailer) |
| MARK_MISSING (on acceptance, system) | IN_TRANSIT | MISSING |
| RESOLVE_FOUND (admin) | MISSING | IN_CUSTODY or AT_RETAILER (at shipment receiver) |
| RESOLVE_LOST (brand manufacturer or admin) | MISSING | REVOKED (reason `LOST`) |
| SELL (retailer) | AT_RETAILER | SOLD |
| REVOKE (brand manufacturer recall, admin emergency, key compromise) | any except REVOKED | REVOKED |

A **batch revocation** is one row update on `batches` plus an `audit_logs` entry. It writes no `unit_status_events` rows.

---

## 4. Supply Chain Rules

**Tier ranking (strict downstream DAG):** `MANUFACTURER (1) < DISTRIBUTOR (2) < SUPPLIER (3) < DEALER (4) < RETAILER (5)`.

### 4.1 Dispatch
- **Who:** any ACTIVE `MANUFACTURER`, `DISTRIBUTOR`, `SUPPLIER`, or `DEALER` (never `RETAILER`).
- **Input:** Dispatch supports **unit-level** (`qr_codes[]`, ≤ 5,000) and **batch-level** (`batch_id` + `count`, ≤ 5,000) selection for `receiver_company_id`. Batch-level resolves atomically to the oldest available units (`created_at ASC, id ASC`) held by the sender in `MANUFACTURED` (brand) or `IN_CUSTODY` (intermediary) status.
- **Preconditions** (under row lock):
  - Sender is `ACTIVE`; receiver is `ACTIVE`.
  - `sender.tier_rank < receiver.tier_rank` (no backward, self, or same-tier transfers).
  - Every unit belongs to the **same** brand (`brand_company_id = qr_units.company_id`; mixed-brand shipments are rejected with 422 `MIXED_BRAND_SHIPMENT`).
  - Sender holds every unit: `current_holder_id = sender`, `current_shipment_id IS NULL`, batch not revoked, and status is `MANUFACTURED` (when `sender == brand_company_id`) or `IN_CUSTODY` (when `sender` is an intermediary).
  - If sender is an intermediary, its `partner_brand_links` row with `brand_company_id` is `ACTIVE`.
  - Receiver has an `ACTIVE` `partner_brand_links` row with `brand_company_id`.
- **Locking:** lock units in `id` order.
- **Effect:** `shipments` row created (`brand_company_id`, `sender_company_id`, `receiver_company_id`); units → `IN_TRANSIT`, `current_shipment_id` set, items `PENDING`. If `sender` is an intermediary, its `inventory` row for each dispatched unit becomes `INACTIVE` plus a `DISPATCHED` `inventory_events` row.

### 4.2 Acceptance (once, atomic)
- **Who:** the shipment's `receiver_company_id` (`DISTRIBUTOR`, `SUPPLIER`, `DEALER`, or `RETAILER`). **Input:** scanned QR codes (at most 5,000) and `confirm_missing`.
- **Locking:** shipment row first, then its units in `id` order.
- **Preconditions:** shipment `DISPATCHED`; `receiver_company_id` is the active company; receiver `ACTIVE`; receiver's `partner_brand_links` row with `shipments.brand_company_id` is `ACTIVE`. A second acceptance → 409.
- **Confirmation:** if any unit in the shipment is unscanned and `confirm_missing` isn't `true` → 422 `MISSING_NOT_CONFIRMED`, nothing written.
- **Scanned and in the shipment:** item `ACCEPTED`; unit → `AT_RETAILER` (if receiver is `RETAILER`) or `IN_CUSTODY` (if `DISTRIBUTOR` / `SUPPLIER` / `DEALER`), `current_holder_id` = receiver, `current_shipment_id` cleared; receiver's `inventory` row created/updated as `ACTIVE` plus a `RECEIVED` `inventory_events` row. Units in a revoked batch are still accepted; they can never be dispatched onward or sold.
- **In the shipment, not scanned:** item `MISSING`; unit `MISSING`, `current_shipment_id` cleared.
- **Scanned, not in the shipment:** a `shipment_scan_rejections` row; the unit is unchanged and never added to inventory.
- The same code scanned twice in one acceptance counts once.
- **Shipment status:** `RECEIVED` if `missing_qty = 0`, otherwise `RECEIVED_WITH_DISCREPANCY`.
- The scanning app keeps scans on the device until a submission succeeds.

**Rejection reasons**

| Reason | Meaning | Alert |
|---|---|---|
| `INVALID_CODE` | The code fails §2.1 | `UNEXPECTED_UNIT_IN_DELIVERY`, **HIGH**, no unit, `shipment_id` set |
| `ALREADY_IN_SHIPMENT` | Valid unit `IN_TRANSIT` in a different shipment | `UNEXPECTED_UNIT_IN_DELIVERY`, MEDIUM |
| `WRONG_STATUS` | Valid unit `SOLD`, `REVOKED`, `MISSING`, or `IN_CUSTODY`/`AT_RETAILER` at a different company | `UNEXPECTED_UNIT_IN_DELIVERY`, MEDIUM |
| `FOREIGN_UNIT` | Valid `MANUFACTURED` unit that was never dispatched | `UNEXPECTED_UNIT_IN_DELIVERY`, MEDIUM |
| `ALREADY_HELD` | Valid unit already `IN_CUSTODY` or `AT_RETAILER` at this receiver | None |

Delivery alerts belong to the shipment's brand manufacturer (`fraud_alerts.company_id` = `shipments.brand_company_id`).

### 4.3 Cancel
Sender only, while the shipment is `DISPATCHED`. Units → `MANUFACTURED` (if `sender_company_id == brand_company_id`) or `IN_CUSTODY` (if sender is an intermediary, restoring sender's `inventory` row to `ACTIVE` with a `RESTOCKED` `inventory_events` row); `current_shipment_id` cleared.

### 4.4 Resolving missing units
- **FOUND** (admin only): unit → `AT_RETAILER` (if shipment receiver is `RETAILER`) or `IN_CUSTODY` (otherwise) at `shipment.receiver_company_id`, plus an `ACTIVE` `inventory` row at the receiver (`RECEIVED` event); item `resolution = FOUND`; audited. A correction, not a second acceptance.
- **LOST** (brand manufacturer or admin): unit → `REVOKED` (reason `LOST`); item `resolution = LOST`.

### 4.5 POS sale
- **Who:** `RETAILER` only. **Input:** a scanned QR code.
- **Locking:** lock the unit.
- **Preconditions:** unit `AT_RETAILER`, `current_holder_id` = active retailer, batch not revoked, retailer `ACTIVE`, and retailer's `partner_brand_links` row with `unit.company_id` is `ACTIVE`.
- **Effect:** a `sales` row; unit → `SOLD`; retailer's `inventory` → `INACTIVE` plus a `SOLD` event.
- **Concurrency:** a second concurrent sale waits on the lock, then sees `SOLD` → 409 `ALREADY_SOLD`. The `UNIQUE(qr_unit_id)` violation also maps to 409 `ALREADY_SOLD`.

### 4.6 QR generation
- **Reservation:** `batches.generated_units` means **units reserved**. Creating a job locks the batch row, checks `generated_units + requested_units ≤ total_units`, and adds `requested_units` in the same transaction. If the job finally fails, it gives back `requested_units − progress`. Several jobs on one batch can run at once.
- **PDF & label formats:** Generated by a Celery job using **ReportLab + `segno`** into private object storage (MinIO locally, Cloudflare R2 / AWS S3 in staging/prod via `boto3`). Supported `label_format` values: `A4_4x10` (default), `THERMAL_50x25`, `THERMAL_38x25`, or `CUSTOM` (explicit dimensions in `label_config`). Mandatory human-readable text below each QR: `SKU` and `Batch Number` (optional short product name via `show_product_name`); raw token text is never printed separately from the QR code.
- **Downloads & retention:** Downloads only through signed URLs valid for at most 5 minutes, only by `COMPANY_ADMIN` or `MANAGER`, each audited (`QR_PDF_DOWNLOAD`). Deleted at completion + 30 days, or as soon as the manufacturer confirms printing, whichever comes first.
- **No reprints:** tokens aren't stored, so a damaged label is handled by revoking that unit and generating a new one. Manufacturers are told this before downloading.

---

## 5. Customer Verification

### 5.1 Working out the result (order of priority)

The first matching row is the result, stored as `scan_result`.

| Priority | Condition | `scan_result` |
|---|---|---|
| 1 | Any step of §2.1 fails | `INVALID` |
| 2 | Unit is `REVOKED`, or its batch is revoked | `REVOKED` |
| 3 | Unit is `MISSING`, `MANUFACTURED`, `IN_TRANSIT`, or `IN_CUSTODY`, **or** it has an open alert whose disposition isn't `FALSE_POSITIVE` / `ATTACK_MANUFACTURED` | `VERIFIED_WARNING` |
| 4 | `batch.exp_date` < today | `EXPIRED` |
| 5 | Unit is `AT_RETAILER` or `SOLD` | `VERIFIED` |

If the result is `VERIFIED_WARNING` and the product is also past its expiry date, the expiry line is shown as well (not stored).

### 5.2 Customer-facing wording

| Case | Message |
|---|---|
| VERIFIED, `SOLD` | ✅ *QR VERIFIED. Genuine registered product. Sold by an authorized retailer.* |
| VERIFIED, `AT_RETAILER` | ✅ *QR VERIFIED. Genuine registered product. In stock at an authorized retailer.* |
| WARNING, not yet at a retailer (`MANUFACTURED` / `IN_TRANSIT` / `IN_CUSTODY`) | 🟡 *QR VERIFIED. Registered product. Warning: this product has not been delivered to an authorized retailer yet. Please check with the manufacturer.* |
| WARNING, `MISSING` or open alert | 🟡 *QR VERIFIED. Registered product. Warning: unusual activity detected for this product. Please check with the manufacturer.* |
| EXPIRED | 🟡 *QR VERIFIED. Genuine registered product. ⚠ Expired on {exp_date}. Do not consume or use.* |
| INVALID | 🔴 *INVALID QR. This code does not exist in our records.* |
| REVOKED | 🛑 *REVOKED. This product has been recalled or invalidated by the manufacturer.* |

**Public product & batch details**
- For `VERIFIED`, `VERIFIED_WARNING`, `EXPIRED`, and `REVOKED`, the public page/response may show safe package label metadata: brand name, product name, category, pack size, MRP, consumer helpline, batch number, manufacturing date, and expiry date.
- For `INVALID`, no product or batch details are returned.

**Rules**
- Never use the words "fake" or "counterfeit".
- Never show retailer, dealer, distributor, or supplier names, cities, sale dates, staff, internal reasons or anyone's personal data.
- The 🟡 text is the same whatever the internal reason; it never says "missing from a shipment".

### 5.3 Image quality (in-app scanner only)
- Runs only on the phone. Never a security signal. Images are never uploaded.
- **Decode first.** If the QR decodes, verify immediately, whatever the quality.
- If decoding fails: quality < 0.5 → *"Image too blurry. Please hold still and rescan."*; quality ≥ 0.5 → *"QR not detected. Please try again."*
- Customers using the phone's built-in camera app skip this entirely. The verify URL works in a bare browser with no JavaScript.

### 5.4 Showing a result versus counting a scan

**`GET /v/{path}` shows the result**
- Always 200 for any path under `/v/` (malformed or over-long paths show the INVALID page).
- Works out the result (§5.1) and returns **server-rendered HTML** that works with JavaScript off.
- **Writes to no database table.** Permitted side effects: setting the device cookie and increasing Redis counters.
- Headers: `Cache-Control: no-store, private`, `X-Robots-Tag: noindex, nofollow`, the §2.5 CSP.
- Preview metadata (`og:*`, `<title>`) is generic and never contains the result.
- `HEAD`: headers only; no cookie, no nonce, nothing counted.
- Embeds a scan nonce (§5.6), unless the request is over a rate limit (§5.8).

**`POST /api/v1/scan-events` (beacon) counts a scan from the web page**
- Sent when `document.visibilityState === 'visible'` and the page has been visible for at least 1.5 seconds. The timer starts when the page **becomes visible**, not on HTML load.
- Server checks, in order: Origin check (§2.5); nonce signature in constant time with a known `nkv`; nonce at most 10 minutes old; insert the row (`UNIQUE(scan_nonce)` enforces single use).
- Returns **204 for every well-formed request**, whether counted, replayed or classified as a bot. Bad, expired or unknown-key nonce → 400.
- A unique-constraint failure increases a per-IP metric; alarm above 50 per minute per IP.
- The row stores `result_shown` (from the signed nonce, audit only) and `scan_result` (**recomputed from the current database state**; the only value fraud rules read).

**`POST /api/v1/verify` (in-app scanner) shows and counts in one call**
- Input: the scanned code. Returns the result and writes the row with `source = IN_APP`. No nonce.
- Same Origin check, device cookie, classification and rate limits as the web path. Trusted no more than the web path.
- The response never contains the unit status, unit ID, whether the scan was counted, or why.

### 5.5 Device identity
- **No browser fingerprinting.**
- The device ID is **issued by the server**: a random 128-bit ID plus an HMAC signature with a server key, in cookie `pe_device`: `HttpOnly; Secure; SameSite=Lax; Path=/`, 1 year. Set by the GET when there's no valid cookie.
- `SameSite=Lax` is required: it keeps the ID stable when people arrive from WhatsApp, email or scanner apps, and blocks the cookie on cross-site POSTs.
- Missing, unsigned or wrongly signed → `NO_DEVICE`. **Client-supplied IDs are never accepted.**
- Only a peppered HMAC of the ID is stored (`device_id_hash`).
- The privacy notice discloses a pseudonymous functional cookie used for fraud detection.
- Clearing cookies or incognito creates a new device; Rule MULTI_DEVICE's network-diversity condition limits the inflation.

### 5.6 Scan nonce
- **Payload:** `pe2|{nkv}|{token_hash or INVALID}|{result_shown}|{issued_at}|{128 random bits}`.
- Signed with a **nonce key**, separate from the QR keys. Current and previous nonce keys are loaded from secret storage.
- **Routine rotation:** retire the old key and delete it 15 minutes later (10-minute life + 5 minutes clock skew).
- **Compromise:** remove the key immediately. Beacons signed with it are rejected; rendered pages are unaffected, those scans just aren't counted.

### 5.7 Classification

| Check, in order | Result |
|---|---|
| Fails the Origin check | Request rejected, not stored |
| Over a rate limit (§5.8) | `counted=false`, `OVER_RATE_LIMIT` (in-app path; a web page over the limit gets no nonce) |
| No valid device cookie | `counted=false`, `NO_DEVICE` |
| Known bot / link-preview user agent (config list, no deploy needed) | `counted=false`, `BOT_USER_AGENT` |
| IP in a known datacenter or cloud range (config list) | `counted=false`, `DATACENTER_IP` |
| Same device and unit already counted within 10 minutes | `counted=false`, `DUPLICATE_WINDOW` |
| Otherwise | `counted=true` |

Rows that aren't counted are kept for analysts.

### 5.8 Rate limits — over the limit means "not counted", never "no result"

| Limit (Redis, configurable) | Default | Over the limit |
|---|---|---|
| Result-page GETs per IP | 60/min | Page renders normally, **without a nonce or new cookie** |
| Result-page GETs per IP prefix (/24 IPv4, /48 IPv6) | 600/min | Same |
| New device cookies per IP prefix | 100/min | No new cookie, so `NO_DEVICE` |
| Invalid / unknown token attempts per IP | 30/min | Still renders INVALID; raises an operations alarm |
| In-app verify calls per IP | 60/min | Result returned; row stored with `OVER_RATE_LIMIT` |

Outright denial-of-service floods are handled at the edge (WAF/CDN), not in the application.

---

## 6. Fraud Detection

### 6.1 Results shown on the page (not alerts)
An invalid signature or unknown token shows **INVALID**; a revoked unit or batch shows **REVOKED**. Neither creates a fraud alert. Brute-force patterns are caught by the Redis counter alarm.

### 6.2 Alert rules

Rules read only rows with `counted = true` **and** a `device_id_hash` not in `device_blocklist`. Because the blocklist is applied when the rules run, blocking a device also excludes its past scans, without editing the append-only table.

| Rule | Condition | Severity / confidence |
|---|---|---|
| **MULTI_DEVICE** | A `SOLD` unit with 3+ **distinct** `device_id_hash` values (a distinct count, not a row count) in 24 hours, **and** 2+ distinct `ip_prefix_hash` values | HIGH |
| **IMPOSSIBLE_TRAVEL** | Two counted scans of one unit at least 500 km apart and less than 2 hours apart, based only on approximate IP-derived region centroids (offline MaxMind `GeoLite2-City.mmdb`, fallback `region_code = null`) | MEDIUM, always LOW confidence (lower-priority queue). User-shared/permission-based location is deferred; the client never submits coordinates in the MVP |
| **SCANNED_MISSING_UNIT** | A counted scan of a `MISSING` unit | HIGH |
| **SCANNED_PRE_RETAIL_UNIT** | A counted scan of a `MANUFACTURED`, `IN_TRANSIT`, or `IN_CUSTODY` unit | MEDIUM (may be internal or wholesale staff) |
| **UNEXPECTED_UNIT_IN_DELIVERY** | §4.2 rejection table | HIGH for `INVALID_CODE`, otherwise MEDIUM |

- All thresholds (3 devices, 2 prefixes, 500 km, 2 hours, 10-minute dedup window) are config values.
- One open alert per unit and type; new evidence is appended to its `reason`.

### 6.3 Investigation
- Workflow: `DETECTED` → `INVESTIGATING` (assigned) → `RESOLVED`. `RESOLVED` is final.
- Resolving requires a `disposition` and a `resolution_reason`.
- `ATTACK_MANUFACTURED` requires the analyst to name the devices to block; each must appear in the alert's scans. They're added to `device_blocklist`, which removes them from all rule calculations, past and future.
- `FALSE_POSITIVE` and `ATTACK_MANUFACTURED` stop the alert causing the 🟡 warning.
- Manufacturers see their own alerts read-only (without internal reason or disposition), plus read-only **Stock 360°** tier distribution counts (`manufactured`, `in_transit`, `at_distributor`, `at_supplier`, `at_dealer`, `at_retailer`, `sold`, `missing`, `revoked`) for their own brand. Intermediaries and retailers never see fraud alerts or scan events.

### 6.4 Known limits (accepted for the MVP)
- **Mobile prefix rotation:** one phone may appear on several prefixes → possible false MULTI_DEVICE. Device diversity is the main condition.
- **CGNAT:** many users share one prefix → some alerts are missed. Never lower the prefix threshold below 2.
- **IP-based location** uses offline `GeoLite2-City.mmdb` mapped to `region_centroids` (weak under VPNs/CGNAT, so it only ever gives LOW confidence; requires CC BY-SA 4.0 attribution on the privacy/about page).
- **Real devices plus residential proxies** can still trigger MULTI_DEVICE. Accepted because alerts never reach customers and analysts can block devices.
- **JavaScript-off visitors** see results but aren't counted.

---

## 7. Fraud Reports and OTP

- Submitting a report requires a mobile OTP.
- OTP: expires after 5 minutes; at most 3 attempts; 60-second resend cooldown; at most 5 OTPs per phone per day and 20 per IP prefix per hour.
- At most 5 reports per phone per day.
- The report takes an optional scanned code and a description (at most 2,000 characters). No name, email or photo is collected.
- If the code resolves to a unit, `qr_unit_id` is set and the raw code isn't stored. Otherwise only a keyed HMAC of the normalized code is stored in `reported_code_hash`; the raw code is never persisted. **No 404 in either case.**
- Retrying an already-used OTP with the same payload returns the same report (no duplicate). The OTP challenge stores a keyed HMAC request fingerprint for this comparison, not a second copy of the request; the fingerprint includes the submitted OTP so a different payload is rejected.
- The phone number is stored only as an HMAC with a server secret, and is never shown to anyone. Encrypted storage and contacting reporters are deferred.
- The SMS provider sits behind an interface (`SMSProvider`), configured per environment (`ConsoleSMSProvider` in dev/CI, `MSG91Provider` with India DLT compliance in staging/prod). Register DLT sender IDs and OTP templates 1–2 weeks before pilot.

---

## 8. Idempotency

- **Every authenticated `POST` on the B2B API, except `/auth/*`, requires the `Idempotency-Key` header** (UUID v4). `PATCH` and `DELETE` are idempotent by design and don't take it. Public endpoints (including `/onboarding/*` and the verify origin) never take it.
- The key is scoped to `(user_id, active company, method + route template, key)`. Platform-mode requests use a null company scope. The request fingerprint covers uppercase method, route template, canonically serialized path parameters, query parameters sorted by name (repeated-value order preserved), and a request body canonicalized using RFC 8785 JSON Canonicalization Scheme. Recheck identity, company membership and authorization before replaying a stored response.
- **Claim:** insert a `PROCESSING` row; `UNIQUE NULLS NOT DISTINCT(user_id, company_id, endpoint, idempotency_key)` makes the claim atomic without sharing keys or responses across companies.
- Same key, same payload, `COMPLETED` → the original response status and body. Deterministic contract headers are reconstructed from the stored response; volatile headers are regenerated.
- Same key, same payload, `PROCESSING` → 409 `REQUEST_IN_PROGRESS`. A row stuck in `PROCESSING` for more than 60 seconds may be reclaimed.
- Same key, different payload → **422** `IDEMPOTENCY_KEY_REUSED`.
- Success or 4xx → store the response, mark `COMPLETED`. 5xx → delete the row so the client can retry.
- **After a 4xx, a corrected retry must use a new key.**
- Records expire after 24 hours; a daily job removes them.

---

## 9. Development Phases

0. **Pre-Phase-1 Restructure:** Align local `.venv` and Docker to Python `3.12`; `git mv` empty `backend/app/` → `backend/src/productensure/` and root `docker-compose.yml` → `infra/docker-compose.yml`; delete empty `frontend/tailwind.config.ts`, `docs/design.md`, `docs/workflow.md`, `docs/api-spec.yaml`; configure Nginx + `mkcert` HTTPS (`verify.localhost`, `app.localhost`, `api.localhost`) and MinIO.
1. **Foundation:** Docker (`postgres`, `redis`, `minio`, `nginx`, `backend`, `frontend`, `worker`), PostgreSQL, FastAPI, React pure-CSS SPA/PWA, Celery. Migration 001 (citext, enums, all 27 tables). Roles `pe_migrator` and `pe_app` with their privileges. Seed region centroids, initial categories, and demo data (1 admin, 1 manufacturer with category/product/batch, 1 distributor, 1 supplier, 1 dealer, 1 retailer).
2. **Auth, tenancy, and delegated onboarding:** Argon2id password login, Mobile OTP login (`INVITED` → `ACTIVE` on first OTP verify), login ticket, select-company, refresh cookie and families, team & partner invites, password reset, login throttling, `get_current_user`, `TenantContext` repositories, `mypy --strict` in CI, the tenant route test, the admin router and platform-role matrix, `partner_brand_links` deduplication, terminal `REJECTED` handling & brand-level kill-switch.
3. **Categories, products, and batches:** Admin category CRUD, manufacturer product CRUD (with `category_id`, `pack_size`, `consumer_helpline`), composite foreign keys, check constraints, batch revocation.
4. **QR and crypto:** key ring from config, signing and verification, reservation, ReportLab + `segno` Celery PDF job with configurable `label_format`, MinIO/S3/R2 storage with signed URLs, PDF retention.
5. **Multi-tier supply chain:** partner directory, flexible custody dispatch (`sender.tier_rank < receiver.tier_rank`, single-brand shipment invariant, unit-level & batch+count selection), `GET /inventory` + `GET /inventory/summary`, atomic acceptance across Distributor/Supplier/Dealer/Retailer with rejections and alerts, `IN_CUSTODY` / `AT_RETAILER` inventory lifecycle, `MISSING`, cancel, resolve-missing, manufacturer Stock 360°.
6. **POS and sales:** retailer-only locked sale (enforcing active `partner_brand_links`); unique violation → 409.
7. **Customer verification:** the verify page (CSP, self-hosted fonts, safe public product/batch metadata), device cookie, nonce, beacon, in-app verify, classification, rate limits, wording, image quality, OTP and fraud reports.
8. **Fraud and admin:** alert rules, one open alert per unit and type, investigation workflow, dispositions, blocklist, manufacturer read views.
9. **Pilot:** real mobile cameras and printed labels; penetration test including cross-site beacon and manufactured-device attacks; QR generation load test.

---

## 10. Acceptance Criteria

### Security, tenancy, and onboarding
- [ ] Access to another tenant's data → 404.
- [ ] A tenant route that bypasses a tenant-scoped repository fails CI.
- [ ] QR and nonce key material never appears in the frontend, logs or PDFs.
- [ ] A globally suspended company → 403 `COMPANY_SUSPENDED`, except `/me` and `/companies/current`.
- [ ] A suspended brand link blocks dispatch, acceptance, and POS sale for that brand (`403 BRAND_LINK_SUSPENDED`) without blocking other brands held by the same partner.
- [ ] Onboarding an existing retailer/partner (matched by GSTIN or verified phone) for a second brand reuses the single company/user account and adds a `partner_brand_links` row instead of creating duplicates.
- [ ] First successful OTP login for an `INVITED` user activates the account (`INVITED` → `ACTIVE`) and logs `USER_ACTIVATED_VIA_OTP` to `audit_logs`.
- [ ] Rejecting a `PENDING_APPROVAL` link marks it terminally `REJECTED`; re-onboarding for that brand returns `409 PREVIOUSLY_REJECTED` unless cleared by Admin Ops.
- [ ] No role claim in the token. A forged `cid` → 403.
- [ ] Reusing a refresh token revokes its whole family. The refresh token never appears in a response body.
- [ ] The admin router rejects company tokens; each platform role can do only what §2.3 allows (`SUPER_ADMIN` only for staff management); admin writes need a `reason` and are audited.
- [ ] "Add member", "forgot password", and Mobile OTP login request responses are identical whether or not the email/phone exists.
- [ ] Login throttling triggers at the §2.4 thresholds.
- [ ] Public verification exposes no personal data or supply-chain party identities.

### Schema and integrity
- [ ] Migration 001 creates citext first, then the enums, then all 27 tables, with every constraint in [database.md](database.md).
- [ ] `UPDATE` or `DELETE` on any append-only table as `pe_app` → `InsufficientPrivilege`.
- [ ] Every transition not in §3.1 → 409; every allowed transition writes exactly one status history row.
- [ ] At most one company has an `ACTIVE` `inventory` row per `qr_unit_id` (enforced by partial unique index).
- [ ] Two concurrent sales of one unit → 1 success, 1 × 409.
- [ ] Idempotency: same key and payload → identical response; different payload → 422; in progress → 409.

### QR
- [ ] Tampered signature → INVALID. Unknown `kv` → INVALID. An old `kv` still verifies after rotation.
- [ ] A unit signed with a `COMPROMISED` key and revoked shows REVOKED, not INVALID.
- [ ] Two concurrent QR jobs can never reserve more than `total_units`. A failed job returns its unused reservation.
- [ ] PDF downloads are audited; an expired or printed PDF → 410.

### Supply chain
- [ ] Backward, self, or same-tier dispatch (`sender.tier_rank >= receiver.tier_rank`) → 422 `INVALID_TIER_DIRECTION`.
- [ ] Dispatching units from two brands in one shipment → 422 `MIXED_BRAND_SHIPMENT`.
- [ ] Dispatching or accepting without an `ACTIVE` `partner_brand_links` row → 403 / 422.
- [ ] A second acceptance → 409.
- [ ] Unconfirmed missing units → 422 and nothing written.
- [ ] Units not scanned at acceptance → unit `MISSING`, `current_shipment_id` cleared.
- [ ] Each rejection reason in §4.2 is recorded with the right alert (none for `ALREADY_HELD`).
- [ ] Dispatching a unit that's already in an active shipment → 409.
- [ ] Batch-level dispatch (`batch_id` + `count`) locks and assigns the oldest available units (`created_at ASC, id ASC`); `GET /inventory/summary` accurately reports `available_qty` and `reserved_qty`.
- [ ] A unit in a revoked batch can be accepted but not sold or dispatched onward.
- [ ] RESOLVE_FOUND and RESOLVE_LOST behave as in §4.4 and are audited.

### Customer verification
- [ ] Each row of §5.1 shows the matching §5.2 wording; an expired unit with a warning shows both lines; `INVALID` shows no product or batch details.
- [ ] "Fake" and "counterfeit" never appear in any public response.
- [ ] No public response contains a retailer, dealer, distributor, or supplier name, city, sale date, unit status or unit ID.
- [ ] A blurry image → a rescan prompt, never a judgement about the product.
- [ ] The GET works with JavaScript off and writes no database rows. `HEAD` sets no cookie.
- [ ] Preview metadata never contains the result.

### Scan recording
- [ ] 10 GETs with WhatsApp, Slack or Telegram preview user agents → 0 rows, 0 alerts.
- [ ] A beacon with no nonce, a forged nonce, or one older than 10 minutes → rejected. A replay → still exactly 1 row.
- [ ] A nonce altered to point at another unit fails the signature check.
- [ ] A unit revoked between the GET and the beacon → `scan_result` = `REVOKED`; `result_shown` keeps its original value.
- [ ] A prerendered page that's never shown → 0 rows.
- [ ] 5 reloads within 10 minutes → 1 counted scan.
- [ ] A cross-site beacon → rejected. A manufactured-device attack using nonces plus cross-site beacons → 0 counted devices.
- [ ] A client-invented device ID → `NO_DEVICE`.
- [ ] Arriving from another app (WhatsApp, email) keeps the same `device_id_hash` (confirms `Lax`).
- [ ] Over the per-prefix limit, the result page still renders, with no nonce and no new cookie; other prefixes unaffected.
- [ ] A headless browser on a datacenter IP → `counted=false`, `DATACENTER_IP`.
- [ ] Beacon and in-app responses never reveal whether a scan was counted.

### Fraud and reports
- [ ] 3 devices on 1 prefix → no MULTI_DEVICE. 3 devices on 2+ prefixes → fires once.
- [ ] A shared group chat with 2 real customers → no alert.
- [ ] `ATTACK_MANUFACTURED` → the named devices are excluded from past and future rule calculations; the 🟡 warning clears.
- [ ] IMPOSSIBLE_TRAVEL from IP locations → LOW confidence, never shown to customers.
- [ ] OTP limits (expiry, attempts, cooldown, daily caps) are enforced; a report with an unknown code is stored without a 404.

---

## 11. Deferred (not blocking the MVP)

- Shop KYC photo upload (`companies.shop_photo_key` upload endpoint, MIME/size validation, `KYC_REVIEW` state, Admin/Brand preview).
- Parent–child master carton / case-level QR aggregation for wholesale bulk scanning.
- WhatsApp Business OTP delivery (secondary channel alongside MSG91 SMS).
- Encrypted storage of fraud reporters' phone numbers, and contacting reporters.
- Damaged returns (`dealer/returns`) and resales (they need the `sales` and `inventory` rules relaxed and reverse-custody checks).
- Formal supplier shortage request tickets (`supplier/shortage`).
- PostgreSQL row-level security.
- Webhooks, SAP/ERP integration settings, bulk CSV import, SSO.
- Deep BI analytics charts and static CMS support pages (FAQs, feedback, contact-us).

---

## 12. Rejected decisions — do not reintroduce

| Rejected | Why |
|---|---|
| `SameSite=Strict` on the device cookie | Arrivals from other apps don't send the cookie, so a new ID overwrites it; one person becomes many devices and triggers false MULTI_DEVICE alerts |
| A 429 on the result page or in-app verify | A carrier's CGNAT would refuse verification to real customers. Over the limit means "not counted" |
| Deleting QR keys after a date | Genuine expired products would show INVALID |
| Constant-time / padded responses | Nothing is secret; the status is public to anyone holding the QR. Timing tests are flaky |
| Distinguishing replay from retry by timing | Can't tell them apart; replays already do nothing. A counter and an alarm are enough |
| An idempotency key on verify, beacon or other public endpoints | Anonymous endpoints; the dedup window covers retries |
| `exp_date` in the nonce | The result is recomputed when the beacon arrives |
| `REJECTED_FOREIGN_UNIT` as a scan result | Mixes supply-chain scans with customer scans; rejections have their own table |
| `LOST` or `EXPIRED` as a stored unit status | LOST is an action that sets REVOKED; EXPIRED is a date worked out at read time |
| Rewriting every unit row to revoke a batch | Batch revocation is worked out at read time |
| Reprinting labels from stored tokens | Tokens are never stored; revoke and regenerate instead |
| Trusting a device ID supplied by the client | The PWA is public code; such IDs can be invented |
| Server-side image quality / uploading images on verify | Privacy and bandwidth; a decoded token is exact anyway |
| "Fake" / "counterfeit" wording to customers | Signals are for investigation and are admin-only |
| Showing sale date, city or retailer to customers | Business and personal data leak; SOLD is simply genuine |
| Microservices for the MVP | A modular monolith is simpler and enough |
| Manual inventory count overrides (`stock-update`) | Breaks unit-level chain of custody; stock must change only via shipment acceptance, dispatch, sale, or revocation |
| Brand-triggered global company suspension | One brand must not lock a multi-brand retailer out of selling other brands; brands suspend `partner_brand_links` only, while Admins control `companies.status` |
| `ALREADY_SOLD` as a customer warning | Genuine buyers scanning after POS billing would see false warnings; `SOLD` is verified, and cloned labels trigger `MULTI_DEVICE` / `IMPOSSIBLE_TRAVEL` warnings |
| Native mobile apps (iOS/Android) | Mobile verify web page (no-JS) + `/app/` PWA + responsive B2B SPA cover both audiences with no app-store overhead |
| Single SPA for customer verify & B2B | Verify must render server-side with JS off and requires separate origin/cookie/CSP isolation |
| Blockchain ledger in MVP | Signed append-only PostgreSQL audit/event tables (`pe_app` `INSERT`/`SELECT` only) provide immutability without operational/latency overhead |

---

## 13. Role Modules & Screen Specifications (`SCR-*`)

Full design tokens (`portal.css`), responsive breakpoints, and component/route mappings are specified in **[FRONTEND.md](FRONTEND.md)**.

### 13.1 Module Responsibilities by Role

| Role | Origin & Surface | Core Responsibilities | Visibility Boundary |
|---|---|---|---|
| **Admin** (`SUPER_ADMIN`, `PLATFORM_OPS`, `FRAUD_ANALYST`, `SUPPORT`) | `app.productensure.com` (Desktop SPA) | Create/manage product `categories`; onboard/suspend/reactivate `companies` (global kill-switch); manage internal staff (`SUPER_ADMIN`); resolve `MISSING` units (`FOUND`/`LOST`); investigate & resolve `fraud_alerts`, `device_blocklist`, and customer `fraud_reports`; inspect `audit_logs` | Cross-tenant via `/api/v1/admin/*` only; writes require `reason` |
| **Manufacturer** (`MANUFACTURER`) | `app.productensure.com` (Desktop SPA) | Manage `products` & `batches`; reserve/generate/download QR label PDFs & revoke batches/units; onboard/approve/reject/suspend own `partner_brand_links`; view **Stock 360°** across tiers; dispatch factory shipments; view read-only brand `fraud_alerts` & `scan_events` | Own brand only (`company_id = active_company`); never sees competitors or raw fraud-report phones |
| **Distributor** (`DISTRIBUTOR`) | `app.productensure.com` (Desktop SPA) | Regional/city stockist: accept incoming shipments (`IN_CUSTODY`), submit local `SUPPLIER` / `DEALER` partners (`PENDING_APPROVAL` for Brand approval), issue Retailer invite links, dispatch to Suppliers/Dealers/Retailers | Own shipments, held inventory & own invited/linked downstream partners only |
| **Supplier** (`SUPPLIER`) | `app.productensure.com` (Desktop SPA) | Sub-stockist / bulk supplier: accept incoming shipments from Manufacturers/Distributors (`IN_CUSTODY`), submit local `DEALER` partners (`PENDING_APPROVAL`), issue Retailer invite links, monitor held `inventory`, dispatch downstream to Dealers/Retailers | Own shipments & held inventory only; never sees other brands' shipments or fraud analytics |
| **Dealer** (`DEALER`) | `app.productensure.com` (Desktop SPA + Mobile browser) | Sub-dealer / local wholesaler: accept incoming shipments, generate Retailer WhatsApp/referral invite links (`partner_invites`), dispatch small lots to Retailers | Own shipments, held inventory & linked Retailers for dispatched brand only |
| **Retailer** (`RETAILER`) | `app.productensure.com` (Responsive SPA — mobile-usable) | Self-onboard once via invite link + Mobile OTP across multiple brands; accept incoming deliveries; hold shelf `inventory`; scan QR at billing (`POST /sales`) to lock unit `SOLD` | Own incoming shipments, shelf inventory & sales only; never sees upstream stock or alerts |
| **Customer** (No login) | `verify.productensure.com` (Mobile HTML + `/app/` PWA) | Scan product QR via native camera (`/v/...`) or PWA scanner (`/app/`) to view authentic/warning/expired/revoked/invalid status + safe label metadata; report suspicious products via Mobile OTP | Zero auth; zero seller/city/sale-date or fraud-signal exposure |

### 13.2 Core Screen Catalogue (MVP)

| Screen ID | Portal | Screen | Key Elements & Backend Backing |
|---|---|---|---|
| `SCR-AUTH-01` | Shared (`app.`) | Unified Login & Switcher | Split layout (`.pub-shell`); Email+Password tab (`/auth/login`) + Mobile OTP tab (`/auth/otp/request`, `/auth/otp/verify`); `SelectCompanyPage` for multi-company/platform switching |
| `SCR-ONB-01` | Public (`app.`) | Retailer Self-Onboarding | Invite-link landing (`/onboarding?invite=...`); phone OTP verification (`/onboarding/otp`) + Shop Name, optional GSTIN, City, State (`/onboarding/retailer`) |
| `SCR-ADM-01..06` | Admin (`app.`) | Dashboard, Categories, Companies, Staff, Fraud Alerts/Reports, Audit Logs | KPIs, category CRUD, company creation & global suspend/reactivate, `SUPER_ADMIN` staff matrix, alert investigation (`INVESTIGATING`/`RESOLVED` + device blocklist), customer fraud reports queue, audit log viewer |
| `SCR-MFG-01..06` | Manufacturer (`app.`) | Dashboard, Products & Batches, QR Jobs, Partners & Approvals, Stock 360° & Shipments, Fraud Alerts | Product/batch forms, batch revocation, QR job reservation (`label_format` selector) & 5-min PDF download + `confirm-printed` warning, `partner_brand_links` add/approve/reject/brand-suspend + invite generator, Stock 360° tier distribution bar/table (`GET /stock-360`), dispatch & read-only alert/scan-event views |
| `SCR-CUST-01..04` | Distributor / Supplier / Dealer (`app.`) | Dashboard, Incoming Receipt (`stock-receipt`), Held Inventory, Outgoing Dispatch & Partner Invites | Shared tier-scoped custody views: offline-buffered QR scan acceptance with `confirm_missing` & rejection summary, grouped inventory (`GET /inventory/summary`) & unit inventory (`GET /inventory`), downstream partner selector + batch/unit dispatch (`POST /shipments`), Distributor/Supplier downstream partner-add (`POST /partners`) & invite links (`POST /partner-invites`) |
| `SCR-RTL-01..04` | Retailer (`app.`) | Dashboard, Stock Receipt, Shelf Inventory, POS Scan-to-Sell | Mobile-friendly camera/scanner receipt (`POST /shipments/{id}/accept`), multi-brand shelf inventory (`GET /inventory`), POS billing lock (`POST /sales` → `SOLD` + `409 ALREADY_SOLD` guard), sales history |
| `SCR-VER-01..03` | Customer (`verify.`) | No-JS Result Page (`/v/...`), PWA Scanner (`/app/`), OTP Fraud Report | Mobile-first `.mobile-frame` with priority result banner (§5.2), safe product & batch card (D3), optional PWA camera + client quality check (§5.3), Mobile OTP fraud report form (§7); zero `"fake"`/`"counterfeit"` copy |
