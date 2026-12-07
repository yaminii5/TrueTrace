# TrueTrace (ProductEnsure) — End-to-End Phase-by-Phase Walkthrough (Tesla Example)

This guide walks through **Phases 0–9** of the live TrueTrace application using **Tesla Motors** as the end-to-end example, including exact login credentials, sample inputs, and verification checks at every step.

---

## 0. Start the Local Servers

Run Backend and Frontend in two terminals:

**Terminal 1 — Backend API & Public Verify Origin (`http://127.0.0.1:8000`)**
```powershell
cd e:\workspace2\TrueTrace\backend
.\.venv\Scripts\python.exe -m uvicorn productensure.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — B2B & Admin Portal (`http://localhost:5173`)**
```powershell
cd e:\workspace2\TrueTrace\frontend
npm run dev
```

*(Note: With `SMS_PROVIDER=console` and `DEV_EXPOSE_OTP=true` in `backend/.env`, Mobile OTP codes appear in the login/report Dev OTP banner and in the backend terminal.)*

---

## Logins & Accounts Reference

Portal Login URL: **`http://localhost:5173/login`**

| Role / Tier | Company Name | Company ID | Email | Phone (Mobile OTP) | Password |
|---|---|---|---|---|---|
| **Platform Super Admin** | Platform | — | `admin@productensure.local` | — | `TrueTraceDemo#2026` |
| **Manufacturer (Brand)** | `Tesla Motors` | `66a66af3-0cba-41ba-a29f-72cbc278af01` | `tesla@admin.in` | `+918794561230` | *(your set password)* |
| **Distributor** | `Tesla West Distributor` | `2f4a0809-d231-45b1-b950-05af0e495489` | `distributor@tesla-partner.in` | `+919811100001` | `TrueTraceDemo#2026` |
| **Supplier** | `Tesla Metro Supplier` | `a2b68404-5e28-4a4a-bacf-a584440c3dc8` | `supplier@tesla-partner.in` | `+919811100002` | `TrueTraceDemo#2026` |
| **Dealer** | `Tesla City Dealer` | `f7701e37-d34c-40f0-ab7a-35ebaac39b1f` | `dealer@tesla-partner.in` | `+919811100003` | `TrueTraceDemo#2026` |
| **Retailer** | `Tesla Hub Retailer` | `1efa4996-1dc3-46ac-b102-7c20242d613a` | `retailer@tesla-partner.in` | `+919811100004` | `TrueTraceDemo#2026` |

---

## Phase 1 & 2 — Super Admin Onboarding & Partner Setup

### 2.1 Super Admin Creates Manufacturer Company
1. Log in at `http://localhost:5173/login` as **`admin@productensure.local`** / `TrueTraceDemo#2026`.
2. Go to **Companies** (`/admin/companies`) → click **Create Company**.
3. Example inputs:
   - **Name:** `Tesla Motors`
   - **Type:** `Manufacturer` (`MANUFACTURER`)
   - **Admin Email:** `tesla@admin.in`
   - **Admin Phone:** `+918794561230`
   - **Reason:** `"Onboarding Tesla manufacturer"`
4. Open the generated invite URL (`dev_invite_url` banner or email) to activate `tesla@admin.in` and set its password.

### 2.2 Invite / Link Supply-Chain Partners
- Manufacturers/partners invite downstream tiers (`Distributor → Supplier → Dealer → Retailer`) under **Partners** using `POST /api/v1/partners/invite` (or via Mobile OTP onboarding).
- All 4 Tesla partners above are already linked (`ACTIVE`) to `Tesla Motors`.

---

## Phase 3 — Product Catalog & Batch Creation

Log in as **`tesla@admin.in`** (or Mobile OTP **`+918794561230`**) at `http://localhost:5173/login`.

### 3.1 Create a Product (`/products`)
- **Category:** `Automotive Lubricants` *(or `Consumer Electronics`)*
- **SKU:** `TESLA-WC-GEN3`
- **Name:** `Tesla Wall Connector Gen 3`
- **Pack Size:** `1 Unit (7.3m Cable)`
- **MRP:** `45000.00`
- **Consumer Helpline:** `1800-103-8375`
- **Description:** `Genuine Tesla Gen 3 AC home charging unit with Wi-Fi connectivity.`

