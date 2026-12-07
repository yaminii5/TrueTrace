import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Callout, Card, DataTable, KPICard, type TableColumn } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { ApiProblemError } from "../../lib/errors";
import { formatMoney, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type { SaleRecord } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";
import { ScannerInput } from "../scanner/ScannerInput";

interface PosAlertState {
  tone: "bad" | "warn";
  title: string;
  message: string;
  code: string | null;
}

function mapPosError(err: unknown): PosAlertState {
  if (err instanceof ApiProblemError) {
    switch (err.code) {
      case "ALREADY_SOLD":
        return {
          tone: "bad",
          title: "Already Sold — Duplicate Checkout Blocked",
          message:
            "This serialized unit was already sold previously. Verify the seal and do not complete duplicate checkout.",
          code: err.code,
        };
      case "UNIT_REVOKED":
        return {
          tone: "bad",
          title: "Recalled / Revoked Unit — Do Not Sell",
          message:
            "This unit or its production batch has been revoked by the manufacturer. Hold the item aside and contact the brand.",
          code: err.code,
        };
      case "UNIT_NOT_IN_INVENTORY":
        return {
          tone: "warn",
          title: "Unit Not in Shop Inventory",
          message:
            "This unit is not currently in your store's AT_RETAILER stock (it may still be IN_TRANSIT or held by another store).",
          code: err.code,
        };
      case "BRAND_LINK_SUSPENDED":
      case "BRAND_LINK_REJECTED":
      case "BRAND_LINK_PENDING":
      case "BRAND_LINK_NOT_FOUND":
        return {
          tone: "bad",
          title: "Brand Authorization Blocked",
          message: err.message,
          code: err.code,
        };
      case "INVALID_CODE":
        return {
          tone: "warn",
          title: "Unrecognized or Tampered QR Code",
          message: "Submitted payload failed cryptographic signature or origin checks.",
          code: err.code,
        };
      default:
        break;
    }
  }
  const fb = extractProblemFeedback(err);
  return {
    tone: "bad",
    title: err instanceof ApiProblemError ? err.problem.title || "POS Checkout Error" : "POS Checkout Error",
    message: fb.banner,
    code: err instanceof ApiProblemError ? err.code : null,
  };
}

export function POSPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const company = me?.active_company;
  const isSuspended = company?.status === "SUSPENDED";

  const [submitting, setSubmitting] = useState(false);
  const [lastSale, setLastSale] = useState<SaleRecord | null>(null);
  const [posAlert, setPosAlert] = useState<PosAlertState | null>(null);
  const [sessionSales, setSessionSales] = useState<SaleRecord[]>([]);

  const lastAttemptRef = useRef<{ qrCode: string; idemKey: string } | null>(null);

  const sessionTotal = useMemo(() => {
    const sum = sessionSales.reduce((acc, s) => {
      const val = Number(s.product.mrp);
      return Number.isNaN(val) ? acc : acc + val;
    }, 0);
    return sum.toFixed(2);
  }, [sessionSales]);

  const lastStatusLabel = lastSale && !posAlert ? "SOLD" : posAlert?.code ?? "Ready";

  async function handleSellScan(qrCode: string) {
    if (isSuspended || submitting) return;

    const idemKey =
      lastAttemptRef.current && lastAttemptRef.current.qrCode === qrCode
        ? lastAttemptRef.current.idemKey
        : crypto.randomUUID();
    lastAttemptRef.current = { qrCode, idemKey };

    setSubmitting(true);
    setPosAlert(null);

    try {
      const sale = await apiRequest<SaleRecord>("/api/v1/sales", {
        method: "POST",
        idempotencyKey: idemKey,
        body: { qr_code: qrCode },
        onCompanySuspended: notifyCompanySuspended,
      });
      lastAttemptRef.current = null;
      setLastSale(sale);
      setSessionSales((prev) => {
        if (prev.some((row) => row.id === sale.id)) return prev;
        return [sale, ...prev];
      });
    } catch (err) {
      if (err instanceof ApiProblemError && err.status >= 400 && err.status < 500) {
        lastAttemptRef.current = null;
      }
      setLastSale(null);
      setPosAlert(mapPosError(err));
    } finally {
      setSubmitting(false);
    }
  }

  const columns: TableColumn<SaleRecord>[] = [
    {
      key: "time",
      header: "Sold At",
      render: (r) => <span style={{ fontSize: 12.5 }}>{formatUtcTimestamp(r.sold_at)}</span>,
    },
    {
      key: "product",
      header: "Product",
      render: (r) => (
        <div>
          <strong>{r.product.name}</strong>
          <div className="muted mono" style={{ fontSize: 11.5 }}>
            {r.product.sku}
            {r.product.pack_size ? ` · ${r.product.pack_size}` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "batch",
      header: "Brand & Batch",
      render: (r) => (
        <div>
          <div style={{ fontSize: 12.5 }}>{r.brand.name}</div>
          <div className="muted mono" style={{ fontSize: 11.5 }}>
            {r.batch.batch_number}
          </div>
        </div>
      ),
    },
    {
      key: "mrp",
      header: "MRP",
      render: (r) => <strong>{formatMoney(r.product.mrp)}</strong>,
    },
    {
      key: "status",
      header: "Lock State",
      render: () => (
        <Badge tone="ok" dot>
          SOLD
        </Badge>
      ),
    },
  ];

  return (
    <PortalLayout title="POS Scan-to-Sell" crumb="Retailer / POS Scan-to-Sell">
      <div className="page-head">
        <div>
          <h1>Point of Sale Checkout</h1>
          <p>
            Scan an accepted store unit via USB scanner, camera, or pasted QR payload to
            permanently lock it as <strong>SOLD</strong>.
          </p>
        </div>
        <div className="row-actions">
          <Link to="/retailer/sales" className="btn btn-gold">
            Sales History
          </Link>
          <Link to="/retailer/inventory" className="btn btn-line">
            Inventory (FEFO)
          </Link>
        </div>
      </div>

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Session Units Sold" value={sessionSales.length} accent="green" />
        <KPICard label="Session Billing Value" value={formatMoney(sessionTotal)} accent="gold" />
        <KPICard
          label="Last Scan Status"
          value={lastStatusLabel}
          accent={posAlert ? "red" : "green"}
        />
      </div>

      <Card className="mb-4">
        <div className="card-head">
          <h2>Scan Unit QR for Checkout</h2>
          <Badge tone={isSuspended ? "bad" : "info"} dot>
            {isSuspended ? "Suspended" : submitting ? "Locking Sale…" : "Scanner Ready"}
          </Badge>
        </div>
        <div className="card-body">
          <ScannerInput
            id="pos-qr-scan"
            label="QR Verify URL or Compact Payload"
            placeholder="Scan barcode gun (auto-submits on Enter), use camera, or paste https://.../v/1.token.sig"
            singleMode
            singleActionLabel={submitting ? "Recording Sale…" : "Complete Sale"}
            onSingleScan={(code) => void handleSellScan(code)}
            disabled={submitting || isSuspended}
          />
          {isSuspended && (
            <div className="field-error" style={{ marginTop: 8 }}>
              POS checkout is disabled while your organization is suspended.
            </div>
          )}
        </div>
      </Card>

      {posAlert && (
        <div style={{ marginTop: 16 }}>
          <Callout title={posAlert.title} tone={posAlert.tone}>
            <p>{posAlert.message}</p>
            {posAlert.code === "UNIT_NOT_IN_INVENTORY" && (
              <div style={{ marginTop: 8 }}>
                <Link to="/retailer/shipments" className="btn btn-line btn-sm">
                  Check Incoming Shipments
                </Link>
              </div>
            )}
          </Callout>
        </div>
      )}

      {lastSale && !posAlert && (
        <div style={{ marginTop: 16 }}>
          <Callout title="Sale Recorded & Unit Locked (SOLD)" tone="ok">
            <div className="row-actions" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
              <div>
                <strong>{lastSale.product.name}</strong> ({lastSale.product.sku}
                {lastSale.product.pack_size ? ` · ${lastSale.product.pack_size}` : ""})
                <div className="muted" style={{ fontSize: 12.5, marginTop: 4 }}>
                  Brand: {lastSale.brand.name} · Batch{" "}
                  <span className="mono">{lastSale.batch.batch_number}</span> · Exp{" "}
                  {lastSale.batch.exp_date}
                </div>
                <div className="muted mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                  Receipt: {lastSale.id} · Unit: {lastSale.qr_unit_id}
                </div>
              </div>
              <div style={{ textAlign: "right" }}>
                <Badge tone="ok" dot>
                  SOLD
                </Badge>
                <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
                  {formatMoney(lastSale.product.mrp)}
                </div>
                <div className="muted" style={{ fontSize: 11.5 }}>
                  {formatUtcTimestamp(lastSale.sold_at)}
                </div>
              </div>
            </div>
          </Callout>
        </div>
      )}

      <div style={{ marginTop: 18 }}>
        <Card flush>
          <div className="card-head">
            <h2>Current Shift Checkouts ({sessionSales.length})</h2>
            <Link to="/retailer/sales" className="btn btn-line btn-sm">
              Full Sales Ledger
            </Link>
          </div>
          <DataTable
            columns={columns}
            rows={sessionSales}
            rowKey={(r) => r.id}
            emptyText="No units checked out yet in this browser session. Scan a QR label above to sell."
          />
        </Card>
      </div>
    </PortalLayout>
  );
}
