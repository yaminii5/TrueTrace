# ProductEnsure — Status Ledger

**Updated:** 2026-12-04

This file records which documents are authoritative, what is resolved or still open, and what was deliberately rejected. Check it before changing any spec.

---

## 1. Documents of record

| Document | Version | Scope |
|---|---|---|
| [PRD.md](PRD.md) | v2.1.3 | Product behaviour, UI architecture decision, security, multi-tier custody lifecycle, delegated onboarding, verification, fraud, role modules & screens, acceptance criteria |
| [database.md](database.md) | v2.1.2 | Complete schema: 27 tables, enums, constraints, privileges, tenant predicates |
| [api-spec.md](api-spec.md) | v1.1.2 | Every MVP endpoint, error codes |
| [FRONTEND.md](FRONTEND.md) | v1.0.2 | Two-origin UI architecture (Mobile SSR/PWA + Desktop pure-CSS SPA), `portal.css` design tokens, screen/route map, frontend tests |

If these disagree, **database.md wins on schema, api-spec.md on HTTP contracts, FRONTEND.md on UI tokens/routes, PRD.md on everything else**, and the disagreement is a bug to fix.

## 2. Superseded — do not use

| Document | Where it lives |
|---|---|
| PRD v1.2 | `docs/Product ensure.txt` (untracked) |
| DB Spec v1.1 | chat history only |
| v1.3 amendment (B1–B7), B8 rev 1, B8 rev 2, v1.3.1 | chat history only |
| PRD v2.0, v2.0.1, v2.0.2, v2.0.3, v2.1.0, v2.1.1, v2.1.2 | superseded by PRD.md v2.1.3 |
| DB Spec v2.0.2, v2.0.3, v2.1.0, v2.1.1 | superseded by database.md v2.1.2 |
| API v1.0, v1.0.1, v1.0.2, v1.1.0, v1.1.1 | superseded by api-spec.md v1.1.2 |
| FRONTEND v1.0.0, v1.0.1 | superseded by FRONTEND.md v1.0.2 |
| "ProductEnsure PRD v2.0" (prototype) | `productensure-prd.html` in the prototype portal. Not authoritative where it conflicts with the documents of record |

## 3. Decisions (resolved and open)

### D1 — Supply-chain tiers & delegated onboarding (RESOLVED — product)
- **Previous specs (v2.0.3):** 2 tiers (`Manufacturer → Retailer`), Admin-only company onboarding.
- **Decision (v2.1.3):** Adopted a **flexible multi-tier custody chain** with **5 ordered B2B company types**: `MANUFACTURER → DISTRIBUTOR → SUPPLIER → DEALER → RETAILER` (`sender.tier_rank < receiver.tier_rank`), unified `shipments` (`brand_company_id`, `sender_company_id`, `receiver_company_id`), unit status `IN_CUSTODY` alongside `AT_RETAILER`, per-holder `inventory`, `partner_brand_links` (multi-brand single-account deduplication + brand-level link suspension/rejection vs. Admin global kill-switch), `partner_invites`, and Mobile OTP login/self-onboarding.
- **Fixes prototype discrepancy:** Prototype `index.html` listed `Distributor → Dealer → Supplier`; the authoritative order is `Manufacturer → Distributor → Supplier → Dealer → Retailer`.

### D3 — Product detail fields for the customer page (RESOLVED — product)
- **Decision (v2.1.0):** Added `categories` table and universal `products` fields (`category_id`, `pack_size`, `consumer_helpline`, `mrp`) plus batch dates (`batch_number`, `mfg_date`, `exp_date`) to public verify responses when the code resolves (`VERIFIED`, `VERIFIED_WARNING`, `EXPIRED`, `REVOKED`), returning `null` for `INVALID`. Pharma-only `Rx` flags/storage fields stay dropped from core schema.

