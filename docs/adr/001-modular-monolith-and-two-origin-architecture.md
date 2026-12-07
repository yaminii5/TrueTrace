# ADR 001 — Modular Monolith & Two-Origin Architecture

**Status:** Accepted  
**Date:** 2026-12-08  

## Context
ProductEnsure serves two very different audiences with conflicting security, performance, and UX constraints:
1. **B2B Supply-Chain Portals** (`MANUFACTURER`, `DISTRIBUTOR`, `SUPPLIER`, `DEALER`, `RETAILER`, and Platform Admin): Rich desktop/tablet workflows requiring authenticated tenant isolation, idempotent state transitions, bulk scanning, and PDF label downloads.
2. **Public Consumer Verification** (`/v/{path}`, `/app/`, `/report`): Zero-login mobile traffic arriving from native phone cameras, WhatsApp/messaging links, and carrier CGNAT networks, requiring `< 1.5s` no-JS SSR rendering, strict privacy isolation, and defense against manufactured-device fraud attacks.

## Decision
1. **Modular Monolith (`backend/src/productensure/`):** Single FastAPI codebase + Celery workers sharing PostgreSQL 15+ (`pe_app` / `pe_migrator` least-privilege split), Redis cache/broker, and S3-compatible object storage (Backblaze B2 / MinIO / R2).
2. **Swappable Runtime Adapters:** Environment switches (`CACHE_BACKEND`, `JOB_RUNNER`, `STORAGE_BACKEND`, `SMS_PROVIDER`, `EMAIL_PROVIDER`) allow native local Windows development (`memory`/`background`/`local`/`console`) and containerized/cloud production (`redis`/`celery`/`s3`/`msg91`/`smtp`) without application code rewrites.
3. **Two-Origin Separation (`app.`/`api.` vs `verify.`):**
   - `app.` serves the pure-CSS React 18 SPA talking to `api.` using in-memory JWT + `SameSite=Strict` refresh cookie.
   - `verify.` serves server-rendered Jinja2 HTML (`GET /v/{path}`) and the `/app/` PWA with `default-src 'self'` CSP, `SameSite=Lax` `pe_device` cookie, and Nginx-enforced blocking of B2B `/api/` routes and internal `/readyz`/`/metrics`.

## Consequences
- Zero microservice network hops or distributed transaction overhead for atomic supply-chain acceptance and POS sales locking.
- Clean origin/cookie isolation prevents cross-app `pe_device` resets while keeping B2B refresh cookies `SameSite=Strict`.
- Single repository CI (`.github/workflows/ci.yml`) validates schema migrations, OpenAPI drift (`docs/api-spec.yaml`), `mypy --strict`, security evals, and frontend builds together.