### 3.2 Create a Batch (`/batches`)
- **Product:** `Tesla Wall Connector Gen 3 (TESLA-WC-GEN3)`
- **Batch Number:** `BATCH-TSL-2026-01`
- **Total Units:** `20`
- **Mfg Date:** `2026-12-01`
- **Exp Date:** `2027-12-01`

---

## Phase 4 — Cryptographic QR Generation & Print Confirmation

Still logged in as **`tesla@admin.in`**:
1. Open batch **`BATCH-TSL-2026-01`** → **Generate QR Labels**.
2. Enter:
   - **Requested Units:** `10` *(reserves 10 of the 20 units)*
   - **Label Format:** `A4_4x10`
3. Wait for job status **`COMPLETED`** (PDF uploaded to Backblaze B2).
4. Click **Download PDF** (short-TTL S3v4 presigned URL), accept the non-reprint warning, and click **Confirm Printed**.
   - Once printed/expired, re-downloading returns `410` by design (`PRD §4.6`).

### Example Decoded QR URLs (from `BATCH-TSL-2026-01`)
```text
https://verify.productensure.com/v/1.7BuB0vUWunjMs2dyacFx1H.4opb0uccsjZGZ4HtRt2dim
https://verify.productensure.com/v/1.3SZdIu3nVFqsh0pduPjHrw.7gfpxTc6SKgD45H6geZIae
https://verify.productensure.com/v/1.086VdCp96Ft8pgcNOfe5JI.5HzFbpHVC5iUjrLIL1t25Z
https://verify.productensure.com/v/1.28S1re6OXjfPj7v7EAx0pg.2KBwU3nlW4T50CXisZ3RUC
https://verify.productensure.com/v/1.2iN5hgKNqAV0XbyNHHYikw.5QG1BHkmalgnPh6awEUcTm
https://verify.productensure.com/v/1.6eNd06wWSeNfNZkF3NMfWQ.0SlKJofdFk5Xopkpvqav4p
https://verify.productensure.com/v/1.5m29GFKi5Rd6UHXl5RvnSz.0ATtWcbCz6h9OAXfrhgQha
https://verify.productensure.com/v/1.7AC8LSEqw4un8rDLjvHoJf.0Q4WHKv1uJanFQ41Pzy3TH
https://verify.productensure.com/v/1.7hwnOeWiR4T0J84UAGgV4J.7St0LTaBfWingHFDb5vDoU
https://verify.productensure.com/v/1.09RmKqR1tQOJMueYpWH0MY.4T5mq53KiabJ28kTQLa0gs
```

---

## Phase 5 — 5-Tier Supply-Chain Custody (`Manufacturer → Distributor → Supplier → Dealer → Retailer`)

Every hop enforces strict downward direction (`sender.tier_rank < receiver.tier_rank`).

1. **Manufacturer (`tesla@admin.in` / `+918794561230`):**
   - Go to **Shipments → Dispatch**, select **`Tesla West Distributor`**, pick batch `BATCH-TSL-2026-01` + count `10` (or scan codes), and submit.
2. **Distributor (`distributor@tesla-partner.in` / `+919811100001`):**
   - Open **Incoming Shipments** → paste the 10 QR URLs → **Add Scanned Code(s)** → **Submit Acceptance** (`IN_CUSTODY`).
   - Dispatch to **`Tesla Metro Supplier`**.
3. **Supplier (`supplier@tesla-partner.in` / `+919811100002`):**
   - Accept incoming shipment → dispatch to **`Tesla City Dealer`**.
4. **Dealer (`dealer@tesla-partner.in` / `+919811100003`):**
   - Accept incoming shipment → dispatch to **`Tesla Hub Retailer`**.
5. **Retailer (`retailer@tesla-partner.in` / `+919811100004`):**
   - Accept incoming shipment → units automatically transition to **`AT_RETAILER`** (shelf inventory).

*(Check **Stock 360°** as `tesla@admin.in` anytime to watch inventory counts move across tiers.)*

---

## Phase 6 — Retailer POS Scan-to-Sell

