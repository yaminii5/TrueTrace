import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Callout, Card, DataTable, KPICard, type TableColumn } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import {
  ALERT_STATUS_TONES,
  ALERT_TYPE_LABELS,
  CONFIDENCE_TONES,
  SEVERITY_TONES,
  canManageFraudRole,
  shortHash,
} from "../../lib/fraudDisplay";
import type { AdminAlertItem, PageResponse } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { AdminLayout } from "./AdminLayout";

export function AdminAlertsPage() {
  const { me } = useAuth();
  const canManageFraud = canManageFraudRole(me?.user.platform_role);

  const [items, setItems] = useState<AdminAlertItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [companyIdFilter, setCompanyIdFilter] = useState("");

  const loadAlerts = useCallback(
    async (cursor?: string) => {
      setErrorMsg(null);
      if (!cursor) setLoading(true);
      const params = new URLSearchParams({ limit: "25" });
      if (statusFilter) params.set("status", statusFilter);
      if (typeFilter) params.set("alert_type", typeFilter);
      if (severityFilter) params.set("severity", severityFilter);
      if (companyIdFilter.trim()) params.set("company_id", companyIdFilter.trim());
      if (cursor) params.set("cursor", cursor);

      try {
        const res = await apiRequest<PageResponse<AdminAlertItem>>(
          `/api/v1/admin/alerts?${params.toString()}`,
        );
        setItems((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      } finally {
        setLoading(false);
      }
    },
    [statusFilter, typeFilter, severityFilter, companyIdFilter],
  );

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  const detectedCount = items.filter((a) => a.status === "DETECTED").length;
  const investigatingCount = items.filter((a) => a.status === "INVESTIGATING").length;
  const highSeverityOpen = items.filter(
    (a) => a.status !== "RESOLVED" && a.severity === "HIGH",
  ).length;

  const columns: TableColumn<AdminAlertItem>[] = [
    {
      key: "alert",
      header: "Alert & Severity",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{ALERT_TYPE_LABELS[row.alert_type]}</div>
          <div className="row-actions" style={{ marginTop: 4 }}>
            <Badge tone={SEVERITY_TONES[row.severity]}>{row.severity}</Badge>
            <Badge tone={CONFIDENCE_TONES[row.confidence]}>{row.confidence} conf</Badge>
          </div>
        </div>
      ),
    },
    {
      key: "brand",
      header: "Brand",
      render: (row) => (
        <div>
          <div style={{ fontWeight: 500 }}>{row.company_name}</div>
          <div className="muted mono" style={{ fontSize: 11 }}>
            {shortHash(row.company_id)}
          </div>
        </div>
      ),
    },
    {
      key: "target",
      header: "Unit / Shipment",
      render: (row) => (
        <span className="mono" style={{ fontSize: 12 }}>
          {row.qr_unit_id
            ? `Unit ${shortHash(row.qr_unit_id)}`
            : row.shipment_id
              ? `Ship ${shortHash(row.shipment_id)}`
              : "—"}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <div>
          <Badge tone={ALERT_STATUS_TONES[row.status]} dot>
            {row.status}
          </Badge>
          {row.disposition && (
            <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>
              {row.disposition}
            </div>
          )}
        </div>
      ),
    },
    {
      key: "detected",
      header: "Detected",
      render: (row) => <span style={{ fontSize: 12 }}>{formatUtcTimestamp(row.detected_at)}</span>,
    },
    {
      key: "action",
      header: "Action",
      render: (row) => (
        <Link to={`/admin/alerts/${row.id}`} className="btn btn-sm btn-line">
          {canManageFraud ? "Investigate" : "Inspect"}
        </Link>
      ),
    },
  ];

  return (
    <AdminLayout title="Fraud Investigation Queue" crumb="Admin / Fraud Alerts">
      <div className="page-head">
        <div>
          <h1>Fraud Alerts & Investigation Queue</h1>
          <p>
            Automated multi-device cloning, impossible travel, missing, and pre-retail scan signals
            across brands.
          </p>
        </div>
        {canManageFraud && (
          <Link to="/admin/device-blocklist" className="btn btn-line">
            Device Blocklist
          </Link>
        )}
      </div>

      {!canManageFraud && (
        <Callout title="Read-Only Investigation Queue" tone="warn">
          <p>
            Signed in as <strong>{me?.user.platform_role}</strong>. You may inspect alerts, while
            device/IP scan telemetry and dispositions require Fraud Analyst or Super Admin access.
          </p>
        </Callout>
      )}

      {errorMsg && (
        <Callout title="Failed to load alerts" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Detected (Loaded)" value={loading ? "…" : detectedCount} accent="gold" />
        <KPICard
          label="Investigating (Loaded)"
          value={loading ? "…" : investigatingCount}
          accent="blue"
        />
        <KPICard label="Open High Severity" value={loading ? "…" : highSeverityOpen} accent="red" />
      </div>

      <Card flush>
        <div className="card-body">
          <div className="filters">
            <div className="field">
              <label htmlFor="alert-status-filter">Status</label>
              <select
                id="alert-status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">All Statuses</option>
                <option value="DETECTED">DETECTED</option>
                <option value="INVESTIGATING">INVESTIGATING</option>
                <option value="RESOLVED">RESOLVED</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="alert-type-filter">Alert Type</label>
              <select
                id="alert-type-filter"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
              >
                <option value="">All Alert Types</option>
                <option value="MULTI_DEVICE">MULTI_DEVICE</option>
                <option value="IMPOSSIBLE_TRAVEL">IMPOSSIBLE_TRAVEL</option>
                <option value="SCANNED_MISSING_UNIT">SCANNED_MISSING_UNIT</option>
                <option value="SCANNED_PRE_RETAIL_UNIT">SCANNED_PRE_RETAIL_UNIT</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="alert-severity-filter">Severity</label>
              <select
                id="alert-severity-filter"
                value={severityFilter}
                onChange={(e) => setSeverityFilter(e.target.value)}
              >
                <option value="">All Severities</option>
                <option value="HIGH">HIGH</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="LOW">LOW</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="alert-company-filter">Company ID</label>
              <input
                id="alert-company-filter"
                value={companyIdFilter}
                onChange={(e) => setCompanyIdFilter(e.target.value)}
                placeholder="Optional brand UUID"
              />
            </div>
            <Button variant="line" size="sm" onClick={() => void loadAlerts()}>
              Refresh
            </Button>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={items}
          rowKey={(r) => r.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadAlerts(c)}
          emptyText={loading ? "Loading alerts..." : "No fraud alerts match these filters."}
        />
      </Card>
    </AdminLayout>
  );
}