### D4 — Tech stack, KYC photo, & dev origin routing (RESOLVED — architecture)
- **CSS:** Pure CSS (`globals.css` mirroring `portal.css` + CSS Modules), no Tailwind (`tailwind.config.ts` removed).
- **QR PDF:** `ReportLab + segno`; configurable `label_format` (`A4_4x10` default, `THERMAL_50x25`, `THERMAL_38x25`, `CUSTOM`); `SKU` + `Batch Number` mandatory below QR.
- **Storage & SMS:** `boto3` against MinIO (local) and Cloudflare R2 / AWS S3 (prod); `SMSProvider` with `ConsoleSMSProvider` (dev/CI) and `MSG91Provider` (India DLT prod — register DLT sender ID + OTP template before pilot).
- **IP Geolocation:** Offline MaxMind `GeoLite2-City.mmdb` mapped to `region_centroids` (CC BY-SA 4.0 attribution in privacy/about page).
- **Shop KYC photo (`shop_photo_key`):** Deferred to Phase 2 (column kept nullable; omitted from v1.1.1 onboarding API).
- **Repo & Dev Env:** Python `3.12` aligned across `.venv` and Docker; restructure `backend/app/` → `backend/src/productensure/` and root `docker-compose.yml` → `infra/docker-compose.yml` with Nginx + `mkcert` HTTPS (`verify.localhost`, `app.localhost`, `api.localhost`).

### D2 — Prototype must be brought in line with the specs (OPEN — owner: design/frontend)

| Prototype item | Conflict | Required change |
|---|---|---|
| `index.html` tier order & pharma framing | Lists `Distributor → Dealer → Supplier`; says "reach the patient" | Reorder cards to `Distributor → Supplier → Dealer → Retailer`; generalize copy beyond pharma |
| `verify/counterfeit.html` | Says "COUNTERFEIT SUSPECTED", shows scan-anomaly reasons to the customer | Remove. Anomalies are admin-only; customer sees the 🟡 warning (PRD §5.2) |
| `verify/invalid.html` | Says the product is "likely COUNTERFEIT" | Use the PRD INVALID wording |
| `verify/already-sold.html` | Treats SOLD as a warning; shows sale date and city | Remove. SOLD is genuine; never show sale date, city or retailer |
| `verify/report.html` and embedded forms | Name, email, photo upload, no OTP | Phone OTP, optional code, description only (PRD §7) |
| `verify/genuine.html` product panel | Rx flag, certifications, storage, manufacturer physical address | Drop Rx/certifications/storage; keep category, pack size, MRP, consumer helpline, batch, mfg/exp dates (D3) |
| All verify pages | Google Fonts loaded from outside | Self-host fonts (CSP `default-src 'self'`) |
| Manufacturer: `integration-settings.html`, `analytics.html` | No backend for ERP sync, webhooks, or deep BI charts | Keep `partners`, `stock-360`, `batches`, `qr-tokens`, `alerts`/`fraud-intelligence` (read-only); drop/defer ERP sync & BI charts |
| Admin: `faqs.html`, `contact-us.html`, `feedback.html`, `scanned-locations.html`, `batches.html`/`qr-generation.html` | No backend for CMS pages; scanned locations imply precise location; Admin doesn't generate QR/batches | Keep `categories`, `companies`, `employees` (`/admin/staff`), `fraud-alerts`; restrict locations to coarse IP regions; remove Admin batch/QR creation |
| Intermediary portals: `stock-update.html`, `shortage.html`, `dealer/returns.html`, `retailer/report-issue.html` | Manual stock overrides break custody; returns and shortage tickets deferred | Keep incoming `stock-receipt`, held `inventory`, outward `dispatch`, and partner invites/approvals; remove `stock-update`, `shortage`, `returns`, `report-issue` |

## 4. Deferred (agreed, not blocking)

- Shop KYC photo upload (`companies.shop_photo_key`, upload endpoint, MIME/size validation, `KYC_REVIEW` state, Admin/Brand preview).
- Parent–child master carton / case-level QR aggregation for wholesale bulk scanning.
- WhatsApp Business OTP delivery (secondary channel alongside MSG91 SMS).
- Encrypted storage of fraud reporter phone numbers; contacting reporters.
- User-shared/permission-based location collection. MVP travel signals use approximate IP-derived regions only and are always LOW confidence.
- Damaged returns (`dealer/returns`) and resales.
- Formal supplier shortage request tickets (`supplier/shortage`).
- PostgreSQL row-level security.
- Webhooks, SAP/ERP integration settings, bulk CSV import, SSO.
- Deep BI analytics charts and static CMS support pages (`faqs`, `feedback`, `contact-us`).
- OpenAPI file (`docs/api-spec.yaml`) — generate from the FastAPI app at build time.

## 5. Rejected — do not reintroduce

Every item below was proposed, reviewed and rejected. Reopening one needs a new argument that addresses the reason given.

