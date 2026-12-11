import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  Button,
  Callout,
  Card,
  ChainStrip,
  KPICard,
  ReasonModal,
  StockProgress,
} from "../../components/ui";
import { UnitDetailCard } from "../../components/ui/UnitDetailCard";
import { apiRequest } from "../../lib/api";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  BatchItem,
  PageResponse,
  ProductItem,
  Stock360Response,
  UnitDetailItem,
  UnitItem,
} from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function Stock360Page() {
  const { me, notifyCompanySuspended } = useAuth();
  const role = me?.active_company?.role;
  const canRevoke = role === "COMPANY_ADMIN" || role === "MANAGER";

  const [products, setProducts] = useState<ProductItem[]>([]);
  const [batches, setBatches] = useState<BatchItem[]>([]);
  const [filterProductId, setFilterProductId] = useState("");
  const [filterBatchId, setFilterBatchId] = useState("");
  const [stock, setStock] = useState<Stock360Response | null>(null);

  const [lookupCode, setLookupCode] = useState("");
  const [lookingUp, setLookingUp] = useState(false);
  const [selectedUnit, setSelectedUnit] = useState<UnitDetailItem | null>(null);
  const [revokeModalOpen, setRevokeModalOpen] = useState(false);

  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [prodRes, batRes] = await Promise.all([
          apiRequest<PageResponse<ProductItem>>("/api/v1/products?limit=100", {
            onCompanySuspended: notifyCompanySuspended,
          }),
          apiRequest<PageResponse<BatchItem>>("/api/v1/batches?limit=100", {
            onCompanySuspended: notifyCompanySuspended,
          }),
        ]);
        if (active) {
          setProducts(prodRes.items);
          setBatches(batRes.items);
        }
      } catch (err) {
        if (active) setFeedback(extractProblemFeedback(err));
      }
    })();
    return () => {
      active = false;
    };
  }, [notifyCompanySuspended]);

  const loadStock360 = useCallback(async () => {
    setFeedback(null);
    const params = new URLSearchParams();
    if (filterProductId) params.set("product_id", filterProductId);
    if (filterBatchId) params.set("batch_id", filterBatchId);
    const qs = params.toString();
    try {
      const res = await apiRequest<Stock360Response>(
        qs ? `/api/v1/stock-360?${qs}` : "/api/v1/stock-360",
        { onCompanySuspended: notifyCompanySuspended },
      );
      setStock(res);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }, [filterProductId, filterBatchId, notifyCompanySuspended]);

  useEffect(() => {
    void loadStock360();
  }, [loadStock360]);

  async function handleLookup(ev: FormEvent) {
    ev.preventDefault();
    setLookingUp(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const unit = await apiRequest<UnitItem>("/api/v1/units/lookup", {
        method: "POST",
        body: { qr_code: lookupCode.trim() },
        onCompanySuspended: notifyCompanySuspended,
      });
      const detail = await apiRequest<UnitDetailItem>(`/api/v1/units/${unit.id}`, {
        onCompanySuspended: notifyCompanySuspended,
      });
      setSelectedUnit(detail);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLookingUp(false);
    }
  }

  async function confirmRevokeUnit(reason: string) {
    if (!selectedUnit) return;
    await apiRequest<UnitItem>(`/api/v1/units/${selectedUnit.id}/revoke`, {
      method: "POST",
      body: { reason },
      onCompanySuspended: notifyCompanySuspended,
    });
    const detail = await apiRequest<UnitDetailItem>(`/api/v1/units/${selectedUnit.id}`, {
      onCompanySuspended: notifyCompanySuspended,
    });
    setSelectedUnit(detail);
    setSuccessMsg(`Unit ${detail.id} revoked.`);
    setRevokeModalOpen(false);
    await loadStock360();
  }

  const visibleBatches = filterProductId
    ? batches.filter((b) => b.product_id === filterProductId)
    : batches;

  return (
    <PortalLayout title="Stock 360° Visibility" crumb="Manufacturer / Stock 360°">
      <div className="page-head">
        <div>
          <h1>Stock 360° Custody Visibility</h1>
          <p>
            Live tier-by-tier distribution of your serialized brand units from plant dispatch to
            retailer shelf and consumer sale.
          </p>
        </div>
        <Link to="/manufacturer/shipments" className="btn btn-pri">
          Manage Shipments
        </Link>
      </div>

      {feedback && (
        <Callout title="Stock 360° Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Updated" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      <Card className="mb-16">
        <div className="filter-bar" style={{ marginBottom: 0 }}>
          <div className="field">
            <label htmlFor="s360-prod">Filter by Product</label>
            <select
              id="s360-prod"
              value={filterProductId}
              onChange={(e) => {
                setFilterProductId(e.target.value);
                setFilterBatchId("");
              }}
            >
              <option value="">All Brand Products</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.sku} — {p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="s360-bat">Filter by Batch</label>
            <select
              id="s360-bat"
              value={filterBatchId}
              onChange={(e) => setFilterBatchId(e.target.value)}
            >
              <option value="">All Batches</option>
              {visibleBatches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.batch_number}
                </option>
              ))}
            </select>
          </div>
          <Button variant="line" onClick={() => void loadStock360()}>
            Refresh Counts
          </Button>
        </div>
      </Card>

      <div className="grid g-4" style={{ marginBottom: 16 }}>
        <KPICard label="Total Serialized" value={stock?.total_units ?? 0} accent="gold" />
        <KPICard label="In Transit" value={stock?.in_transit ?? 0} accent="blue" />
        <KPICard label="At Retailer" value={stock?.at_retailer ?? 0} accent="green" />
        <KPICard
          label="Missing / Revoked"
          value={`${stock?.missing ?? 0} / ${stock?.revoked ?? 0}`}
          accent="red"
        />
      </div>

      <Card className="mb-16">
        <h3>Canonical 5-Tier Custody Strip</h3>
        <ChainStrip
          inTransit={stock?.in_transit ?? 0}
          inTransitLegs={stock?.in_transit_legs}
          stageBatches={stock?.stage_batches}
          counts={{
            manufacturer: stock?.manufactured ?? 0,
            distributor: stock?.at_distributor ?? 0,
            supplier: stock?.at_supplier ?? 0,
            dealer: stock?.at_dealer ?? 0,
            retailer: stock?.at_retailer ?? 0,
            customer: stock?.sold ?? 0,
          }}
        />
        <div className="mt-24">
          <StockProgress
            segments={[
              { label: "Manufactured", value: stock?.manufactured ?? 0, color: "#0d4f44" },
              { label: "In Transit", value: stock?.in_transit ?? 0, color: "#c2410c" },
              { label: "Distributor", value: stock?.at_distributor ?? 0, color: "#1d4ed8" },
              { label: "Supplier", value: stock?.at_supplier ?? 0, color: "#0284c7" },
              { label: "Dealer", value: stock?.at_dealer ?? 0, color: "#7c3aed" },
              { label: "Retailer", value: stock?.at_retailer ?? 0, color: "#15803d" },
              { label: "Sold", value: stock?.sold ?? 0, color: "#4b5768" },
              { label: "Missing", value: stock?.missing ?? 0, color: "#b91c1c" },
              { label: "Revoked", value: stock?.revoked ?? 0, color: "#991b1b" },
            ]}
          />
        </div>
      </Card>

      <Card className="mb-16">
        <h3>Trace Individual QR Unit</h3>
        <form onSubmit={handleLookup}>
          <div className="filter-bar" style={{ marginBottom: 0 }}>
            <div className="field" style={{ flex: 1, minWidth: 260 }}>
              <label htmlFor="s360-qr-lookup">QR Verify URL or Compact Payload</label>
              <input
                id="s360-qr-lookup"
                value={lookupCode}
                onChange={(e) => setLookupCode(e.target.value)}
                placeholder="https://verify.productensure.com/v/1.token.sig or 1.token.sig"
                required
              />
            </div>
            <Button type="submit" variant="pri" disabled={lookingUp}>
              {lookingUp ? "Checking..." : "Trace Unit"}
            </Button>
          </div>
        </form>
      </Card>

      {selectedUnit && (
        <UnitDetailCard
          unit={selectedUnit}
          canRevoke={canRevoke}
          onRevoke={() => setRevokeModalOpen(true)}
          onClose={() => setSelectedUnit(null)}
        />
      )}

      {revokeModalOpen && selectedUnit && (
        <ReasonModal
          title="Revoke Individual Unit"
          description="Revoking invalidates this unit permanently across custody and consumer verification."
          confirmLabel="Confirm Revoke Unit"
          confirmVariant="danger"
          onCancel={() => setRevokeModalOpen(false)}
          onConfirm={confirmRevokeUnit}
        />
      )}
    </PortalLayout>
  );
}