1. Log in as **Retailer** (`retailer@tesla-partner.in` / `+919811100004`).
2. Open **POS / Scan-to-Sell**.
3. Paste or scan 1 QR code (e.g. `1.7BuB0vUWunjMs2dyacFx1H.4opb0uccsjZGZ4HtRt2dim`) and complete the sale.
   - Unit status moves `AT_RETAILER → SOLD` with an immutable `sales` record.
   - Scanning the same code at POS a second time returns `409 ALREADY_SOLD`.

---

## Phase 7 — Public Customer Verification (`/v/*`, `/app/`, `/report`)

Public customer origin (local): **`http://127.0.0.1:8000`**

1. **Sold Product Verification:**
   - Open `http://127.0.0.1:8000/v/1.7BuB0vUWunjMs2dyacFx1H.4opb0uccsjZGZ4HtRt2dim`
   - Displays **QR VERIFIED · SOLD** (`Sold by an authorized retailer`), Tesla product/batch fields, and **hides** retailer name, city, and sale date.
2. **In-Stock Product Verification:**
   - Open any of the other 9 codes (e.g. `http://127.0.0.1:8000/v/1.3SZdIu3nVFqsh0pduPjHrw.7gfpxTc6SKgD45H6geZIae`)
   - Displays **QR VERIFIED · IN STOCK** (`In stock at an authorized retailer`).
3. **Invalid / Tampered QR Verification:**
   - Open `http://127.0.0.1:8000/v/1.FakePayload.BadSig000000`
   - Displays **INVALID QR** with `null` / hidden product details (`200 OK`, never `429`).
4. **Customer PWA Scanner:**
   - Open `http://127.0.0.1:8000/app/` and scan/paste any code (`POST /api/v1/verify`).
5. **Anonymous Fraud Report:**
   - Open `http://127.0.0.1:8000/report` (or click **Report an Issue** on `/v/*`), enter phone (e.g. `+919900001111`), enter OTP from backend logs, attach optional QR code + description, and submit.

---

## Phase 8 — Fraud Engine, Admin Investigation & Brand Intelligence

### 8.1 Platform Admin Investigation (`admin@productensure.local`)
1. **Fraud Alerts (`/admin/alerts`):** Inspect `MULTI_DEVICE`, `IMPOSSIBLE_TRAVEL`, `REJECTED_FOREIGN_UNIT`, or `SHORTAGE` alerts and their linked `scan_events`.
   - Resolve with an audit `reason` (`DETECTED → INVESTIGATING → RESOLVED`).
   - Selecting **`ATTACK_MANUFACTURED`** blocks the offending `device_id_hash` in the **Device Blocklist** and clears the 🟡 warning for legitimate customers.
2. **Device Blocklist (`/admin/blocklist`):** View/unblock blocked device hashes.
3. **Fraud Reports (`/admin/fraud-reports`):** Review customer reports submitted from `/report` (`NEW → UNDER_REVIEW → RESOLVED` / `DISMISSED`).
4. **Audit Logs (`/admin/audit-logs`):** View immutable audit records for every admin write/read.

### 8.2 Brand Read-Only Visibility (`tesla@admin.in` / `+918794561230`)
- **Stock 360°:** Shows live unit breakdown (`At Retailer: 9`, `Sold: 1`, `Generated: 0`).
- **Fraud Intelligence:** Read-only view of alerts and customer reports linked to `Tesla Motors` products.

---

## Phase 9 — Ops, Security, IaC, Monitoring & Backups

- **Security & Load Verification:** `backend/tests/eval/test_phase9_security_eval.py` & `backend/tests/load/benchmark_phase9.py`
- **OpenAPI Spec:** `docs/api-spec.yaml` (`python -m scripts.export_openapi --check`)
- **CI Pipeline:** `.github/workflows/ci.yml`
- **Container Stack:** `infra/docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`
- **Zero-Card Cloud Blueprint:** `infra/main.tf`, `infra/variables.tf`, `infra/terraform.tfvars.example`
- **Prometheus Alerts:** `infra/prometheus/alerts.yml` & `infra/prometheus/prometheus.yml`
- **Production Seed & DB Backups:**
  - `python -m scripts.seed --prod-admin` (`SUPER_ADMIN_EMAIL`, `SUPER_ADMIN_PASSWORD`)
  - `infra/scripts/backup_restore.ps1` / `infra/scripts/backup_restore.sh`
