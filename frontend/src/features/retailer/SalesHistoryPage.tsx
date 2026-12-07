import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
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
import { formatMoney, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { PageResponse, SaleRecord } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function SalesHistoryPage() {
  const { notifyCompanySuspended } = useAuth();

  const [fromInput, setFromInput] = useState("");
  const [toInput, setToInput] = useState("");
  const [appliedFrom, setAppliedFrom] = useState("");
  const [appliedTo, setAppliedTo] = useState("");

  const [rows, setRows] = useState<SaleRecord[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);

  const loadSales = useCallback(
    async (cursor?: string) => {
      setLoading(true);
      setFeedback(null);
      try {
        const params = new URLSearchParams({ limit: "25" });
        if (appliedFrom.trim()) params.set("from", appliedFrom.trim());
        if (appliedTo.trim()) params.set("to", appliedTo.trim());
        if (cursor) params.set("cursor", cursor);

        const res = await apiRequest<PageResponse<SaleRecord>>(
          `/api/v1/sales?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setRows((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      } finally {
        setLoading(false);
      }
    },
    [appliedFrom, appliedTo, notifyCompanySuspended],
  );

  useEffect(() => {
    void loadSales();
  }, [loadSales]);

  function handleApplyFilter(ev: FormEvent) {
    ev.preventDefault();
    setAppliedFrom(fromInput);
    setAppliedTo(toInput);
  }

  function handleClearFilter() {
    setFromInput("");
    setToInput("");
    setAppliedFrom("");
    setAppliedTo("");
  }

  const loadedValue = useMemo(() => {
    const total = rows.reduce((sum, r) => {
      const val = Number(r.product.mrp);
      return Number.isNaN(val) ? sum : sum + val;
    }, 0);
    return total.toFixed(2);
  }, [rows]);

  const columns: TableColumn<SaleRecord>[] = [
    {
      key: "sold_at",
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
      key: "brand",
      header: "Brand & Batch",
      render: (r) => (
        <div>
          <div style={{ fontSize: 12.5 }}>{r.brand.name}</div>
          <div className="muted mono" style={{ fontSize: 11.5 }}>
            {r.batch.batch_number} · Exp {r.batch.exp_date}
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
      key: "cashier",
      header: "Sold By",
      render: (r) => (
        <span className="muted" style={{ fontSize: 12 }}>
          {r.sold_by_email ?? `${r.sold_by.slice(0, 8)}…`}
        </span>
      ),
    },
    {
      key: "unit",
      header: "Unit & Status",
      render: (r) => (
        <div>
          <Badge tone="ok" dot>
            SOLD
          </Badge>
          <div className="muted mono" style={{ fontSize: 11, marginTop: 4 }}>
            {r.qr_unit_id.slice(0, 12)}…
          </div>
        </div>
      ),
    },
  ];

  return (
    <PortalLayout title="POS Sales History" crumb="Retailer / Sales History">
      <div className="page-head">
        <div>
          <h1>Retailer Sales History</h1>
          <p>Immutable point-of-sale checkout ledger ordered newest first (`sold_at DESC`).</p>
        </div>
        <div className="row-actions">
          <Link to="/retailer/pos" className="btn btn-pri">
            + POS Scan-to-Sell
          </Link>
          <Link to="/retailer/inventory" className="btn btn-line">
            Inventory (FEFO)
          </Link>
        </div>
      </div>

      {feedback && (
        <Callout title="Unable to Load Sales History" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Sales Loaded" value={rows.length} accent="green" />
        <KPICard label="Loaded Sales Value" value={formatMoney(loadedValue)} accent="gold" />
        <KPICard
          label="Latest Sale"
          value={rows[0] ? formatUtcTimestamp(rows[0].sold_at) : "—"}
          accent="blue"
        />
      </div>

      <Card flush>
        <div className="card-head">
          <h2>Sales Ledger</h2>
          <Button variant="line" size="sm" onClick={() => void loadSales()} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </Button>
        </div>
        <div className="card-body">
          <form className="form-grid" onSubmit={handleApplyFilter}>
            <div className="field">
              <label htmlFor="sales-from-date">From Date</label>
              <input
                id="sales-from-date"
                type="date"
                value={fromInput}
                onChange={(e) => setFromInput(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="sales-to-date">To Date</label>
              <input
                id="sales-to-date"
                type="date"
                value={toInput}
                onChange={(e) => setToInput(e.target.value)}
              />
            </div>
            <div className="field" style={{ alignSelf: "end" }}>
              <div className="row-actions">
                <Button type="submit" variant="pri" size="sm" disabled={loading}>
                  Apply Date Filter
                </Button>
                {(fromInput || toInput || appliedFrom || appliedTo) && (
                  <Button
                    type="button"
                    variant="line"
                    size="sm"
                    onClick={handleClearFilter}
                    disabled={loading}
                  >
                    Clear
                  </Button>
                )}
              </div>
            </div>
          </form>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          rowKey={(r) => r.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadSales(c)}
          emptyText="No POS sales found for the selected date range."
        />
      </Card>
    </PortalLayout>
  );
}
