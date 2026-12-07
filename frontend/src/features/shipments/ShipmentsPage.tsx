import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  ReasonModal,
  type BadgeTone,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  PageResponse,
  ShipmentDetailRecord,
  ShipmentItemRow,
  ShipmentRecord,
  ShipmentRejectionItem,
  ShipmentStatus,
} from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";
import { DispatchPanel } from "./DispatchPanel";

const SHIPMENT_STATUS_TONE: Record<ShipmentStatus, BadgeTone> = {
  DISPATCHED: "info",
  RECEIVED: "ok",
  RECEIVED_WITH_DISCREPANCY: "warn",
  CANCELLED: "neutral",
};

const SHIPMENT_ITEM_TONE: Record<ShipmentItemRow["status"], BadgeTone> = {
  PENDING: "info",
  ACCEPTED: "ok",
  MISSING: "bad",
};

export function ShipmentsPage({
  defaultShowDispatch = false,
}: {
  defaultShowDispatch?: boolean;
}) {
  const { me, notifyCompanySuspended } = useAuth();
  const company = me?.active_company;
  const companyType = company?.type ?? "DISTRIBUTOR";
  const role = company?.role;

  const isManufacturer = companyType === "MANUFACTURER";
  const isRetailer = companyType === "RETAILER";
  const canDispatch = !isRetailer && (role === "COMPANY_ADMIN" || role === "MANAGER" || role === "STAFF");
  const canCancel = !isRetailer && (role === "COMPANY_ADMIN" || role === "MANAGER");
  const canResolveLost = isManufacturer && (role === "COMPANY_ADMIN" || role === "MANAGER");
  const acceptBaseRoute = isRetailer ? "/retailer/accept" : "/custody/accept";

  const [showDispatch, setShowDispatch] = useState(defaultShowDispatch && canDispatch);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [directionFilter, setDirectionFilter] = useState<string>(
    isManufacturer ? "outgoing" : isRetailer ? "incoming" : "",
  );

  const [shipments, setShipments] = useState<ShipmentRecord[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [selectedDetail, setSelectedDetail] = useState<ShipmentDetailRecord | null>(null);
  const [rejections, setRejections] = useState<ShipmentRejectionItem[]>([]);
  const [loadingDetailId, setLoadingDetailId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [resolvingUnitId, setResolvingUnitId] = useState<string | null>(null);

  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [brandBlockedMsg, setBrandBlockedMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadShipments = useCallback(
    async (cursor?: string) => {
      setLoading(true);
      setFeedback(null);
      try {
        const params = new URLSearchParams({ limit: "25" });
        if (statusFilter) params.set("status", statusFilter);
        if (directionFilter) params.set("direction", directionFilter);
        if (cursor) params.set("cursor", cursor);

        const res = await apiRequest<PageResponse<ShipmentRecord>>(
          `/api/v1/shipments?${params.toString()}`,
          {
            onCompanySuspended: notifyCompanySuspended,
            onBrandLinkBlocked: (err) => setBrandBlockedMsg(err.message),
          },
        );
        if (cursor) {
          setShipments((prev) => [...prev, ...res.items]);
        } else {
          setShipments(res.items);
        }
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      } finally {
        setLoading(false);
      }
    },
    [directionFilter, notifyCompanySuspended, statusFilter],
  );

  useEffect(() => {
    void loadShipments();
  }, [loadShipments]);

  useEffect(() => {
    if (!selectedDetail) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape" && !resolvingUnitId) {
        setSelectedDetail(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedDetail, resolvingUnitId]);

  async function openDetails(shipmentId: string) {
    setLoadingDetailId(shipmentId);
    setFeedback(null);
    try {
      const [detailRes, rejRes] = await Promise.all([
        apiRequest<ShipmentDetailRecord>(`/api/v1/shipments/${shipmentId}`, {
          onCompanySuspended: notifyCompanySuspended,
        }),
        apiRequest<PageResponse<ShipmentRejectionItem>>(
          `/api/v1/shipments/${shipmentId}/rejections?limit=50`,
          {
            onCompanySuspended: notifyCompanySuspended,
          },
        ),
      ]);
      setSelectedDetail(detailRes);
      setRejections(rejRes.items);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setLoadingDetailId(null);
    }
  }

  async function handleCancelShipment(shipmentId: string) {
    setCancellingId(shipmentId);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const updated = await apiRequest<ShipmentRecord>(`/api/v1/shipments/${shipmentId}/cancel`, {
        method: "POST",
        onCompanySuspended: notifyCompanySuspended,
        onBrandLinkBlocked: (err) => setBrandBlockedMsg(err.message),
      });
      setShipments((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      if (selectedDetail?.id === updated.id) {
        setSelectedDetail((prev) => (prev ? { ...prev, ...updated } : null));
      }
      setSuccessMsg(`Shipment ${updated.id} cancelled and custody restored to sender.`);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setCancellingId(null);
    }
  }

  async function handleConfirmResolveLost(reason: string) {
    if (!selectedDetail || !resolvingUnitId) return;
    const res = await apiRequest<{ qr_unit_id: string; unit_status: string }>(
      `/api/v1/shipments/${selectedDetail.id}/items/${resolvingUnitId}/resolve-lost`,
      {
        method: "POST",
        body: { reason },
        onCompanySuspended: notifyCompanySuspended,
      },
    );
    setSuccessMsg(`Unit ${res.qr_unit_id} resolved as LOST and revoked.`);
    setResolvingUnitId(null);
    await openDetails(selectedDetail.id);
    await loadShipments();
  }

  const columns: TableColumn<ShipmentRecord>[] = [
    {
      key: "id",
      header: "Shipment",
      render: (row) => (
        <div>
          <div className="mono">{row.id.slice(0, 8)}…</div>
          <div className="muted" style={{ fontSize: 12 }}>
            Brand: {row.brand.name}
          </div>
        </div>
      ),
    },
    {
      key: "route",
      header: "Route",
      render: (row) => (
        <div>
          <div>
            <strong>{row.sender.name}</strong> ({TIER_LABELS[row.sender.type]})
          </div>
          <div className="muted" style={{ fontSize: 12 }}>
            to <strong>{row.receiver.name}</strong> ({TIER_LABELS[row.receiver.type]})
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <Badge tone={SHIPMENT_STATUS_TONE[row.status]} dot>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "qty",
      header: "Units",
      render: (row) => (
        <div className="row-actions">
          <span>
            {row.accepted_qty}/{row.expected_qty}
          </span>
          {row.missing_qty > 0 && <Badge tone="bad">{row.missing_qty} missing</Badge>}
        </div>
      ),
    },
    {
      key: "dispatched",
      header: "Dispatched",
      render: (row) => formatUtcTimestamp(row.dispatched_at),
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) => {
        const isReceiver = row.receiver.id === company?.id;
        const isSender = row.sender.id === company?.id;
        return (
          <div className="row-actions">
            <Button
              variant="line"
              size="sm"
              disabled={loadingDetailId === row.id}
              onClick={() => void openDetails(row.id)}
            >
              {loadingDetailId === row.id ? "Loading..." : "Details"}
            </Button>
            {row.status === "DISPATCHED" && isReceiver && (
              <Link to={`${acceptBaseRoute}/${row.id}`} className="btn btn-pri btn-sm">
                Accept Delivery
              </Link>
            )}
            {row.status === "DISPATCHED" && isSender && canCancel && (
              <Button
                variant="danger"
                size="sm"
                disabled={cancellingId === row.id}
                onClick={() => void handleCancelShipment(row.id)}
              >
                {cancellingId === row.id ? "Cancelling..." : "Cancel"}
              </Button>
            )}
          </div>
        );
      },
    },
  ];

  const pageTitle = defaultShowDispatch ? "Dispatch & Shipments" : "Supply Chain Shipments";

  return (
    <PortalLayout
      title={pageTitle}
      crumb={`${TIER_LABELS[companyType]} / ${defaultShowDispatch ? "Dispatch" : "Shipments"}`}
    >
      <div className="page-head">
        <div>
          <h1>{pageTitle}</h1>
          <p>
            Track incoming and outgoing custody transfers, inspect scan rejections, and resolve
            discrepancy units.
          </p>
        </div>
        {canDispatch && (
          <Button
            variant={showDispatch ? "line" : "pri"}
            onClick={() => setShowDispatch((prev) => !prev)}
          >
            {showDispatch ? "Hide Dispatch Form" : "+ Dispatch Shipment"}
          </Button>
        )}
      </div>

      {brandBlockedMsg && (
        <Callout title="Brand Relationship Suspended" tone="warn">
          <p>{brandBlockedMsg}</p>
        </Callout>
      )}
      {feedback && (
        <Callout title="Shipments Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Shipment Updated" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      {showDispatch && canDispatch && (
        <DispatchPanel
          companyType={companyType}
          onCompanySuspended={notifyCompanySuspended}
          onClose={() => setShowDispatch(false)}
          onDispatched={async (created) => {
            setSuccessMsg(
              `Dispatched shipment ${created.id} with ${created.expected_qty} unit(s) to ${created.receiver.name}.`,
            );
            setShowDispatch(false);
            await loadShipments();
          }}
        />
      )}

      <Card className="mb-20">
        <div className="form-grid" style={{ alignItems: "end" }}>
          {!isManufacturer && !isRetailer && (
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="ship-dir-filter">Direction</label>
              <select
                id="ship-dir-filter"
                value={directionFilter}
                onChange={(e) => setDirectionFilter(e.target.value)}
              >
                <option value="">All Directions</option>
                <option value="incoming">Incoming</option>
                <option value="outgoing">Outgoing</option>
              </select>
            </div>
          )}
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="ship-status-filter">Shipment Status</label>
            <select
              id="ship-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              <option value="DISPATCHED">DISPATCHED</option>
              <option value="RECEIVED">RECEIVED</option>
              <option value="RECEIVED_WITH_DISCREPANCY">RECEIVED_WITH_DISCREPANCY</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
          </div>
          <div className="row-actions">
            <Button variant="line" onClick={() => void loadShipments()} disabled={loading}>
              {loading ? "Loading..." : "Refresh"}
            </Button>
          </div>
        </div>
      </Card>

      <Card flush>
        <DataTable
          columns={columns}
          rows={shipments}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(cursor) => void loadShipments(cursor)}
          emptyText="No shipments match the selected filters."
        />
      </Card>

      {selectedDetail && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Shipment Details"
          style={{ zIndex: 55 }}
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedDetail(null);
          }}
        >
          <div className="modal-card" style={{ maxWidth: 820, maxHeight: "90vh", overflowY: "auto" }}>
            <div className="flex-between" style={{ marginBottom: 12 }}>
              <div>
                <h3>Shipment Details</h3>
                <div className="mono muted" style={{ fontSize: 12 }}>
                  {selectedDetail.id}
                </div>
              </div>
              <div className="row-actions">
                <Badge tone={SHIPMENT_STATUS_TONE[selectedDetail.status]} dot>
                  {selectedDetail.status}
                </Badge>
                <Button variant="line" size="sm" onClick={() => setSelectedDetail(null)}>
                  Close
                </Button>
              </div>
            </div>

            <div className="form-grid" style={{ marginBottom: 16 }}>
              <div>
                <div className="muted" style={{ fontSize: 12 }}>
                  Sender
                </div>
                <div>
                  <strong>{selectedDetail.sender.name}</strong> ({TIER_LABELS[selectedDetail.sender.type]})
                </div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 12 }}>
                  Receiver
                </div>
                <div>
                  <strong>{selectedDetail.receiver.name}</strong> ({TIER_LABELS[selectedDetail.receiver.type]})
                </div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 12 }}>
                  Brand & Quantities
                </div>
                <div>
                  {selectedDetail.brand.name} — Accepted {selectedDetail.accepted_qty}/
                  {selectedDetail.expected_qty}
                  {selectedDetail.missing_qty > 0 ? `, Missing ${selectedDetail.missing_qty}` : ""}
                </div>
              </div>
            </div>

            {selectedDetail.status === "DISPATCHED" &&
              selectedDetail.receiver.id === company?.id && (
                <div className="mb-20">
                  <Link
                    to={`${acceptBaseRoute}/${selectedDetail.id}`}
                    className="btn btn-pri"
                  >
                    Open Scanner Accept Page
                  </Link>
                </div>
              )}

            <h4 style={{ marginBottom: 8 }}>Shipment Items ({selectedDetail.items.length})</h4>
            <DataTable
              columns={[
                {
                  key: "unit",
                  header: "Unit ID",
                  render: (item) => <span className="mono">{item.qr_unit_id}</span>,
                },
                {
                  key: "status",
                  header: "Item Status",
                  render: (item) => (
                    <Badge tone={SHIPMENT_ITEM_TONE[item.status]} dot>
                      {item.status}
                    </Badge>
                  ),
                },
                {
                  key: "resolution",
                  header: "Resolution",
                  render: (item) => item.resolution ?? "—",
                },
                {
                  key: "resolve",
                  header: "Action",
                  render: (item) =>
                    item.status === "MISSING" &&
                    !item.resolution &&
                    canResolveLost &&
                    selectedDetail.brand.id === company?.id ? (
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={() => setResolvingUnitId(item.qr_unit_id)}
                      >
                        Resolve Lost
                      </Button>
                    ) : (
                      "—"
                    ),
                },
              ]}
              rows={selectedDetail.items}
              rowKey={(item) => item.qr_unit_id}
              emptyText="No units in shipment."
            />

            <h4 style={{ marginTop: 20, marginBottom: 8 }}>
              Delivery Scan Rejections ({rejections.length})
            </h4>
            <DataTable
              columns={[
                {
                  key: "reason",
                  header: "Rejection Reason",
                  render: (rej) => <Badge tone="warn">{rej.reason}</Badge>,
                },
                {
                  key: "unit",
                  header: "Unit ID",
                  render: (rej) => (
                    <span className="mono">{rej.qr_unit_id ?? "Masked (brand-only)"}</span>
                  ),
                },
                {
                  key: "time",
                  header: "Logged At",
                  render: (rej) => formatUtcTimestamp(rej.created_at),
                },
              ]}
              rows={rejections}
              rowKey={(rej) => rej.id}
              emptyText="No rejected scans recorded on this shipment."
            />
          </div>
        </div>
      )}

      {resolvingUnitId && selectedDetail && (
        <ReasonModal
          title="Resolve Missing Unit as Lost"
          description={`Confirm permanently revoking missing unit ${resolvingUnitId} from shipment ${selectedDetail.id}.`}
          confirmLabel="Confirm Resolve Lost"
          confirmVariant="danger"
          placeholder="e.g. Carrier loss confirmed after warehouse audit"
          onCancel={() => setResolvingUnitId(null)}
          onConfirm={handleConfirmResolveLost}
        />
      )}
    </PortalLayout>
  );
}
