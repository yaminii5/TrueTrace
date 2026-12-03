# ProductEnsure — Frontend Specification v1.0.2

| | |
|---|---|
| **Status** | Final. Single source of truth for UI architecture, design tokens, and frontend behaviour. |
| **Date** | 2026-12-03 |
| **Written against** | [PRD.md](PRD.md) v2.1.3, [api-spec.md](api-spec.md) v1.1.2, [STATUS.md](STATUS.md) |
| **Reference Visuals** | Prototype portal styles (`portal.css`, `portal.js`, `index.html`, `login.html`), brought into compliance with `PRD v2.1.3` |
| **Stack** | SSR HTML + PWA (`verify.productensure.com`) · React 18 + TypeScript (`strict: true`) + Vite + **pure CSS** (`app.productensure.com`, no Tailwind) |

---

## B.1 UI Decision: Mobile vs. Website (Two Origins, No Native Apps)

ProductEnsure serves both mobile consumers and web/mobile B2B operators using **two separate web applications on two distinct origins**. There is **no native iOS/Android app** in the MVP.

| Audience | Experience | Origin | Architecture |
|---|---|---|---|
| **Customers** (end consumers scanning QR codes) | **Mobile-first web page + installable PWA** | `https://verify.productensure.com` | Server-rendered HTML at `GET /v/{kv}.{token}.{sig}` (works with **JavaScript off**) + installable PWA scanner at `/app/` + public verify/report APIs |
| **B2B Users** (Admin, Manufacturer, Distributor, Supplier, Dealer, Retailer) | **Desktop-first responsive web SPA** | `https://app.productensure.com` | React 18 + TypeScript + Vite SPA talking to `https://api.productensure.com`, styled with mobile breakpoints so Retailers & field staff can scan on mobile browsers |

