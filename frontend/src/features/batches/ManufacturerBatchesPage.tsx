import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  ReasonModal,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { BatchItem, PageResponse, ProductItem } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";
import { BatchQrPanel } from "./BatchQrPanel";

export function ManufacturerBatchesPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialProductId = searchParams.get("product_id") ?? "";
  const initialQrBatchId = searchParams.get("qr_batch");

  const role = me?.active_company?.role;
  const canCreate = role === "COMPANY_ADMIN" || role === "MANAGER";
  const canRevokeBatch = role === "COMPANY_ADMIN";

  const [products, setProducts] = useState<ProductItem[]>([]);
  const [batches, setBatches] = useState<BatchItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [filterProductId, setFilterProductId] = useState(initialProductId);

  const [showCreate, setShowCreate] = useState(false);
  const [productId, setProductId] = useState(initialProductId);
  const [batchNumber, setBatchNumber] = useState("");
  const [mfgDate, setMfgDate] = useState("");
  const [expDate, setExpDate] = useState("");
  const [totalUnits, setTotalUnits] = useState("100");
  const [creating, setCreating] = useState(false);

  const [revokeTarget, setRevokeTarget] = useState<BatchItem | null>(null);
  const [selectedQrBatchId, setSelectedQrBatchId] = useState<string | null>(initialQrBatchId);
  const qrPanelRef = useRef<HTMLDivElement | null>(null);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadProducts = useCallback(async () => {
    try {
      const res = await apiRequest<PageResponse<ProductItem>>("/api/v1/products?limit=100", {
        onCompanySuspended: notifyCompanySuspended,
      });
      setProducts(res.items);
      if (res.items[0] && !productId) {
        setProductId(res.items[0].id);
      }
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }, [notifyCompanySuspended, productId]);

  const loadBatches = useCallback(
    async (cursor?: string) => {
      setFeedback(null);
      const params = new URLSearchParams({ limit: "25" });
      if (filterProductId) params.set("product_id", filterProductId);
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<BatchItem>>(
          `/api/v1/batches?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setBatches((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      }
    },
    [filterProductId, notifyCompanySuspended],
  );

  useEffect(() => {
    void loadProducts();
  }, [loadProducts]);

  useEffect(() => {
    void loadBatches();
  }, [loadBatches]);

  useEffect(() => {
    if (selectedQrBatchId && typeof qrPanelRef.current?.scrollIntoView === "function") {
      qrPanelRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [selectedQrBatchId, batches.length]);

  async function handleCreateBatch(ev: FormEvent) {
    ev.preventDefault();
    setCreating(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const created = await apiRequest<BatchItem>("/api/v1/batches", {
        method: "POST",
        onCompanySuspended: notifyCompanySuspended,
        body: {
          product_id: productId,
          batch_number: batchNumber.trim(),
          mfg_date: mfgDate,
          exp_date: expDate,
          total_units: Number(totalUnits),
        },
      });
      setSuccessMsg(`Created batch "${created.batch_number}" (${created.total_units} units).`);
      setBatchNumber("");
      setMfgDate("");
      setExpDate("");
      setShowCreate(false);
      await loadBatches();
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setCreating(false);
    }
  }

  async function confirmRevokeBatch(reason: string) {
    if (!revokeTarget) return;
    const updated = await apiRequest<BatchItem>(`/api/v1/batches/${revokeTarget.id}/revoke`, {
      method: "POST",
      body: { reason },
      onCompanySuspended: notifyCompanySuspended,
    });
    setBatches((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
    setSuccessMsg(`Revoked batch "${updated.batch_number}". All units now evaluate to REVOKED.`);
    setRevokeTarget(null);
  }

  const productById = new Map(products.map((p) => [p.id, p]));
  const selectedQrBatch = selectedQrBatchId
    ? (batches.find((b) => b.id === selectedQrBatchId) ?? null)
    : null;

  const columns: TableColumn<BatchItem>[] = [
    {
      key: "batch",
      header: "Batch Number",
      render: (row) => {
        const prod = productById.get(row.product_id);
        return (
          <div>
            <strong>{row.batch_number}</strong>
            <div className="muted" style={{ fontSize: 11.5 }}>
              {prod ? `${prod.sku} — ${prod.name}` : row.product_id}
            </div>
          </div>
        );
      },
    },
    {
      key: "dates",
      header: "Mfg / Exp",
      render: (row) => (
        <span className="mono">
          {row.mfg_date} → {row.exp_date}
        </span>
      ),
    },
    {
      key: "capacity",
      header: "Reserved / Total",
      render: (row) => (
        <span className="mono">
          {row.generated_units} / {row.total_units}
        </span>
      ),
    },
    {
      key: "status",
      header: "Batch Status",
      render: (row) =>
        row.revoked_at ? (
          <Badge tone="bad" dot>
            REVOKED
          </Badge>
        ) : (
          <Badge tone="ok" dot>
            ACTIVE
          </Badge>
        ),
    },
    {
      key: "created",
      header: "Created",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) => (
        <div className="row-actions">
          <Button
            variant={selectedQrBatchId === row.id ? "pri" : "line"}
            size="sm"
            onClick={() =>
              setSelectedQrBatchId((cur) => (cur === row.id ? null : row.id))
            }
          >
            QR Labels
          </Button>
          <Link to={`/manufacturer/units?batch_id=${row.id}`} className="btn btn-line btn-sm">
            Inspect Units
          </Link>
          {canRevokeBatch && !row.revoked_at && (
            <Button variant="danger" size="sm" onClick={() => setRevokeTarget(row)}>
              Revoke Batch
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <PortalLayout title="Production Batches" crumb="Manufacturer / Batches">
      <div className="page-head">
        <div>
          <h1>Production Batches</h1>
          <p>
            Define manufacturing lots and expiry windows. Batch revocation is COMPANY_ADMIN only and
            invalidates every unit in the batch at read time.
          </p>
        </div>
        {canCreate && (
          <Button variant="pri" onClick={() => setShowCreate((v) => !v)}>
            {showCreate ? "Close Form" : "+ Create Batch"}
          </Button>
        )}
      </div>

      {feedback && (
        <Callout title="Batch Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Saved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      {showCreate && canCreate && (
        <Card className="mb-16">
          <h3>Create Production Batch</h3>
          <form onSubmit={handleCreateBatch}>
            <div className="form-grid">
              <div className={`field ${feedback?.fields.product_id ? "has-error" : ""}`}>
                <label htmlFor="bat-product">
                  Product SKU <span className="req">*</span>
                </label>
                <select
                  id="bat-product"
                  value={productId}
                  onChange={(e) => setProductId(e.target.value)}
                  required
                >
                  <option value="">Select Product...</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.sku} — {p.name}
                    </option>
                  ))}
                </select>
                {feedback?.fields.product_id && (
                  <span className="field-error">{feedback.fields.product_id}</span>
                )}
              </div>
              <div className={`field ${feedback?.fields.batch_number ? "has-error" : ""}`}>
                <label htmlFor="bat-number">
                  Batch Number <span className="req">*</span>
                </label>
                <input
                  id="bat-number"
                  value={batchNumber}
                  onChange={(e) => setBatchNumber(e.target.value)}
                  placeholder="BATCH-2026-002"
                  required
                />
                {feedback?.fields.batch_number && (
                  <span className="field-error">{feedback.fields.batch_number}</span>
                )}
              </div>
              <div className={`field ${feedback?.fields.mfg_date ? "has-error" : ""}`}>
                <label htmlFor="bat-mfg">
                  Manufacturing Date <span className="req">*</span>
                </label>
                <input
                  id="bat-mfg"
                  type="date"
                  value={mfgDate}
                  onChange={(e) => setMfgDate(e.target.value)}
                  required
                />
              </div>
              <div className={`field ${feedback?.fields.exp_date ? "has-error" : ""}`}>
                <label htmlFor="bat-exp">
                  Expiry Date <span className="req">*</span>
                </label>
                <input
                  id="bat-exp"
                  type="date"
                  value={expDate}
                  onChange={(e) => setExpDate(e.target.value)}
                  required
                />
                {feedback?.fields.exp_date && (
                  <span className="field-error">{feedback.fields.exp_date}</span>
                )}
              </div>
              <div className={`field ${feedback?.fields.total_units ? "has-error" : ""}`}>
                <label htmlFor="bat-units">
                  Total Batch Capacity (Units) <span className="req">*</span>
                </label>
                <input
                  id="bat-units"
                  type="number"
                  min={1}
                  max={10000000}
                  value={totalUnits}
                  onChange={(e) => setTotalUnits(e.target.value)}
                  required
                />
              </div>
            </div>
            <Button type="submit" variant="pri" disabled={creating}>
              {creating ? "Creating..." : "Create Batch"}
            </Button>
          </form>
        </Card>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="bat-flt-prod">Filter by Product</label>
              <select
                id="bat-flt-prod"
                value={filterProductId}
                onChange={(e) => {
                  const val = e.target.value;
                  setFilterProductId(val);
                  setSearchParams(val ? { product_id: val } : {});
                }}
              >
                <option value="">All Products</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.sku} — {p.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={batches}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadBatches(c)}
          emptyText="No production batches found."
        />
      </Card>

      {revokeTarget && (
        <ReasonModal
          title={`Revoke Batch "${revokeTarget.batch_number}"`}
          description="WARNING: Revoking this batch marks ALL QR units produced under it as REVOKED on customer verification and blocks future shipments and sales. This action cannot be undone."
          confirmLabel="Confirm Batch Recall"
          confirmVariant="danger"
          onCancel={() => setRevokeTarget(null)}
          onConfirm={confirmRevokeBatch}
        />
      )}

      {selectedQrBatch && (
        <div ref={qrPanelRef}>
          <BatchQrPanel
            batch={selectedQrBatch}
            product={productById.get(selectedQrBatch.product_id)}
            canManageQr={canCreate}
            onClose={() => setSelectedQrBatchId(null)}
            onBatchUpdated={loadBatches}
            onCompanySuspended={notifyCompanySuspended}
          />
        </div>
      )}
    </PortalLayout>
  );
}
