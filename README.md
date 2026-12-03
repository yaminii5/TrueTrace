# ProductEnsure (TrueTrace)

Cryptographic B2B2C product traceability, anti-counterfeit risk analytics, and multi-tier supply-chain custody platform.

**Canonical Tier Order:** `MANUFACTURER → DISTRIBUTOR → SUPPLIER → DEALER → RETAILER`

## Authoritative Documentation

| Document | Scope |
|---|---|
| [PRD.md](docs/PRD.md) | Product requirements, security model, lifecycle rules, UI origin architecture, acceptance criteria (`v2.1.3`) |
| [database.md](docs/database.md) | Complete PostgreSQL schema: 29 enums, 27 categorized tables, privileges, tenant predicates (`v2.1.2`) |
| [api-spec.md](docs/api-spec.md) | REST/JSON contracts, idempotency, error codes (`v1.1.2`) |
| [FRONTEND.md](docs/FRONTEND.md) | Dual-origin UI architecture (`verify.` SSR/PWA & `app.` pure-CSS React SPA), design tokens (`v1.0.2`) |
| [STATUS.md](docs/STATUS.md) | Decisions ledger, prototype remediation checklist, deferred/rejected items |

## Architecture & Development Mode

- **Phases 0–8 (Native Local Stack):** FastAPI (`backend/src/productensure`), React 18 + Vite + pure CSS (`frontend/`), and local PostgreSQL 15+ using `.env`-configured adapters (`CACHE_BACKEND=memory`, `JOB_RUNNER=background`, `STORAGE_BACKEND=local`, `SMS_PROVIDER=console`).
- **Phase 9+ (Docker & Cloud Parity):** `infra/docker-compose.yml` adds PostgreSQL, Redis, Celery, MinIO/R2/S3, Nginx + `mkcert` HTTPS, and MSG91 India DLT via `.env` switches with zero business-logic changes.

## Local Quickstart (After Phase 1 Setup)

```powershell
# 1. Copy env contract and set local Postgres passwords/keys
Copy-Item backend\.env.example backend\.env

# 2. Backend checks (from backend/)
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m mypy --strict src
.\.venv\Scripts\python.exe -m pytest

# 3. Run API & Web SPA in separate terminals
# Terminal A (from backend/): .\.venv\Scripts\python.exe -m uvicorn productensure.main:app --reload --host 127.0.0.1 --port 8000
# Terminal B (from frontend/): npm run dev
```