### Why Two Origins
1. **Cookie & CSP isolation:** `verify.productensure.com` serves `/v/...`, `/app/`, and `/api/v1/scan-events` + `/api/v1/verify` on one origin so `pe_device` (`HttpOnly; Secure; SameSite=Lax; Path=/`) stays first-party across camera redirects and beacons under `CSP: default-src 'self'`.
2. **No-JS reliability:** Most consumers open QR URLs via iOS Camera, Google Lens, or WhatsApp in-app browsers—server-rendered HTML guarantees `< 1.5s` verification even with JS disabled or restricted.
3. **B2B security boundary:** `app.productensure.com` holds short-lived access tokens **in memory only** and rotates `pe_refresh` (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`) against `api.productensure.com`.

### Explicitly Rejected UI Decisions
| Rejected | Why |
|---|---|
| Native mobile apps (iOS/Android) | PWA + bare-browser verify cover mobile scanning without app-store overhead |
| Single SPA serving both customer and B2B | Breaks no-JS verify requirement and mixes public device cookies with authenticated B2B CSP/auth |
| PWA hosted on `app.productensure.com` | `pe_device` cookie would become cross-site and get dropped |
| Client-side/SPA-rendered `/v/...` page | Breaks instant no-JS rendering and introduces JS bundle latency on 4G |
| External Google Fonts CDN links | Violates strict `default-src 'self'` CSP on verify pages |

---

## B.2 Design System & Reference Styles (From `portal.css`)

All UI surfaces—both the B2B React SPA and the Customer Verify/PWA pages—share the **ProductEnsure editorial deep-green and gold design system** from the reference `portal.css` / `portal.js` / `index.html` / `login.html`, implemented with **pure CSS (`globals.css` + CSS Modules)** and **no Tailwind CSS** (`frontend/tailwind.config.ts` removed).

### B.2.1 Design Tokens (`src/styles/globals.css` & Verify SSR CSS)
```css
:root {
  --ink: #0a1628; --sl: #4b5768; --ht: #7b8798; --ln: rgba(10, 46, 90, .12);
  --bg: #f6f8fb; --sur: #ffffff; --panel: #ffffff; --panel-2: #f1f5fb;

  --pri-1: #0d4f44; --pri-2: #17846f; --pri-3: #bfe3da;
  --gold: #b8872f; --gold-2: #d7a94f;

  --ok: #15803d; --ok-bg: #eafaf0; --ok-ln: #bbead0;
  --warn: #c2410c; --warn-bg: #fff4ea; --warn-ln: #fdd9bd;
  --bad: #b91c1c; --bad-bg: #fef2f2; --bad-ln: #fecaca;
  --info: #1d4ed8; --info-bg: #eff6ff; --info-ln: #bfdbfe;
  --neutral-bg: #f1f5f9; --neutral-ln: #e2e8f0;

  --ff-d: 'DM Sans', sans-serif;
  --ff-b: 'DM Sans', sans-serif;
  --ff-m: 'DM Mono', monospace;

  --sidebar-w: 252px;
  --topbar-h: 64px;
  --radius: 10px;
  --shadow: 0 1px 2px rgba(10, 22, 46, .04), 0 8px 24px -12px rgba(10, 22, 46, .12);
}
```
- **Font self-hosting (mandatory):** Bundle `DM Sans` (`400, 500, 600, 700, 800`) and `DM Mono` (`400, 500`) WOFF2 assets locally (`public/fonts/` and SSR `/static/fonts/`) with `@font-face`. Remove all `https://fonts.googleapis.com` links from the prototype.

### B.2.2 Layout Shells & Responsive Breakpoints
- **B2B Authenticated Shell (`.app-shell`):**
  - Sticky left `.sidebar` (`252px`, gradient `180deg, var(--pri-1) → #0a3a32`) with `.sb-brand` (`PE` gold mark), `.sb-role` (company name + tier badge + user role), grouped `.sb-nav` (`.sb-link.active` with `3px` `--gold-2` left border and pill `.sb-badge` / `.sb-badge.amber`), and `.sb-foot` (company switcher for multi-company users + logout).
  - Sticky `.topbar` (`64px`, white `#fff`) with page title, `.tb-crumb` monospace breadcrumb, global search trigger, notification bell dropdown (`[data-bell]`), and user avatar pill.
  - Main `.content` (`padding: 26px 28px 60px`) + `.footer-note`.
  - **Responsive rules:**
    - `<= 1200px`: `.g-4` collapses to `2` columns; `.g-5`/`.g-6` collapse to `3` columns.
    - `<= 760px`: `.sidebar` switches to a slide-over mobile drawer toggled from the topbar hamburger button (replacing the prototype's `display:none` so Retailer POS & Distributor/Dealer receipt remain fully navigable on phones); `.g-*` collapses to `1–2` columns; `.form-grid` collapses to `1` column; `.content` padding reduces to `18px`.
- **Public Auth & Onboarding Shell (`.pub-shell`):**
  - Left `.pub-aside` (`linear-gradient(135deg, var(--pri-1), #0a3a32)`) hidden below `900px`; right `480px` `.pub-form-side` (`width: 100%` below `900px`).
  - **Deviation from prototype `login.html`:** Remove hardcoded role-bypass demo pills (`Super Admin`, `Manufacturer`, etc.). Replace with unified credentials (`Email + Password` tab and `Mobile + OTP` tab) that automatically route based on backend `login` response (`TOKENS` vs `SELECT_COMPANY`).
- **Customer Verify Shell (`.mobile-frame`):**
  - Centered `max-width: 420px` full-height white mobile container on `--bg` canvas with top PE brand mark and zero navigation clutter.

### B.2.3 Shared Component Primitives (`src/components/`)
Every primitive mirrors the reference `portal.css` styles:
- `Button` (`.btn`, `.btn-pri`, `.btn-gold`, `.btn-line`, `.btn-danger`, `.btn-sm`, `.btn-icon`)
- `Card` & `KPICard` (`.card`, `.card-flush`, `.card-head`, `.card-body`; `.kpi` with `4px` left `--accent` bar: `c-gold`, `c-red`, `c-green`, `c-blue`, `c-purple` and `.kpi-delta.up|down|flat`)
- `Badge` (`.badge`, `.b-ok`, `.b-warn`, `.b-bad`, `.b-info`, `.b-neutral`, `.b-gold`, `.dot-ind`)
- `Table` (`.table-wrap`, sticky-style monospace `thead th`, `.row-flag` highlight, cursor pagination bar)
- `Form` & `Tabs` (`.form-grid`, `.field`, `.hint`, `.tabs`, `.tab.active`)
- `Callout` & `AlertRow` (`.callout` default/`warn`/`bad`/`ok`; `.alert-row.sev-crit|sev-med|sev-info`)
- `StockProgress` & `ChainStrip` (`.pbar`, `.pbar-legend`, `.tier-row`, `.chain-strip` ordered **Manufacturer → Distributor → Supplier → Dealer → Retailer → Customer**)
- `QRCard` (`.qr-card` displaying unit metadata; note raw tokens are never stored/rendered for reprints—PDF downloads come only from short-lived signed URLs)
- `Timeline` (`.timeline`, `.t-item`, `.t-item.bad`) — used in B2B unit history (`GET /units/{id}`); **never** exposed to public customers.
- `RegionMap` (`.map-mock`) — Admin/Manufacturer coarse IP region visualization only; never precise customer GPS.

---

## B.3 Customer Verification Page (`verify.productensure.com/v/{path}`)

- **No-JS Server-Rendered HTML:** `GET /v/{kv}.{token}.{sig}` (and any malformed path under `/v/`) always returns HTTP `200` with complete inline/self-hosted HTML+CSS that works with JavaScript disabled.
- **Security Headers:**
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'`
  - `Cache-Control: no-store, private`
  - `X-Robots-Tag: noindex, nofollow`
  - Generic `<title>` and `og:*` metadata (never leaks verification outcome in link previews).
- **Visibility-Gated Beacon (`verify-beacon.js`, external self-hosted file):**
  - Starts a `1500ms` timer only once `document.visibilityState === 'visible'` (re-evaluating on `visibilitychange`).
  - Sends `POST /api/v1/scan-events` (`keepalive: true` / `sendBeacon`) with `{ nonce }` embedded in a `data-` attribute (never inline `<script>`).
  - Never blocks UI rendering and never alters page content on `204`.
- **5 Result Banners (Exact [PRD §5.2](PRD.md#52-customer-facing-wording) Wording):**
  1. `VERIFIED` (`SOLD` or `AT_RETAILER`) → Green `.b-ok` / `.callout.ok` banner
  2. `VERIFIED_WARNING` (pre-retail `MANUFACTURED`/`IN_TRANSIT`/`IN_CUSTODY`, `MISSING`, or open alert) → Amber `.b-warn` / `.callout.warn` banner *(adds expiry line if also expired)*
  3. `EXPIRED` → Amber `.b-warn` banner with `exp_date`
  4. `REVOKED` → Red `.b-bad` banner
  5. `INVALID` → Red `.b-bad` banner
- **Safe Product & Batch Card (D3):**
  - Rendered for `VERIFIED`, `VERIFIED_WARNING`, `EXPIRED`, and `REVOKED` only (omitted for `INVALID`).
  - Fields: Brand Name, Product Name, Category, Pack Size, MRP, Consumer Helpline, Batch Number, Mfg Date, Exp Date.
- **Public Fraud Report Form & Privacy Notice:**
  - Embedded or linked at `/report` on `verify.productensure.com`.
  - Step 1: Enter E.164 phone → `POST /api/v1/fraud-reports/otp` (shows 60s resend countdown).
  - Step 2: Enter 6-digit OTP + optional `qr_code` (pre-filled if navigated from `/v/...`) + `description` (≤2,000 chars) → `POST /api/v1/fraud-reports`.
  - **No** name, email, shop name, photo upload, or GPS location fields.
  - Footer / privacy notice discloses the pseudonymous `pe_device` cookie and includes required **MaxMind GeoLite2** CC BY-SA 4.0 attribution.

---

## B.4 Customer PWA Scanner (`/app/`) & B2B Scanner Resilience

### B.4.1 Customer PWA (`https://verify.productensure.com/app/`)
- Installable web manifest (`/app/manifest.webmanifest`) + Service Worker caching static app shell & self-hosted fonts only (never caching `/v/*` or `/api/v1/*` verification responses).
- Camera pipeline (`BarcodeDetector` native API with pure-JS WASM/canvas fallback):
  1. **Decode first:** If a QR token decodes (`https://verify.productensure.com/v/...` or `{kv}.{token}.{sig}`), immediately call `POST /api/v1/verify` (`credentials: 'same-origin'`), regardless of sharpness score.
  2. **Client-only image quality fallback:** Only if decode fails, compute local frame blur/brightness score (`0.0–1.0`):
     - `< 0.5`: *"Image too blurry. Please hold still and rescan."*
     - `>= 0.5`: *"QR not detected. Please try again."*
  3. **Privacy invariant:** Frames and images are never uploaded or stored.

### B.4.2 B2B Mobile-Resilient Scanner (`app.productensure.com`)
Used on **Shipment Acceptance** (`AcceptPage.tsx`), **Dispatch** (`DispatchPage.tsx`), and **Retailer POS Sale** (`POSPage.tsx`):
- Supports both mobile/tablet camera scanning and USB/Bluetooth HID barcode scanners (keyboard-wedge input buffer).
- **Offline/Retry Scan Buffer (`AcceptPage.tsx`):** Scanned normalized QR codes are persisted in component + `IndexedDB` / `sessionStorage` draft state keyed by `shipment_id` (plus a per-attempt `Idempotency-Key` UUID v4) until `POST /api/v1/shipments/{id}/accept` succeeds, so a dropped warehouse connection never loses 200 scanned cans.
- Handles `422 MISSING_NOT_CONFIRMED` by displaying exact `missing_count` and prompting explicit user confirmation (`confirm_missing: true`) before resubmitting with a **new** `Idempotency-Key`.

---

## B.5 B2B Web SPA Architecture (`app.productensure.com`)

### B.5.1 Auth, Tokens, Idempotency & Error Handling (`src/lib/`)
- **`auth.ts`:**
  - Access token (`15m`) kept **exclusively in JS memory** (React state/closure). Never persisted in `localStorage` or `sessionStorage`.
  - Refresh calls `POST /api/v1/auth/refresh` with `credentials: 'include'` (`pe_refresh` HttpOnly cookie).
  - Global `403 COMPANY_SUSPENDED` interceptor puts the workspace into a read-only suspended notice banner (allowing `GET /me` and `GET /companies/current` / company switching only).
  - `403 BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED` displays a clear brand-specific notice without blocking other brands on the same Retailer/Distributor account.
- **`api.ts`:**
  - Automatically injects `Authorization: Bearer <token>`.
  - Automatically generates and attaches `Idempotency-Key: crypto.randomUUID()` on every authenticated `POST` except `/auth/*`. Retries on network/5xx reuse the same key; after any `4xx` response, a fresh key is generated before corrected resubmission.
- **`errors.ts`:**
  - Maps RFC 9457 Problem Details (`application/problem+json`: `code`, `detail`, `errors[]`) into inline form field errors (`VALIDATION_FAILED`) and toast/banner messages.

### B.5.2 Role Routing & Screen Inventory

| Route / Path | Allowed Roles | Screen & API Mapping |
|---|---|---|
| `/login` | Public | `LoginPage`: Email+Password (`1.1`) & Mobile OTP (`1.2`–`1.3`) tabs → auto-route by active company type or `/select-company` |
| `/select-company` | Ticket / Auth | `SelectCompanyPage`: switch between platform mode (`company_id: null`) and company memberships (`1.4`) |
| `/forgot-password`, `/reset-password` | Public | Password reset & team-invite activation (`1.7`, `1.8`) |
| `/onboarding` | Public (Invite) | `RetailerOnboardingPage`: WhatsApp/referral invite landing → OTP verify (`2.13`) → shop registration/deduplication (`2.14`, Shop Name, optional GSTIN, City, State — no KYC photo in MVP) → auto-login |
| `/admin` | `platform_role != NONE` | Platform KPIs + recent alerts (`9.1`, `9.10`, `9.16`) |
| `/admin/categories` | `Ops` (write), `Read` | Category CRUD (`9.19`–`9.21`) |
| `/admin/companies` | `Ops` (write), `Read` | Company list, Manufacturer onboarding (`9.2`), global suspend/reactivate (`9.4`–`9.5`), company member invite (`9.6`), clear rejected brand link (`9.25`) |
| `/admin/staff` | `SUPER_ADMIN` only | Platform staff list, invite/promote, suspend (`9.22`–`9.24`) |
| `/admin/alerts`, `/admin/alerts/:id` | `Fraud` (write), `Read` | Investigation queue (`9.10`–`9.13`), alert scan hashes, `ATTACK_MANUFACTURED` device blocking, `device_blocklist` (`9.14`–`9.15`) |
| `/admin/fraud-reports` | `Fraud` (write), `Read` | Public OTP fraud report queue (`9.16`–`9.17`) |
| `/admin/audit-logs` | `Audit` | Immutable platform/company audit log viewer (`9.18`) |
| `/manufacturer` | `MANUFACTURER` | Brand KPIs, Stock 360° summary (`3.10`), recent brand alerts (`8.1`) |
| `/manufacturer/products` | `MANUFACTURER` | Product catalog CRUD with category, pack size, MRP, helpline (`3.1`–`3.5`) |
| `/manufacturer/batches` | `MANUFACTURER` | Batch creation, batch revocation (`3.6`–`3.9`), QR job trigger with **`label_format` selector** (`A4_4x10`, `THERMAL_50x25`, `THERMAL_38x25`, `CUSTOM`) & status polling (`5.1`–`5.2`), **non-reprint modal warning** before 5-min PDF download (`5.3`) + `confirm-printed` (`5.4`) |
| `/manufacturer/partners` | `MANUFACTURER` | `partner_brand_links` directory (`2.6`), add Distributor / direct Supplier (`2.7`), approve (`2.8`) or terminally **reject** (`2.9`) pending Suppliers & Dealers, brand-level suspend/reactivate (`2.10`–`2.11`), invite link generator (`2.12`) |
| `/manufacturer/stock-360` | `MANUFACTURER` | 5-tier custody strip & breakdown (`GET /api/v1/stock-360`, `3.10`) + unit lookup (`4.3`) |
| `/manufacturer/shipments` | `MANUFACTURER` | Outgoing dispatch (`6.2`), chain-wide brand shipment monitor (`6.1`, `6.3`), cancel (`6.4`), resolve-lost (`6.6`), rejections (`6.7`) |
| `/manufacturer/alerts` | `MANUFACTURER` | Read-only brand `fraud_alerts` (`8.1`–`8.2`) and sanitized `scan-events` (`8.3`, region code only) |
| `/custody` | `DISTRIBUTOR`, `SUPPLIER`, `DEALER` | Unified tier-adaptive portal: Dashboard, Incoming Receipt (`6.5`), Held Inventory summary (`7.2`) & unit list (`7.1`), Outgoing Dispatch (`6.2`, `6.4`), Downstream Partners (`2.6` + Distributor `SUPPLIER`/`DEALER` add & Supplier `DEALER` add `2.7` + Invite Links `2.12`) |
| `/retailer` | `RETAILER` | Mobile-responsive shop dashboard, Incoming Receipt (`6.5`), Multi-brand Shelf Inventory summary (`7.2`) & units (`7.1`), **POS Scan-to-Sell** (`7.3` with `ALREADY_SOLD` / `BRAND_LINK_SUSPENDED` / `BRAND_LINK_REJECTED` handling), Sales History (`7.4`) |
| `/settings/team` | `CA` (any B2B company) | Company members list, invite, role change, remove (`2.1`–`2.4`) |

### B.5.3 Prototype Remediation Checklist (`Portal/Portal/` → Production React)
When translating the static `Portal/Portal/` HTML prototype into React:
- **Keep exact visual styling:** Sidebar, topbar, `.kpi` cards, `.badge` colors, `.table-wrap`, `.chain-strip` (ordered to `Manufacturer → Distributor → Supplier → Dealer → Retailer → Customer`), `.pub-shell` login visual.
- **Modify to match specs:**
  - Fix `index.html` / `chain-strip` order (`Supplier` before `Dealer`, i.e., `Distributor → Supplier → Dealer → Retailer`).
  - Generalize pharma-only copy (*"reach the patient"*, `Rx` flag) to multi-category copy.
  - Replace `verify/counterfeit.html`, `verify/already-sold.html`, `verify/invalid.html`, `verify/report.html` with [§B.3](#b3-customer-verification-page-verifyproductensurecomvpath) compliant pages.
  - Self-host `DM Sans` and `DM Mono`.
- **Do NOT port (out of scope / rejected):**
  - `stock-update.html` (manual stock edits across Distributor/Supplier/Dealer/Retailer)
  - `dealer/returns.html`, `supplier/shortage.html`, `retailer/report-issue.html`
  - `manufacturer/integration-settings.html`, deep BI `manufacturer/analytics.html`
  - `admin/faqs.html`, `admin/feedback.html`, `admin/contact-us.html`, `admin/batches.html`/`admin/qr-generation.html` creation screens, and GPS-level `admin/scanned-locations.html`

---

## B.6 Frontend Directory Structure & Verification

```text
frontend/
├── package.json
├── vite.config.ts
├── tsconfig.json               # strict: true
├── public/
│   ├── fonts/                  # Self-hosted DM Sans & DM Mono WOFF2
│   └── app/                    # Customer PWA manifest, icons, service worker
└── src/
    ├── main.tsx
    ├── App.tsx
    ├── router.tsx              # Role-guarded routes
    ├── config.ts               # API base URL
    ├── lib/                    # api.ts, auth.ts, errors.ts, format.ts
    ├── components/             # Portal design-system primitives (Button, Card, KPI, Badge, Table, ...)
    ├── features/               # auth, onboarding, admin, manufacturer, custody, shipments, inventory, pos, partners, products, batches, scanner
    └── styles/
        └── globals.css         # Reference portal.css tokens & utilities
```

### Mandatory Frontend Acceptance Tests (Vitest + Playwright)
1. **No-JS Customer Verify:** Disabling JS in Playwright on `GET /v/{valid}` and `GET /v/{invalid}` still renders the full verification result and safe product metadata in `< 1.5s`; `"fake"` and `"counterfeit"` never appear in DOM text; no external network calls (fonts/scripts) occur.
2. **Beacon Visibility Gate:** A prerendered/hidden tab sends `0` `POST /api/v1/scan-events` calls until visible for `>= 1.5s`.
3. **Auth Memory & Idempotency:** Reloading clears in-memory access token and silently restores via `pe_refresh` cookie (`POST /auth/refresh`); B2B `POST` requests include `Idempotency-Key` UUID v4 and rotate the key after `4xx`.
4. **Mobile Viewport POS & Acceptance:** At `375x812` mobile viewport, Retailer sidebar drawer opens/closes cleanly, `POSPage` scans and locks `SOLD` (and handles `409 ALREADY_SOLD` and `403 BRAND_LINK_SUSPENDED`), and `AcceptPage` preserves scanned codes across temporary network failures.
