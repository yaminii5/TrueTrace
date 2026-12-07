import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  KPICard,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  InventoryItem,
  InventorySummaryItem,
  PageResponse,
} from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function InventoryPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const company = me?.active_company;
  const companyType = company?.type ?? "DISTRIBUTOR";

  const [brandIdFilter, setBrandIdFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"ACTIVE" | "INACTIVE" | "">("ACTIVE");

  const [summaryRows, setSummaryRows] = useState<InventorySummaryItem[]>([]);
  const [summaryNextCursor, setSummaryNextCursor] = useState<string | null>(null);
  const [unitRows, setUnitRows] = useState<InventoryItem[]>([]);
  const [unitNextCursor, setUnitNextCursor] = useState<string | null>(null);

  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [brandBlockedMsg, setBrandBlockedMsg] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setFeedback(null);
    try {
      const sumParams = new URLSearchParams({ limit: "50" });
      const unitParams = new URLSearchParams({ limit: "25" });
      if (brandIdFilter.trim()) {
        sumParams.set("brand_id", brandIdFilter.trim());
        unitParams.set("brand_id", brandIdFilter.trim());
      }
      if (statusFilter) {
        unitParams.set("status", statusFilter);
      }

      const [sumRes, unitRes] = await Promise.all([
        apiRequest<PageResponse<InventorySummaryItem>>(
          `/api/v1/inventory/summary?${sumParams.toString()}`,
          {
            onCompanySuspended: notifyCompanySuspended,
            onBrandLinkBlocked: (err) => setBrandBlockedMsg(err.message),
          },
        ),
        apiRequest<PageResponse<InventoryItem>>(`/api/v1/inventory?${unitParams.toString()}`, {
          onCompanySuspended: notifyCompanySuspended,
          onBrandLinkBlocked: (err) => setBrandBlockedMsg(err.message),
        }),
      ]);

      setSummaryRows(sumRes.items);
      setSummaryNextCursor(sumRes.next_cursor);
      setUnitRows(unitRes.items);
      setUnitNextCursor(unitRes.next_cursor);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLoading(false);
    }
  }, [brandIdFilter, notifyCompanySuspended, statusFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function loadMoreSummary(cursor: string) {
    try {
      const params = new URLSearchParams({ limit: "50", cursor });
      if (brandIdFilter.trim()) params.set("brand_id", brandIdFilter.trim());
      const res = await apiRequest<PageResponse<InventorySummaryItem>>(
        `/api/v1/inventory/summary?${params.toString()}`,
        { onCompanySuspended: notifyCompanySuspended },
      );
      setSummaryRows((prev) => [...prev, ...res.items]);
      setSummaryNextCursor(res.next_cursor);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  async function loadMoreUnits(cursor: string) {
    try {
      const params = new URLSearchParams({ limit: "25", cursor });
      if (brandIdFilter.trim()) params.set("brand_id", brandIdFilter.trim());
      if (statusFilter) params.set("status", statusFilter);
      const res = await apiRequest<PageResponse<InventoryItem>>(
        `/api/v1/inventory?${params.toString()}`,
        { onCompanySuspended: notifyCompanySuspended },
      );
      setUnitRows((prev) => [...prev, ...res.items]);
      setUnitNextCursor(res.next_cursor);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  function handleFilterSubmit(ev: FormEvent) {
    ev.preventDefault();
    void loadAll();
  }

  const totalAvailable = summaryRows.reduce((acc, r) => acc + r.available_qty, 0);
  const totalReserved = summaryRows.reduce((acc, r) => acc + r.reserved_qty, 0);

  const summaryColumns: TableColumn<InventorySummaryItem>[] = [
    {
      key: "product",
      header: "Product & Brand",
      render: (row) => (
        <div>
          <strong>{row.product_name}</strong>
          <div className="muted" style={{ fontSize: 12 }}>
            {row.brand_name} — <span className="mono">{row.product_sku}</span>
            {row.pack_size ? ` (${row.pack_size})` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "batch",
      header: "Batch",
      render: (row) => (
        <div>
          <div>{row.batch_number}</div>
          <div className="mono muted" style={{ fontSize: 12 }}>
            {row.batch_id.slice(0, 8)}…
          </div>
        </div>
      ),
    },
    {
      key: "exp",
      header: "Expiry Date (FEFO)",
      render: (row) => <span className="mono">{row.exp_date}</span>,
    },
    {
      key: "avail",
      header: "Available",
      render: (row) => <Badge tone={row.available_qty > 0 ? "ok" : "neutral"}>{row.available_qty}</Badge>,
    },
    {
      key: "reserved",
      header: "Reserved (In Transit)",
      render: (row) => (
        <Badge tone={row.reserved_qty > 0 ? "info" : "neutral"}>{row.reserved_qty}</Badge>
      ),
    },
    {
      key: "total",
      header: "Total",
      render: (row) => <strong>{row.total_qty}</strong>,
    },
  ];

  const unitColumns: TableColumn<InventoryItem>[] = [
    {
      key: "unit",
      header: "Unit ID",
      render: (row) => <span className="mono">{row.qr_unit_id}</span>,
    },
    {
      key: "product",
      header: "Product",
      render: (row) => (
        <div>
          <strong>{row.product.name}</strong>
          <div className="muted" style={{ fontSize: 12 }}>
            {row.brand.name} — <span className="mono">{row.product.sku}</span>
          </div>
        </div>
      ),
    },
    {
      key: "batch",
      header: "Batch & Expiry",
      render: (row) => (
        <div>
          <div>{row.batch.batch_number}</div>
          <div className="mono muted" style={{ fontSize: 12 }}>
            Exp {row.batch.exp_date}
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Custody Status",
      render: (row) => (
        <Badge tone={row.status === "ACTIVE" ? "ok" : "neutral"} dot>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "acquired",
      header: "Updated",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
  ];

  return (
    <PortalLayout title="Held Inventory" crumb={`${TIER_LABELS[companyType]} / Inventory`}>
      <div className="page-head">
        <div>
          <h1>Custody Inventory (FEFO)</h1>
          <p>
            Batch-level stock ordered by earliest expiration date first (FEFO) plus serialized unit
            custody ledger.
          </p>
        </div>
      </div>

      {brandBlockedMsg && (
        <Callout title="Brand Access Restricted" tone="warn">
          <p>{brandBlockedMsg}</p>
        </Callout>
      )}
      {feedback && (
        <Callout title="Inventory Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Available Units" value={totalAvailable} accent="green" />
        <KPICard label="Reserved (In Transit)" value={totalReserved} accent="blue" />
        <KPICard label="Active Batches" value={summaryRows.length} accent="gold" />
      </div>

      <Card className="mb-20">
        <form className="form-grid" style={{ alignItems: "end" }} onSubmit={handleFilterSubmit}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="inv-brand-filter">Brand ID (UUID)</label>
            <input
              id="inv-brand-filter"
              value={brandIdFilter}
              onChange={(e) => setBrandIdFilter(e.target.value)}
              placeholder="Optional brand UUID..."
            />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="inv-status-filter">Serialized Unit Status</label>
            <select
              id="inv-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "ACTIVE" | "INACTIVE" | "")}
            >
              <option value="ACTIVE">ACTIVE</option>
              <option value="INACTIVE">INACTIVE</option>
              <option value="">All Statuses</option>
            </select>
          </div>
          <div className="row-actions">
            <Button type="submit" disabled={loading}>
              {loading ? "Loading..." : "Apply Filters"}
            </Button>
          </div>
        </form>
      </Card>

      <Card flush className="mb-20">
        <div className="card-body">
          <h3>FEFO Batch Summary (Earliest Expiry First)</h3>
          <p className="muted" style={{ fontSize: 12 }}>
            Ordered by exp_date ASC. Reserved counts units currently dispatched downstream awaiting
            acceptance.
          </p>
        </div>
        <DataTable
          columns={summaryColumns}
          rows={summaryRows}
          rowKey={(row) => row.batch_id}
          nextCursor={summaryNextCursor}
          onLoadMore={(cursor) => void loadMoreSummary(cursor)}
          emptyText="No batch inventory currently held."
        />
      </Card>

      <Card flush>
        <div className="card-body">
          <h3>Serialized Inventory Ledger</h3>
        </div>
        <DataTable
          columns={unitColumns}
          rows={unitRows}
          rowKey={(row) => row.id}
          nextCursor={unitNextCursor}
          onLoadMore={(cursor) => void loadMoreUnits(cursor)}
          emptyText="No inventory units match the selected filters."
        />
      </Card>
    </PortalLayout>
  );
}