| Rejected | Why | Source |
|---|---|---|
| `SameSite=Strict` on the device cookie | Arrivals from other apps overwrite the device ID → false MULTI_DEVICE alerts | PRD §12 |
| 429 on the result page or in-app verify | CGNAT would deny verification to real customers | PRD §12, API §15 |
| Deleting QR keys after a date | Genuine expired products would show INVALID | PRD §12 |
| Constant-time / padded responses | Nothing secret to leak; flaky tests | PRD §12 |
| Replay-vs-retry by timing | Indistinguishable; replays already do nothing | PRD §12 |
| Idempotency key on public endpoints | Anonymous; dedup window covers retries | PRD §12 |
| `exp_date` in the nonce | Result recomputed at beacon time | PRD §12 |
| `REJECTED_FOREIGN_UNIT` scan result | Mixes supply-chain and customer scans | PRD §12 |
| `LOST` / `EXPIRED` as stored unit statuses | LOST is an action; EXPIRED is derived | PRD §12 |
| Per-unit rewrite for batch revocation | Derived at read time | PRD §12 |
| Reprinting from stored tokens | Tokens are never stored | PRD §12 |
| Trusting client-supplied device IDs | Can be invented | PRD §12 |
| Server-side image quality / image upload on verify | Privacy, bandwidth; decoded token is exact | PRD §12 |
| "Fake"/"counterfeit" wording to customers | Signals are admin-only | PRD §12 |
| Showing sale date, city or retailer to customers | Data leak; SOLD is genuine | PRD §12 |
| `ALREADY_SOLD` as a customer warning | Scares legitimate post-sale buyers; clones trigger `MULTI_DEVICE` | PRD §12 |
| Manual `stock-update` inventory overrides | Breaks unit-level chain of custody | PRD §12, API §15 |
| Brand-triggered global company suspension | One brand cannot lock out other brands on a multi-brand shop | PRD §12, API §15 |
| Microservices for the MVP | Modular monolith is enough | PRD §12 |
| Native mobile apps (iOS/Android) | Mobile no-JS HTML + `/app/` PWA + responsive B2B SPA cover both audiences without app-store overhead | PRD §12, FRONTEND §B.1 |
| Single SPA for customer verify & B2B; PWA on `app.`; SPA-rendered verify | Breaks no-JS verify requirement and `SameSite=Lax` device-cookie / CSP origin isolation | PRD §12, FRONTEND §B.1 |
| Blockchain ledger in MVP | Append-only DB audit/event tables (`pe_app` `INSERT`/`SELECT` only) provide immutability without operational overhead | PRD §12 |
| Internal unit IDs as staff scan input | Scanners read codes; receivers can't see in-transit IDs | API §15 |
| `unit_status` / `counted` in public responses | Leaks state; enables evasion testing | API §15 |
| 404 that confirms a unit exists (reports, acceptance) | Existence disclosure | API §15 |
| Refresh token in a response body | XSS theft | API §15 |
| Member add only for existing users | Email enumeration; no onboarding | API §15 |
| `DELETE` with a body | Proxies drop it | API §15 |
| Streaming or permanently keeping QR PDFs | Signed URLs; delete after print or 30 days | API §15 |
| One QR job per batch | Replaced by reservation | API §15 |
| Public `/readyz` | Reveals infrastructure health | API §15 |

## 6. Next steps

1. **Pre-Phase-1 Restructure PR:** Align Python to `3.12`; `git mv` `backend/app/` → `backend/src/productensure/` and root `docker-compose.yml` → `infra/docker-compose.yml`; remove empty `frontend/tailwind.config.ts`, `docs/design.md`, `docs/workflow.md`, `docs/api-spec.yaml`; add `infra/docker-compose.yml` (Postgres, Redis, MinIO, Nginx + `mkcert`), `backend/pyproject.toml`, and `.github/workflows/`.
2. **DLT Pre-work:** Start MSG91 sender ID & OTP template DLT registration in parallel (1–2 week lead time).
3. **Phase 1 (Foundation):** Migration 001 (citext, enums, 27 tables, `pe_migrator` / `pe_app` roles and privileges), `region_centroids` seed, initial categories seed, and multi-tier demo seed (`Manufacturer`, `Distributor`, `Supplier`, `Dealer`, `Retailer`). Align prototype portal (`D2`) in parallel.
