# ProductEnsure Security Policy & Controls

## Architecture & Trust Boundaries
- **Two-Origin Isolation:**
  - `app.` / `api.` (B2B SPA & REST API): JWT access tokens are held **strictly in memory** (never `localStorage`/`sessionStorage`). Refresh tokens rotate inside `pe_refresh` (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`) with reuse-triggered family revocation.
  - `verify.` (Public Customer Origin): No-JS server-rendered HTML (`GET /v/{path}`) and `/app/` PWA enforce `Content-Security-Policy: default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'`, `X-Robots-Tag: noindex, nofollow`, and `Cache-Control: no-store, private`.
- **Least-Privilege PostgreSQL Roles:**
  - `pe_migrator` owns DDL/migrations and `region_centroids` seeding.
  - `pe_app` (runtime API & Celery workers) has `SELECT, INSERT` only on append-only ledgers (`audit_logs`, `unit_status_events`, `inventory_events`, `scan_events`, `otp_challenges`, `shipment_scan_rejections`), `SELECT` only on `region_centroids`, and never holds DDL privileges.
- **Cryptographic QR & Nonce Design:**
  - QR payloads use versioned HMAC-SHA256 keys (`QR_KEYS_JSON`: `ACTIVE`, `RETIRED`, `COMPROMISED`). Raw tokens are hashed (`SHA-256`) at rest and never logged or stored.
  - Visibility-gated scan beacons require signed short-lived nonces (`NONCE_KEYS_JSON`), exact `VERIFY_ORIGIN` + `Sec-Fetch-Site: same-origin` headers, and server-issued HMAC-signed `pe_device` cookies (`HttpOnly; SameSite=Lax; Secure`).
- **Privacy & Redaction:**
  - Public responses never reveal `"fake"`/`"counterfeit"`, seller/city/sale-date, or internal fraud signals.
  - Brand fraud/scan views strip `reason`, `disposition`, `device_id_hash`, `ip_prefix_hash`, and `exclusion_reason`.

## Operational Controls
- **Reverse-Proxy IP Trust:** Uvicorn runs with `--proxy-headers` and `FORWARDED_ALLOW_IPS` scoped strictly to trusted Docker/Nginx subnets.
- **Internal Ops Isolation:** `/readyz` and `/metrics` are blocked externally by Nginx and reachable only on the internal network.
- **Credential Rotation:** Rotate `JWT_SECRET`, `QR_KEYS_JSON`, `NONCE_KEYS_JSON`, `HMAC_PEPPERS_JSON`, database passwords, Redis credentials, S3/B2 application keys, and SMTP passwords before production cutover.

## Verification
Automated security & pen-test drills live in `backend/tests/eval/test_phase9_security_eval.py`.
