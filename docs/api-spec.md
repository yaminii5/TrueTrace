# ProductEnsure — API Specification v1.1.2

| | |
|---|---|
| **Status** | Final. Every MVP endpoint. Replaces API v1.0–v1.1.1. |
| **Date** | 2026-12-03 |
| **Written against** | [PRD.md](PRD.md) v2.1.3 and [database.md](database.md) v2.1.2 |
| **Format** | REST / JSON |

> `docs/api-spec.yaml` will be generated from the FastAPI app at build time (never hand-maintained).

---

## 0. Conventions

### 0.1 Hosts

| Host | Serves |
|---|---|
| `https://app.productensure.com` | B2B dashboard (static) |
| `https://api.productensure.com` | B2B API: §1–§9, §11 |
| `https://verify.productensure.com` | Public verify page, customer PWA, public APIs (§10) |

- CORS on `api.productensure.com`: only `https://app.productensure.com`, with credentials.
- CORS on `verify.productensure.com`: none; everything there is same-origin.

### 0.2 Authentication
- Access token: `Authorization: Bearer <token>`, 15 minutes.
- Refresh token: cookie `pe_refresh` (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`), 30 days, rotated on every use. Never in a response body.
- **Public** endpoints need neither.

### 0.3 Errors
**RFC 9457 Problem Details** (successor to RFC 7807), content type `application/problem+json`.

| Field | Meaning |
|---|---|
| `type` | URL of the error type |
| `title` | Short summary |
| `status` | HTTP status |
| `code` | Stable machine-readable code from §12 |
| `detail` | Human-readable, no internal data |
| `instance` | Request path |
| `errors[]` | `VALIDATION_FAILED` only: `{ field, message }` |

Never stack traces, SQL, or other tenants' identities.

Example:
```json
{
  "type": "https://api.productensure.com/problems/not-found",
  "title": "Not found",
  "status": 404,
  "code": "NOT_FOUND",
  "detail": "The requested resource was not found.",
  "instance": "/api/v1/products/..."
}
```
For validation failures, `errors` is an array of `{ field, message }`. Do not include rejected QR values or submitted secrets in error details.

### 0.4 Status-code rules
- **404** means "doesn't exist" or "belongs to another tenant", and never says which.
- **429** only on the B2B API and the OTP/report endpoints. **`/v/*` and `/api/v1/verify` never return 429.**

### 0.5 Idempotency
- `Idempotency-Key: <UUID v4>` is required on every authenticated B2B `POST` except `/auth/*`. Marked **[I]**. Public endpoints (including `/onboarding/*` and verify endpoints) never take it.
- The key scope is `(authenticated user, active company, method + route template, key)`. For platform-mode requests, `active company` is `null`; the database treats null as a scope value, not as a wildcard.
- The request fingerprint covers the uppercase method, route template, path parameters serialized in their declared canonical formats, query parameters sorted by name (repeated values preserve request order), and request body canonicalized using RFC 8785 JSON Canonicalization Scheme. A key used for a different target resource or payload is a different-payload conflict, not a replay.
- Missing → 400 `IDEMPOTENCY_KEY_MISSING`.
- Same key + same payload → the original status and body. Deterministic contract headers (such as `Location`) are reconstructed from the stored response; volatile headers (for example `Date`, trace IDs, and rate-limit counters) are regenerated.
- Same key + different payload → 422 `IDEMPOTENCY_KEY_REUSED`.
- Still processing → 409 `REQUEST_IN_PROGRESS`.
- After any 4xx, retry with a **new** key.
- Authentication, active-company membership, and authorization are rechecked before a stored response is replayed. A response is never replayed across company scopes.
- A `Location` header on a replay is derived from the stored resource identifier and the endpoint's canonical path.

### 0.6 Formats
- Timestamps ISO 8601 UTC with `Z`; dates `YYYY-MM-DD`; money as decimal strings (`"12.50"`); IDs as UUIDs.
- QR codes in requests are at most 200 characters and may be `"{kv}.{token}.{sig}"` or a full `https://verify.productensure.com/v/...` URL; the server accepts either. Trim surrounding ASCII whitespace. A full URL must use the exact verify origin and is normalized to its parsed `/v/{kv}.{token}.{sig}` code.
- Request bodies use `application/json`. Unless marked optional (`?`) or nullable (`| null`), fields are required and non-null. An omitted field is distinct from an explicit `null`.
- A `201` response includes a `Location` header when the created resource has a canonical URL. An asynchronous operation with a status resource identifies that URI in `Location`; the endpoint defines whether such a resource exists.

### 0.7 Pagination
`?cursor=<opaque>&limit=<1–100, default 20>` → `Page<T>` from §0.10.
- Default ordering is `created_at DESC, id DESC`. Where a resource has no `created_at`, use its primary event time descending, then `id DESC`; sales use `sold_at DESC, id DESC`, and alerts use `detected_at DESC, id DESC`. Any override is stated by the endpoint. Nested arrays have the order stated by their endpoint.
- The opaque cursor is bound to the ordering and query filters; clients must not construct or modify it.
- An omitted cursor starts the first page. `next_cursor: null` means there are no further pages. Invalid or filter-mismatched cursors return 422 `VALIDATION_FAILED`.

### 0.8 B2B rate limits
- Default 300 requests per minute per user. Headers `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.
- Over → 429 `RATE_LIMITED` with `Retry-After`. Login limits: PRD §2.4.

### 0.9 Role shorthand
**CA** = COMPANY_ADMIN · **MG** = MANAGER · **ST** = STAFF · **Mfr** = active company is `MANUFACTURER` · **Dst** = `DISTRIBUTOR` · **Sup** = `SUPPLIER` · **Dlr** = `DEALER` · **Rtl** = `RETAILER` · **Upstream** = `Mfr | Dst | Sup | Dlr` · **Holder** = `Dst | Sup | Dlr | Rtl`.

- **any** means any active member of the active company, subject to the endpoint's stated company-type and tenant scope. It does not mean public access or platform-admin access.
- Admin permission labels map to platform roles as follows: **Super** = SUPER_ADMIN; **Read** = SUPER_ADMIN, PLATFORM_OPS, FRAUD_ANALYST, SUPPORT; **Ops** = SUPER_ADMIN, PLATFORM_OPS; **Fraud** = SUPER_ADMIN, FRAUD_ANALYST; **Audit** = SUPER_ADMIN, PLATFORM_OPS. These are subject to the capability matrix in PRD §2.3.

### 0.10 Shared response schemas
- `Page<T>` = `{ items: T[], next_cursor: string | null }`.
- `ProblemDetails` has required fields `{ type: string, title: string, status: integer, code: string, detail: string, instance: string }`. `errors?: { field: string, message: string }[]` is present only for `VALIDATION_FAILED`.
- `Category` = `{ id: UUID, name: string, slug: string, description: string | null, is_active: boolean, created_at: timestamp, updated_at: timestamp }`.
- `Product` = `{ id: UUID, category_id: UUID, category_name: string, sku: string, name: string, pack_size: string | null, mrp: decimal-string, description: string | null, consumer_helpline: string | null, created_at: timestamp, updated_at: timestamp }`. All fields are present; nullable fields may be null.
- `Batch` = `{ id: UUID, product_id: UUID, batch_number: string, mfg_date: date, exp_date: date, total_units: integer, generated_units: integer, revoked_at: timestamp | null, revoked_reason: string | null, created_at: timestamp }`. All fields are present; revocation fields may be null.
- `Unit` = `{ id: UUID, batch_id: UUID, product_id: UUID, status: unit_status, effective_status: unit_status, expired: boolean, current_holder_id: UUID, current_shipment_id: UUID | null, key_version: integer, created_at: timestamp }`. All fields are present; `current_shipment_id` may be null (and is always null/hidden for non-brand holders).
- `ShipmentParty` = `{ id: UUID, name: string, type: company_type }`.
- `Shipment` = `{ id: UUID, brand: ShipmentParty, sender: ShipmentParty, receiver: ShipmentParty, status: shipment_status, expected_qty: integer, accepted_qty: integer, missing_qty: integer, dispatched_at: timestamp, dispatched_by: UUID, accepted_at: timestamp | null, accepted_by: UUID | null, cancelled_at: timestamp | null, created_at: timestamp }`. All fields are present; acceptance and cancellation fields may be null.
- `PartnerLink` = `{ id: UUID, brand_company_id: UUID, partner: { id: UUID, name: string, type: company_type, city: string | null, state: string | null, status: company_status }, status: partner_link_status, invited_by_company_id: UUID | null, approved_at: timestamp | null, suspended_at: timestamp | null, created_at: timestamp }`.

---

## 1. Authentication (`api.productensure.com`)

### 1.1 `POST /api/v1/auth/login` — Public
**Request:** `{ email, password }`

**200:** `{ user: { id, email, phone, platform_role }, memberships: [ { company_id, company_name, company_type, role } ], session }`

`session` is one of:
- `{ type: "TOKENS", access_token, expires_in }` + `pe_refresh` cookie — when there's exactly one membership, or no memberships and `platform_role ≠ NONE` (token without `cid`).
- `{ type: "SELECT_COMPANY", login_ticket, ticket_expires_in: 300 }` — several memberships, or a platform role plus memberships.

**Errors:** 401 `INVALID_CREDENTIALS` (same for unknown email and wrong password) · 403 `USER_SUSPENDED` (only after a correct password; accepted trade-off) · 403 `NO_MEMBERSHIP` · 429 `LOGIN_THROTTLED`.

### 1.2 `POST /api/v1/auth/otp/request` — Public (Mobile OTP login)
**Request:** `{ phone }` (E.164). Rate-limited (5/phone/day, 20/IP prefix/hour, 60s cooldown).
**202:** `{ otp_request_id, expires_in: 300, resend_after: 60 }` — returned identically whether or not the phone is registered.
**Errors:** 422 `VALIDATION_FAILED` · 429 `OTP_COOLDOWN` (`Retry-After`) · 429 `OTP_RATE_LIMITED`.

### 1.3 `POST /api/v1/auth/otp/verify` — Public (Mobile OTP login)
**Request:** `{ phone, otp }`
**200:** Same `{ user, memberships, session }` + `pe_refresh` cookie behavior as §1.1. On first successful OTP verify for a user with `status = INVITED`, transitions `users.status` → `ACTIVE` and records `audit_logs` (`action = USER_ACTIVATED_VIA_OTP`).
**Errors:** 401 `OTP_INVALID` · 410 `OTP_EXPIRED` · 429 `OTP_ATTEMPTS_EXCEEDED` · 429 `LOGIN_THROTTLED` · 403 `USER_SUSPENDED` · 403 `NO_MEMBERSHIP`.

### 1.4 `POST /api/v1/auth/select-company` — Public with ticket, or authenticated
**Request:** `{ login_ticket?, company_id }`
- Without a ticket, uses the current access token (switching company).
- `company_id: null` = platform mode; only when `platform_role ≠ NONE`.

**200:** `{ access_token, expires_in }` + new `pe_refresh`. Switching revokes the old family.

**Errors:** 401 `LOGIN_TICKET_INVALID` · 403 `NOT_A_MEMBER` · 403 `USER_SUSPENDED`.

### 1.5 `POST /api/v1/auth/refresh` — cookie
No body; `Origin` must be `https://app.productensure.com`. **200:** `{ access_token, expires_in }`, cookie rotated. Reuse of an old token revokes the family → 401 `TOKEN_INVALID`.

### 1.6 `POST /api/v1/auth/logout` — cookie
Revokes the family and returns **204** with no body. Clears `pe_refresh` using an expired/empty cookie with the same `Path`, `HttpOnly`, `Secure`, and `SameSite` attributes as the issued cookie.

### 1.7 `POST /api/v1/auth/password/forgot` — Public
`{ email }` → **202** always. Rate-limited.

### 1.8 `POST /api/v1/auth/password/reset` — Public
`{ token, new_password }` → **204**. An `INVITE` token also activates the user.
**Errors:** 400 `RESET_TOKEN_INVALID` · 422 `PASSWORD_TOO_WEAK`.

### 1.9 `GET /api/v1/me` — Auth (with or without `cid`; allowed when suspended)
**200:** `{ user: { id, email, phone, platform_role }, active_company: { id, name, type, status, role } | null }`

### 1.10 `GET /api/v1/companies/current` — Auth
Requires a company-scoped token and is allowed when that company is suspended. A platform token without `cid` → 403 `NO_ACTIVE_COMPANY`.
**200:** `{ id, name, type, gstin, primary_category_id, city, state, status, my_role }`.

---

## 2. Members, categories, partners, and delegated onboarding

| # | Endpoint | Role | Notes |
|---|---|---|---|
| 2.1 | `GET /api/v1/company/members` | CA | Paginated `{ user_id, email, phone, role, status, created_at }` |
| 2.2 | `POST /api/v1/company/members` **[I]** | CA | `{ email, role }` → **202** `{ email, role }`, identical whether or not the email has an account. Existing user → membership added and notified; otherwise an `INVITED` user and an invite email. 409 `ALREADY_MEMBER` |
| 2.3 | `PATCH /api/v1/company/members/{user_id}` | CA | `{ role }` → 200. 409 `LAST_ADMIN` |
| 2.4 | `DELETE /api/v1/company/members/{user_id}` | CA | 204. 409 `LAST_ADMIN` (last CA, or yourself) |
| 2.5 | `GET /api/v1/categories?q` | any | Paginated active `Category` records |
| 2.6 | `GET /api/v1/partners?brand_id&type&status&q` | Upstream: any | Paginated `PartnerLink`. `Mfr`: all linked partners for own brand. `Dst \| Sup \| Dlr`: ACTIVE downstream partners (`tier_rank > active`) sharing an `ACTIVE` link for `brand_id`, plus own invited `PENDING_APPROVAL` links |
| 2.7 | `POST /api/v1/partners` **[I]** | Mfr, Dst, Sup: CA, MG | `Mfr` adds `DISTRIBUTOR` or direct `SUPPLIER` (`ACTIVE` immediately). `Dst` adds `SUPPLIER` / `DEALER`, and `Sup` adds `DEALER` for an `ACTIVE` `brand_company_id` (`PENDING_APPROVAL` until brand approval; requires `active.tier_rank < type.tier_rank`). Body: `{ brand_company_id?, type, name, gstin?, city?, state?, contact_email?, contact_phone? }` → **201** `PartnerLink`. Reuses existing company matched by `gstin` or phone/email. 409 `PARTNER_LINK_EXISTS` · 409 `PREVIOUSLY_REJECTED` · 422 `INVALID_TIER_DIRECTION` · 422 `GSTIN_CONFLICT` |
| 2.8 | `POST /api/v1/partners/{partner_company_id}/approve` **[I]** | Mfr: CA, MG | Approves `PENDING_APPROVAL` link → **200** `PartnerLink`. 404 · 409 `PARTNER_NOT_PENDING` |
| 2.9 | `POST /api/v1/partners/{partner_company_id}/reject` **[I]** | Mfr: CA, MG | `{ reason }` → **200** `PartnerLink` (`status = REJECTED`, terminal). Prevents future self-onboarding/adds (`409 PREVIOUSLY_REJECTED` unless Admin clears). Audited. 404 · 409 `PARTNER_NOT_PENDING` |
| 2.10 | `POST /api/v1/partners/{partner_company_id}/suspend` **[I]** | Mfr: CA, MG | `{ reason }` → **200** `PartnerLink`. Suspends **only this brand's link** (brand-level kill-switch; other brands unaffected). Audited |
| 2.11 | `POST /api/v1/partners/{partner_company_id}/reactivate` **[I]** | Mfr: CA, MG | `{ reason }` → **200** `PartnerLink` (`409 PREVIOUSLY_REJECTED` if link is `REJECTED`). Audited |
| 2.12 | `POST /api/v1/partner-invites` **[I]** | Mfr, Dst, Sup, Dlr: CA, MG | `{ brand_company_id?, target_type: "DEALER" \| "RETAILER", max_uses?, expires_in_hours? }` → **201** `{ id, invite_url, target_type, max_uses, expires_at }`. `Dlr` may only invite `RETAILER` |
| 2.13 | `POST /api/v1/onboarding/otp` | Public (invite token) | `{ invite_token, phone }` → **202** `{ otp_request_id, expires_in: 300, resend_after: 60 }`. Rate-limited per phone & IP prefix. Errors: 400 `INVITE_TOKEN_INVALID` · 410 `INVITE_EXPIRED` · 429 `OTP_COOLDOWN` / `OTP_RATE_LIMITED` |
| 2.14 | `POST /api/v1/onboarding/retailer` | Public (invite token) | `{ invite_token, otp_request_id, otp, shop_name, gstin?, city, state }` → **201** `{ company_id, brand_company_id, link_status: "ACTIVE", session }` + `pe_refresh` cookie. Deduplicates by `gstin` or verified `phone` so multi-brand shops keep one account. Errors: 400 `INVITE_TOKEN_INVALID` · 410 `INVITE_EXPIRED` · 401 `OTP_INVALID` · 410 `OTP_EXPIRED` · 409 `OTP_ALREADY_USED` · 429 `OTP_ATTEMPTS_EXCEEDED` · 409 `PARTNER_LINK_EXISTS` · 409 `PREVIOUSLY_REJECTED` · 422 `GSTIN_CONFLICT` |

---

## 3. Products, batches, and Stock 360° (Mfr)

Responses use the `Product` and `Batch` schemas in §0.10.

| # | Endpoint | Role | Success | Errors |
|---|---|---|---|---|
| 3.1 | `GET /api/v1/products?q&sku&category_id` | Mfr: any | Paginated | — |
| 3.2 | `POST /api/v1/products` **[I]** | CA, MG | `{ category_id, sku, name, pack_size?, mrp, description?, consumer_helpline? }` → 201 `Product` | 409 `SKU_EXISTS`, 422 |
| 3.3 | `GET /api/v1/products/{id}` | Mfr: any | 200 | 404 |
| 3.4 | `PATCH /api/v1/products/{id}` | CA, MG | 200 | 404, 409 `SKU_EXISTS`, 422 |
| 3.5 | `DELETE /api/v1/products/{id}` | CA | 204 | 409 `HAS_BATCHES` |
| 3.6 | `GET /api/v1/batches?product_id` | Mfr: any | Paginated | — |
| 3.7 | `POST /api/v1/batches` **[I]** | CA, MG | 201 `Batch` | 409 `BATCH_EXISTS`, 422 |
| 3.8 | `GET /api/v1/batches/{id}` | Mfr: any | 200 | 404 |
| 3.9 | `POST /api/v1/batches/{id}/revoke` **[I]** | CA | 200 `Batch` | 409 `ALREADY_REVOKED`. Body `{ reason }` |
| 3.10 | `GET /api/v1/stock-360?product_id&batch_id` | Mfr: any | 200 `{ brand_company_id, total_units, manufactured, in_transit, at_distributor, at_supplier, at_dealer, at_retailer, sold, missing, revoked }` | 404 (filtered resource not owned) |

---

## 4. Units

Responses use the `Unit` schema in §0.10.
- `effective_status` is `REVOKED` if the batch is revoked; otherwise `status`.
- Downstream holders (`Dst`, `Sup`, `Dlr`, `Rtl`) see only units they currently hold (`current_holder_id = active_company`), with `current_shipment_id` hidden (`null`).

| # | Endpoint | Role | Notes |
|---|---|---|---|
| 4.1 | `GET /api/v1/units?batch_id&status` | Mfr: own; Holder: held | Paginated |
| 4.2 | `GET /api/v1/units/{id}` | same | `Unit` + `history[]` (visible status events, chronological by `created_at ASC, id ASC`) |
| 4.3 | `POST /api/v1/units/lookup` | any | `{ qr_code }` → 200 `Unit` if visible, else 404. Invalid code → 422 `INVALID_CODE`. Not an [I] endpoint (read-only) |
| 4.4 | `POST /api/v1/units/{id}/revoke` **[I]** | Mfr: CA, MG | `{ reason }` → 200 `Unit`. 409 `ALREADY_REVOKED` |

---

## 5. QR generation (Mfr)

### 5.1 `POST /api/v1/batches/{batch_id}/qr-jobs` **[I]** — CA, MG
`{ requested_units, label_format?, label_config?, show_product_name? }` → **202** `{ job_id, status: "PENDING", requested_units, label_format }`.
- `label_format`: `"A4_4x10"` (default) | `"THERMAL_50x25"` | `"THERMAL_38x25"` | `"CUSTOM"`.
- `label_config` (required iff `label_format = "CUSTOM"`): `{ page_width_mm, page_height_mm, label_width_mm, label_height_mm, columns, rows, margin_mm }`.
- `show_product_name`: boolean (default `false`); `SKU` + `batch_number` always print below each QR.
- Units are reserved immediately. `Location` points to `GET /api/v1/qr-jobs/{job_id}`.
**Errors:** 422 `UNITS_EXCEED_BATCH` (with `available`) · 422 `VALIDATION_FAILED` · 409 `ALREADY_REVOKED` · 403 `COMPANY_SUSPENDED`.

### 5.2 `GET /api/v1/qr-jobs/{job_id}` — Mfr: any
**200:** `{ job_id, batch_id, status, label_format, progress, requested_units, failure_reason, created_at, completed_at, pdf_available, pdf_expires_at }`

### 5.3 `GET /api/v1/qr-jobs/{job_id}/pdf` — CA, MG
**302** to a signed object-storage URL valid ≤ 5 minutes. Audited (`QR_PDF_DOWNLOAD`).
**Errors:** 409 `JOB_NOT_COMPLETED` · 410 `PDF_EXPIRED`.
The dashboard warns before download that labels can't be reprinted.

### 5.4 `POST /api/v1/qr-jobs/{job_id}/confirm-printed` **[I]** — CA, MG
Deletes the PDF now. **200:** `{ pdf_available: false }`.

---

## 6. Shipments

Responses use the `Shipment` schema in §0.10.

### 6.1 `GET /api/v1/shipments?status&direction&brand_id` — Any B2B tier
- `Mfr`: sees shipments for its brand (`brand_company_id = active_company`).
- `Dst | Sup | Dlr`: sees shipments where it is `sender` or `receiver` (filterable by `direction=incoming|outgoing`).
- `Rtl`: sees incoming shipments (`receiver_company_id = active_company`).
Paginated.

### 6.2 `POST /api/v1/shipments` **[I]** — Upstream (`Mfr | Dst | Sup | Dlr`): CA, MG, ST
**Request**, exactly one form:
- `{ receiver_company_id, qr_codes: [ ... ] }` (≤ 5,000)
- `{ receiver_company_id, batch_id, count }` (≤ 5,000; server atomically locks and picks the oldest available held units in `created_at ASC, id ASC` order)

**201:** `Shipment` + `items: [ { qr_unit_id, status: "PENDING" } ]`

**Errors:**
- 422 `VALIDATION_FAILED` — empty, duplicates, > 5,000, both forms or neither
- 422 `RECEIVER_NOT_ACTIVE` — receiver not found or globally suspended
- 422 `INVALID_TIER_DIRECTION` — `sender.tier_rank >= receiver.tier_rank` (includes `Rtl` attempting dispatch)
- 422 `MIXED_BRAND_SHIPMENT` — `qr_codes` span multiple brand manufacturers
- 403 `BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED` / `BRAND_LINK_PENDING` / `BRAND_LINK_NOT_FOUND` — sender (if intermediary) or receiver lacks an `ACTIVE` `partner_brand_links` row for `brand_company_id`
- 409 `UNITS_NOT_AVAILABLE` with `unavailable: [request indexes]` — invalid codes, wrong status, not held by sender, revoked batch; positions only
- 409 `INSUFFICIENT_UNITS` with `available` (batch form)
- 403 `COMPANY_SUSPENDED`

### 6.3 `GET /api/v1/shipments/{id}` — Any party (`brand_company_id`, `sender_company_id`, or `receiver_company_id`)
`Shipment` + `items[]`, ordered by `qr_unit_id`.

### 6.4 `POST /api/v1/shipments/{id}/cancel` **[I]** — Sender (`Mfr | Dst | Sup | Dlr`): CA, MG
**200** `Shipment` · 409 `SHIPMENT_NOT_DISPATCHED`.

### 6.5 `POST /api/v1/shipments/{id}/accept` **[I]** — Receiver (`Holder`: CA, MG, ST)
**Request:** `{ qr_codes: [ ... ] (≤ 5,000), confirm_missing: bool }`
- `qr_codes` may be empty only when `confirm_missing` is `true`. If any shipment item is unscanned and `confirm_missing` is not `true`, the request fails atomically with `MISSING_NOT_CONFIRMED`.
- Repeated normalized codes are evaluated once, at their first input index; later duplicate occurrences are ignored, including duplicate invalid codes.
- Invalid or non-matching unique codes produce one `rejected[]` entry; `index` is zero-based and refers to that code's first position in the original request array.

**200:**
```
{
  shipment: Shipment,
  summary:  { accepted, missing, rejected },
  items:    [ { qr_unit_id, status: "ACCEPTED" | "MISSING" } ],
  rejected: [ { index, reason } ]
}
```
`reason` ∈ `INVALID_CODE`, `ALREADY_IN_SHIPMENT`, `WRONG_STATUS`, `FOREIGN_UNIT`, `ALREADY_HELD`. No unit IDs for rejected codes.
`items[]` contains every item in the shipment, ordered by `qr_unit_id`; `rejected[]` is ordered by input index. `summary.rejected` is the number of entries in `rejected[]`.

**Errors (top level only; per-code problems go in `rejected[]`):**
- 404 — not your shipment
- 409 `SHIPMENT_NOT_DISPATCHED`
- 422 `MISSING_NOT_CONFIRMED` with `missing_count` — nothing written
- 403 `COMPANY_SUSPENDED`
- 403 `BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED` / `BRAND_LINK_PENDING` — receiver's brand link for `shipments.brand_company_id` is not `ACTIVE`

One transaction. Raises the PRD §4.2 alerts. The client keeps scans on the device until a submission succeeds.

### 6.6 `POST /api/v1/shipments/{id}/items/{qr_unit_id}/resolve-lost` **[I]** — Owning Brand (`Mfr`): CA, MG
`{ reason }` → **200** `{ qr_unit_id, resolution: "LOST", unit_status: "REVOKED" }` · 409 `ITEM_NOT_MISSING`.

### 6.7 `GET /api/v1/shipments/{id}/rejections` — Any party
Paginated `{ id, reason, scanned_by, created_at }`; `qr_unit_id` included for the owning brand (`brand_company_id`) only.

---

## 7. Inventory and sales (Holders & Rtl)

| # | Endpoint | Role | Notes |
|---|---|---|---|
| 7.1 | `GET /api/v1/inventory?status&brand_id&batch_id` | Holder (`Dst \| Sup \| Dlr \| Rtl`): any | Paginated `{ id, qr_unit_id, brand: { id, name }, batch: { id, batch_number, exp_date }, product: { id, name, sku, pack_size }, status, created_at }` |
| 7.2 | `GET /api/v1/inventory/summary?brand_id` | Holder (`Dst \| Sup \| Dlr \| Rtl`): any | Paginated grouped by `(brand_id, batch_id)` ordered by `exp_date ASC, batch_id ASC`: `{ brand_id, brand_name, batch_id, batch_number, product_id, product_sku, product_name, pack_size, exp_date, available_qty, reserved_qty, total_qty }` (`reserved_qty` = units held by active company currently `IN_TRANSIT` in an outbound shipment) |
| 7.3 | `POST /api/v1/sales` **[I]** | Rtl: CA, MG, ST | `{ qr_code }` → **201** `{ id, qr_unit_id, sold_by, sold_at }` |
| 7.4 | `GET /api/v1/sales?from&to` | Rtl: any | Paginated |

**7.3 errors:** 422 `INVALID_CODE` · 403 `COMPANY_TYPE_FORBIDDEN` (non-retailer) · 403 `BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED` · 409 `UNIT_NOT_IN_INVENTORY` (not `AT_RETAILER` or held elsewhere) · 409 `ALREADY_SOLD` (also the unique-violation mapping) · 409 `UNIT_REVOKED` (unit or batch) · 403 `COMPANY_SUSPENDED`.

---

## 8. Manufacturer fraud views (Mfr, read only)

| # | Endpoint | Notes |
|---|---|---|
| 8.1 | `GET /api/v1/alerts?status&alert_type` | Paginated `{ id, alert_type, severity, confidence, status, qr_unit_id, shipment_id, detected_at, resolved_at }`. No internal `reason`, no disposition |
| 8.2 | `GET /api/v1/alerts/{id}` | Same fields |
| 8.3 | `GET /api/v1/scan-events?qr_unit_id&from&to` | Paginated `{ created_at, scan_result, counted, region_code }`. **Never** `device_id_hash`, `ip_prefix_hash` or `exclusion_reason` |

---

## 9. Admin router (`/api/v1/admin/*`, platform tokens only)

- A token with `cid` → 403 `ADMIN_ONLY`. Missing platform permission (PRD §2.3) → 403 `PLATFORM_ROLE_FORBIDDEN`.
- Writes require `reason`. Reads are audited automatically.
- Permission labels are defined in §0.9. The operation must also satisfy the specific capability in PRD §2.3; a broad `Read` label does not grant capabilities excluded by that matrix.

| # | Endpoint | Permission | Notes |
|---|---|---|---|
| 9.1 | `GET /admin/companies?type&status&q` | Read | Paginated |
| 9.2 | `POST /admin/companies` **[I]** | Ops | `{ name, type, gstin?, primary_category_id?, city?, state?, admin_email?, admin_phone?, reason }` → 201 (at least one of `admin_email`/`admin_phone`). Creates the company (`ACTIVE`) and invites its first CA |
| 9.3 | `GET /admin/companies/{company_id}` | Read | Company + member count + brand link summary |
| 9.4 | `POST /admin/companies/{company_id}/suspend` **[I]** | Ops | `{ reason }` → 200. **Global platform kill-switch** (`companies.status = SUSPENDED`) |
| 9.5 | `POST /admin/companies/{company_id}/reactivate` **[I]** | Ops | `{ reason }` → 200 |
| 9.6 | `POST /admin/companies/{company_id}/members` **[I]** | Ops | `{ email, role, reason }` → 202 (as 2.2) |
| 9.7 | `GET /admin/companies/{company_id}/units/{qr_unit_id}` | Read | `Unit` + full history |
| 9.8 | `POST /admin/companies/{company_id}/units/{qr_unit_id}/revoke` **[I]** | Ops | `{ reason }` → 200 |
| 9.9 | `POST /admin/companies/{company_id}/shipments/{id}/items/{qr_unit_id}/resolve-found` **[I]** | Ops | `{ reason }` → 200 `{ resolution: "FOUND", unit_status: "IN_CUSTODY" \| "AT_RETAILER" }`. 409 `ITEM_NOT_MISSING` |
| 9.10 | `GET /admin/alerts?company_id&status&alert_type&severity` | Read | Paginated, all fields |
| 9.11 | `GET /admin/alerts/{id}` | Read | Full alert |
| 9.12 | `GET /admin/alerts/{id}/scans` | Fraud | Scans in the alert window: `device_id_hash`, `ip_prefix_hash`, `region_code`, `location_source`, `counted`, `exclusion_reason`, `created_at` |
| 9.13 | `PATCH /admin/alerts/{id}` | Fraud | See below |
| 9.14 | `GET /admin/device-blocklist` | Fraud | Paginated |
| 9.15 | `POST /admin/device-blocklist/{device_id_hash}/unblock` **[I]** | Fraud | `{ reason }` → 204 |
| 9.16 | `GET /admin/fraud-reports?status` | Read | Paginated `{ id, qr_unit_id, reported_code_present, description, status, created_at }`. `reported_code_present` is true iff a keyed hash of an unresolved submitted code exists. Never returns the submitted code or phone hash |
| 9.17 | `PATCH /admin/fraud-reports/{id}` | Fraud | `{ status: "RESOLVED", reason }` |
| 9.18 | `GET /admin/audit-logs?company_id&actor_user_id&entity_type&from&to` | Audit | Paginated |
| 9.19 | `GET /admin/categories?is_active&q` | Read | Paginated `Category` |
| 9.20 | `POST /admin/categories` **[I]** | Ops | `{ name, slug, description?, reason }` → 201 `Category` |
| 9.21 | `PATCH /admin/categories/{id}` | Ops | `{ name?, description?, is_active?, reason }` → 200 `Category` |
| 9.22 | `GET /admin/staff` | Super | Paginated internal platform users (`platform_role <> 'NONE'`) |
| 9.23 | `POST /admin/staff` **[I]** | Super | `{ email, phone?, platform_role, reason }` → 202 (creates/invites or promotes internal staff) |
| 9.24 | `PATCH /admin/staff/{user_id}` | Super | `{ platform_role?, status?, reason }` → 200 |
| 9.25 | `POST /admin/companies/{company_id}/partners/{partner_company_id}/clear-rejected` **[I]** | Ops | `{ reason }` → 200. Admin override that removes/resets a terminal `REJECTED` brand link so the partner can be re-invited (`company_id` is `brand_company_id`). Audited |

**9.13 Update an alert**
- Investigate: `{ status: "INVESTIGATING", assigned_to, reason }`
- Resolve: `{ status: "RESOLVED", disposition, resolution_reason, block_device_hashes?: [ ... ] }`
- `block_device_hashes` is required (≥ 1) when `disposition = ATTACK_MANUFACTURED`; each must appear in 9.12.
- **Errors:** 422 `VALIDATION_FAILED` · 422 `DEVICE_NOT_IN_ALERT` · 409 `ALERT_TRANSITION_INVALID` (e.g. from `RESOLVED`).

---

## 10. Public verify origin (`verify.productensure.com`)

**Origin check** on 10.3–10.6: `Origin`, if present, must be exactly `https://verify.productensure.com`; `Sec-Fetch-Site`, if present, must be `same-origin`; both absent → reject. Rejected → **403** `ORIGIN_REJECTED`, nothing stored.

The public API accepts no client-provided coordinates or location fields in v1.1.2. For `IMPOSSIBLE_TRAVEL`, the server may associate a scan with a coarse region derived from the request IP (offline `GeoLite2-City.mmdb`); this is approximate and always LOW confidence. User-shared/permission-based location is deferred. Raw IP addresses are not persisted.

### 10.1 `GET /v/{path}` — Public, HTML
- **Always 200** for any path under `/v/`, including malformed or > 128 characters (INVALID page).
- Works out the result (PRD §5.1) and renders PRD §5.2 wording plus safe public product/batch metadata server-side.
- **No database writes.**
- Headers: `Cache-Control: no-store, private`; `X-Robots-Tag: noindex, nofollow`; CSP `default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'`.
- Generic preview metadata.
- **Under** the rate limits: embeds a scan nonce; sets `pe_device` (`HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=31536000`) if no valid one.
- **Over** a limit: same page, no nonce, no new cookie. **Never 429.**

### 10.2 `HEAD /v/{path}` — Public
Same headers; no body, cookie, nonce or record.

### 10.3 `POST /api/v1/scan-events` — Public (beacon)
`{ nonce }` → **204** for every well-formed request (counted, replay or bot alike; nothing reveals classification).
**Errors:** 400 `INVALID_NONCE` (bad signature, unknown `nkv`, older than 10 minutes) · 403 `ORIGIN_REJECTED`.

### 10.4 `POST /api/v1/verify` — Public (in-app scanner)
**Request:** `{ qr_code }`, required and 1–200 characters.

**200:** `{ scan_result, message, label, expired, expires_on, product, batch }`
- `label`: `"SOLD"` when the underlying unit is `SOLD`, or `"IN_STOCK"` when it is `AT_RETAILER`, only when `scan_result` is `VERIFIED` or `EXPIRED`; otherwise `null`. This is the customer-facing lifecycle label, not a general unit-status field.
- `message`: exact PRD §5.2 wording, including the expiry line when it applies.
- `product`: `{ brand_name, name, category, pack_size, mrp, consumer_helpline }` when resolved (`VERIFIED`, `VERIFIED_WARNING`, `EXPIRED`, `REVOKED`), else `null` (`INVALID`).
- `batch`: `{ batch_number, mfg_date, exp_date }` when resolved, else `null` (`INVALID`).
- Never contains unit status, unit ID, `counted`, the reason a scan wasn't counted, or any supply-chain party identity/city/sale date.
- Over a rate limit → still 200; stored with `OVER_RATE_LIMIT`. **Never 429.**
- Malformed code → 200 with `INVALID`.

**Errors:** 403 `ORIGIN_REJECTED` · 422 `VALIDATION_FAILED` (`qr_code` missing).

### 10.5 `POST /api/v1/fraud-reports/otp` — Public
`{ phone }` (E.164) → **202** `{ otp_request_id, expires_in: 300, resend_after: 60 }`.
The phone number is never echoed. Limits: at most 5 OTPs per phone per day and 20 per IP prefix per hour; resend cooldown is 60 seconds.
**Errors:** 422 `VALIDATION_FAILED` · 429 `OTP_COOLDOWN` (`Retry-After`) · 429 `OTP_RATE_LIMITED` · 403 `ORIGIN_REJECTED`.

### 10.6 `POST /api/v1/fraud-reports` — Public
**Request:** `{ otp_request_id, otp, qr_code?, description }` (`qr_code`, if present, is 1–200 characters; `description` ≤ 2,000 characters).
**201:** `{ id, status: "OPEN" }`
- If the code resolves → `qr_unit_id` is set. Otherwise only a keyed HMAC of the normalized submitted code is stored as `reported_code_hash`; the raw code is never persisted or returned. **No 404.**
- Resubmitting a used challenge with the same payload → the same 201.
- The same-payload retry check uses a keyed HMAC fingerprint of the canonical request (including the OTP), stored on the OTP challenge; it does not retain the raw QR code or OTP request body.
- At most 5 reports per phone per day. A wrong OTP increments the challenge attempt count; after 3 failed attempts the challenge is unusable.

**Errors:** 401 `OTP_INVALID` · 410 `OTP_EXPIRED` · 429 `OTP_ATTEMPTS_EXCEEDED` · 429 `REPORT_LIMIT_REACHED` · 409 `OTP_ALREADY_USED` (different payload) · 403 `ORIGIN_REJECTED`.

---

## 11. Health and operations (internal network only)

| Endpoint | Response |
|---|---|
| `GET /healthz` | 200 `{ status: "ok" }`, no dependency checks |
| `GET /readyz` | 200 `{ db, redis }` or 503 |
| `GET /metrics` | Prometheus |

Never exposed on a public host; access by network policy.

---

## 12. Error code catalogue

| Status | Codes |
|---|---|
| 400 | `IDEMPOTENCY_KEY_MISSING`, `RESET_TOKEN_INVALID`, `INVITE_TOKEN_INVALID`, `INVALID_NONCE` |
| 401 | `INVALID_CREDENTIALS`, `TOKEN_INVALID`, `LOGIN_TICKET_INVALID`, `OTP_INVALID` |
| 403 | `USER_SUSPENDED`, `NO_MEMBERSHIP`, `NOT_A_MEMBER`, `NO_ACTIVE_COMPANY`, `COMPANY_SUSPENDED`, `COMPANY_TYPE_FORBIDDEN`, `BRAND_LINK_SUSPENDED`, `BRAND_LINK_REJECTED`, `BRAND_LINK_PENDING`, `BRAND_LINK_NOT_FOUND`, `ROLE_FORBIDDEN`, `ADMIN_ONLY`, `PLATFORM_ROLE_FORBIDDEN`, `ORIGIN_REJECTED` |
| 404 | `NOT_FOUND` |
| 409 | `REQUEST_IN_PROGRESS`, `SKU_EXISTS`, `BATCH_EXISTS`, `HAS_BATCHES`, `ALREADY_MEMBER`, `LAST_ADMIN`, `PARTNER_LINK_EXISTS`, `PARTNER_NOT_PENDING`, `PREVIOUSLY_REJECTED`, `ALREADY_REVOKED`, `JOB_NOT_COMPLETED`, `UNITS_NOT_AVAILABLE`, `INSUFFICIENT_UNITS`, `SHIPMENT_NOT_DISPATCHED`, `ITEM_NOT_MISSING`, `UNIT_NOT_IN_INVENTORY`, `ALREADY_SOLD`, `UNIT_REVOKED`, `ALERT_TRANSITION_INVALID`, `OTP_ALREADY_USED` |
| 410 | `PDF_EXPIRED`, `OTP_EXPIRED`, `INVITE_EXPIRED` |
| 422 | `VALIDATION_FAILED`, `IDEMPOTENCY_KEY_REUSED`, `PASSWORD_TOO_WEAK`, `UNITS_EXCEED_BATCH`, `RECEIVER_NOT_ACTIVE`, `INVALID_TIER_DIRECTION`, `MIXED_BRAND_SHIPMENT`, `GSTIN_CONFLICT`, `MISSING_NOT_CONFIRMED`, `INVALID_CODE`, `DEVICE_NOT_IN_ALERT` |
| 429 | `RATE_LIMITED`, `LOGIN_THROTTLED`, `OTP_COOLDOWN`, `OTP_RATE_LIMITED`, `OTP_ATTEMPTS_EXCEEDED`, `REPORT_LIMIT_REACHED` — B2B, auth/onboarding OTP, and report endpoints |
| 500 | `INTERNAL` |

---

## 13. Traceability to the PRD

| PRD | Endpoints |
|---|---|
| §2.1 QR verification | 10.1, 10.4, and every endpoint taking `qr_code` |
| §2.2 Tenant isolation, partner visibility | All tenant endpoints; 2.5, 2.6 |
| §2.3 Platform permissions | §9 |
| §2.4 Auth, delegated onboarding, kill-switches | §1, 2.2, 2.7–2.14, 9.2, 9.4–9.6, 9.22–9.25 |
| §3.1 Lifecycle | 4.4, 3.9, §6, 7.3, 9.8, 9.9 |
| §4.1–4.5 Supply chain | §6, 7.1–7.3, 9.9 |
| §4.6 QR generation | §5 |
| §5 Customer verification | §10 |
| §6 Fraud & Stock 360° | 3.10, §8, 9.10–9.15 |
| §7 Reports, OTP | 10.5, 10.6, 9.16, 9.17 |
| §8 Idempotency | Every **[I]** endpoint |

---

## 14. Out of scope for v1.1.2
Shop KYC photo upload (`shop_photo_key`) · WhatsApp Business OTP · parent–child carton/case QR aggregation · SAP/ERP integration settings & webhooks · bulk CSV import · damaged returns & resales · supplier shortage request tickets · contacting fraud reporters · SSO · deep BI analytics charts & static CMS pages.

---

## 15. Rejected decisions (API; adds to PRD §12)

| Rejected | Why |
|---|---|
| 429 on `/v/*` or `/api/v1/verify` | CGNAT would deny verification to real customers |
| Internal unit IDs as input for staff scans | Scanners read QR codes; receivers can't see in-transit unit IDs |
| `unit_status` or `counted` in public responses | Exposes "missing" publicly and lets attackers test evasion |
| 404 for unknown units in public reports, or for foreign units in acceptance | Reveals whether a unit exists |
| Refresh token in a response body | XSS could steal it |
| Adding a member only if the user exists (404 otherwise) | Reveals registered emails; leaves no onboarding path |
| `DELETE` with a request body | Some proxies drop it; use `POST …/unblock` |
| Streaming QR PDFs through the API, or keeping them forever | Short-lived signed URLs; delete after printing or 30 days |
| One QR job per batch at a time | Replaced by reservation at job creation |
| Public `/readyz` | Reveals infrastructure health |
| Manual `stock-update` inventory override endpoint | Breaks chain-of-custody auditability |
| Letting a Manufacturer globally suspend a multi-brand Retailer | Brand suspension scopes to `partner_brand_links` only (`2.9`); global suspension is Admin-only (`9.4`) |
