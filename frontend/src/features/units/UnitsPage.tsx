import { useCallback, useEffect, useState, type FormEvent } from "react";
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
import { UNIT_STATUS_TONE, UnitDetailCard } from "../../components/ui/UnitDetailCard";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { PageResponse, UnitDetailItem, UnitItem, UnitStatus } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function UnitsPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialBatchId = searchParams.get("batch_id") ?? "";

  const company = me?.active_company;
  const isManufacturer = company?.type === "MANUFACTURER";
  const canRevoke =
    isManufacturer && (company?.role === "COMPANY_ADMIN" || company?.role === "MANAGER");

  const [units, setUnits] = useState<UnitItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [filterBatchId, setFilterBatchId] = useState(initialBatchId);
  const [filterStatus, setFilterStatus] = useState<UnitStatus | "">("");

  const [lookupCode, setLookupCode] = useState("");
  const [lookingUp, setLookingUp] = useState(false);
  const [loadingUnitId, setLoadingUnitId] = useState<string | null>(null);
  const [selectedUnit, setSelectedUnit] = useState<UnitDetailItem | null>(null);
  const [revokeModalOpen, setRevokeModalOpen] = useState(false);

  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadUnits = useCallback(
    async (cursor?: string) => {
      setFeedback(null);
      const params = new URLSearchParams({ limit: "25" });
      if (filterBatchId.trim()) params.set("batch_id", filterBatchId.trim());
      if (filterStatus) params.set("status", filterStatus);
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<UnitItem>>(
          `/api/v1/units?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setUnits((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      }
    },
    [filterBatchId, filterStatus, notifyCompanySuspended],
  );

  useEffect(() => {
    void loadUnits();
  }, [loadUnits]);

  useEffect(() => {
    if (!selectedUnit) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape" && !revokeModalOpen) {
        setSelectedUnit(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedUnit, revokeModalOpen]);

  async function openUnitDetail(unitId: string) {
    setFeedback(null);
    setLoadingUnitId(unitId);
    try {
      const detail = await apiRequest<UnitDetailItem>(`/api/v1/units/${unitId}`, {
        onCompanySuspended: notifyCompanySuspended,
      });
      setSelectedUnit(detail);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLoadingUnitId(null);
    }
  }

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
      await openUnitDetail(unit.id);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLookingUp(false);
    }
  }

  async function confirmRevokeUnit(reason: string) {
    if (!selectedUnit) return;
    const updated = await apiRequest<UnitItem>(`/api/v1/units/${selectedUnit.id}/revoke`, {
      method: "POST",
      body: { reason },
      onCompanySuspended: notifyCompanySuspended,
    });
    setUnits((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
    await openUnitDetail(updated.id);
    setSuccessMsg(`Unit ${updated.id} has been revoked.`);
    setRevokeModalOpen(false);
  }

  const columns: TableColumn<UnitItem>[] = [
    {
      key: "id",
      header: "Unit ID",
      render: (row) => <span className="mono">{row.id}</span>,
    },
    {
      key: "status",
      header: "Effective Status",
      render: (row) => (
        <div className="row-actions">
          <Badge tone={UNIT_STATUS_TONE[row.effective_status]} dot>
            {row.effective_status}
          </Badge>
          {row.expired && <Badge tone="warn">EXPIRED</Badge>}
        </div>
      ),
    },
    {
      key: "batch",
      header: "Batch ID",
      render: (row) => <span className="mono">{row.batch_id.slice(0, 8)}…</span>,
    },
    {
      key: "kv",
      header: "Key",
      render: (row) => <span className="mono">v{row.key_version}</span>,
    },
    {
      key: "created",
      header: "Created",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "actions",
      header: "Inspect",
      render: (row) => (
        <Button
          variant="line"
          size="sm"
          disabled={loadingUnitId === row.id}
          onClick={() => void openUnitDetail(row.id)}
        >
          {loadingUnitId === row.id ? "Loading..." : "View History"}
        </Button>
      ),
    },
  ];

  return (
    <PortalLayout
      title={isManufacturer ? "Serialized Units" : "Held Units"}
      crumb={`${company ? TIER_LABELS[company.type] : ""} / Units`}
    >
      <div className="page-head">
        <div>
          <h1>{isManufacturer ? "Serialized QR Units" : "Currently Held Units"}</h1>
          <p>
            {isManufacturer
              ? "Inspect unit status, verify scanned QR payloads, trace lifecycle events, or revoke damaged/recalled units. Printable QR PDFs live under Batches → QR Labels (raw tokens are never stored in the database)."
              : "Inspect units currently in your company's active custody and verify scanned QR payloads."}
          </p>
        </div>
        {isManufacturer && (
          <Link
            to={
              filterBatchId.trim()
                ? `/manufacturer/batches?qr_batch=${encodeURIComponent(filterBatchId.trim())}`
                : "/manufacturer/batches"
            }
            className="btn btn-line"
          >
            Open Batch QR Labels
          </Link>
        )}
      </div>

      {feedback && (
        <Callout title="Unit Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Saved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      <Card className="mb-16">
        <h3>Lookup Unit by Scanned QR Code</h3>
        <form onSubmit={handleLookup}>
          <div className="filter-bar" style={{ marginBottom: 0 }}>
            <div className="field" style={{ flex: 1, minWidth: 260 }}>
              <label htmlFor="unit-qr-lookup">
                QR Verify URL or Compact Payload <span className="req">*</span>
              </label>
              <input
                id="unit-qr-lookup"
                value={lookupCode}
                onChange={(e) => setLookupCode(e.target.value)}
                placeholder="https://verify.productensure.com/v/1.token.sig or 1.token.sig"
                required
              />
            </div>
            <Button type="submit" variant="pri" disabled={lookingUp}>
              {lookingUp ? "Checking..." : "Verify & Inspect"}
            </Button>
          </div>
        </form>
      </Card>

      {selectedUnit && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Unit Inspection Details"
          style={{ zIndex: 55 }}
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedUnit(null);
          }}
        >
          <div style={{ width: "100%", maxWidth: 760, maxHeight: "88vh", overflowY: "auto" }}>
            <UnitDetailCard
              unit={selectedUnit}
              canRevoke={canRevoke}
              onRevoke={() => setRevokeModalOpen(true)}
              onClose={() => setSelectedUnit(null)}
            />
          </div>
        </div>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="unit-flt-batch">Batch ID (UUID)</label>
              <input
                id="unit-flt-batch"
                value={filterBatchId}
                onChange={(e) => {
                  const val = e.target.value;
                  setFilterBatchId(val);
                  setSearchParams(val.trim() ? { batch_id: val.trim() } : {});
                }}
                placeholder="Filter by batch UUID..."
              />
            </div>
            <div className="field">
              <label htmlFor="unit-flt-status">Effective Status</label>
              <select
                id="unit-flt-status"
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value as UnitStatus | "")}
              >
                <option value="">All Statuses</option>
                <option value="MANUFACTURED">MANUFACTURED</option>
                <option value="IN_TRANSIT">IN_TRANSIT</option>
                <option value="IN_CUSTODY">IN_CUSTODY</option>
                <option value="AT_RETAILER">AT_RETAILER</option>
                <option value="SOLD">SOLD</option>
                <option value="MISSING">MISSING</option>
                <option value="REVOKED">REVOKED</option>
              </select>
            </div>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={units}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadUnits(c)}
          emptyText="No units visible for the active filter."
        />
      </Card>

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
