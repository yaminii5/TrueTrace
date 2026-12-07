import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Callout, Card, DataTable, KPICard, type TableColumn } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import {
  ALERT_STATUS_TONES,
  ALERT_TYPE_LABELS,
  CONFIDENCE_TONES,
  SCAN_RESULT_TONES,
  SEVERITY_TONES,
  shortHash,
} from "../../lib/fraudDisplay";
import type { BrandAlertItem, BrandScanEventItem, PageResponse } from "../../lib/types";
import { PortalLayout } from "../portal/PortalLayout";

export function ManufacturerAlertsPage() {
  const [alerts, setAlerts] = useState<BrandAlertItem[]>([]);
  const [alertsCursor, setAlertsCursor] = useState<string | null>(null);
  const [loadingAlerts, setLoadingAlerts] = useState(true);

  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");

  const [scans, setScans] = useState<BrandScanEventItem[]>([]);
  const [scansCursor, setScansCursor] = useState<string | null>(null);
  const [loadingScans, setLoadingScans] = useState(true);

  const [unitFilter, setUnitFilter] = useState("");
  const [fromFilter, setFromFilter] = useState("");
  const [toFilter, setToFilter] = useState("");

  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAlerts = useCallback(
    async (cursor?: string) => {
      setErrorMsg(null);
      if (!cursor) setLoadingAlerts(true);
      const params = new URLSearchParams({ limit: "25" });
      if (statusFilter) params.set("status", statusFilter);
      if (typeFilter) params.set("alert_type", typeFilter);
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<BrandAlertItem>>(
          `/api/v1/alerts?${params.toString()}`,
        );
        setAlerts((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setAlertsCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      } finally {
        setLoadingAlerts(false);
      }
    },
    [statusFilter, typeFilter],
  );

  const loadScans = useCallback(
    async (cursor?: string, explicitUnitId?: string) => {
      setErrorMsg(null);
      if (!cursor) setLoadingScans(true);
      const params = new URLSearchParams({ limit: "25" });
      const activeUnit = explicitUnitId ?? unitFilter;
      if (activeUnit.trim()) params.set("qr_unit_id", activeUnit.trim());
      if (fromFilter.trim()) params.set("from", new Date(fromFilter).toISOString());
      if (toFilter.trim()) params.set("to", new Date(toFilter).toISOString());
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<BrandScanEventItem>>(
          `/api/v1/scan-events?${params.toString()}`,
        );
        setScans((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setScansCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      } finally {
        setLoadingScans(false);
      }
    },
    [unitFilter, fromFilter, toFilter],
  );

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  useEffect(() => {
    void loadScans();
  }, [loadScans]);

  const openAlertsCount = alerts.filter((a) => a.status !== "RESOLVED").length;
  const highAlertsCount = alerts.filter((a) => a.severity === "HIGH").length;

  const alertColumns: TableColumn<BrandAlertItem>[] = [
    {
      key: "type",
      header: "Alert Signal",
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
      key: "status",
      header: "Investigation Status",
      render: (row) => (
        <Badge tone={ALERT_STATUS_TONES[row.status]} dot>
          {row.status}
        </Badge>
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
      key: "detected",
      header: "Detected / Resolved",
      render: (row) => (
        <div style={{ fontSize: 12 }}>
          <div>{formatUtcTimestamp(row.detected_at)}</div>
          {row.resolved_at && (
            <div className="muted">Resolved: {formatUtcTimestamp(row.resolved_at)}</div>
          )}
        </div>
      ),
    },
    {
      key: "action",
      header: "Scan Activity",
      render: (row) =>
        row.qr_unit_id ? (
          <Button
            variant="line"
            size="sm"
            onClick={() => {
              setUnitFilter(row.qr_unit_id ?? "");
              void loadScans(undefined, row.qr_unit_id ?? "");
            }}
          >
            View Unit Scans
          </Button>
        ) : (
          "—"
        ),
    },
  ];

  const scanColumns: TableColumn<BrandScanEventItem>[] = [
    {
      key: "ts",
      header: "Timestamp",
      render: (row) => <span style={{ fontSize: 12 }}>{formatUtcTimestamp(row.created_at)}</span>,
    },
    {
      key: "result",
      header: "Verification Result",
      render: (row) => <Badge tone={SCAN_RESULT_TONES[row.scan_result]}>{row.scan_result}</Badge>,
    },
    {
      key: "counted",
      header: "Counted",
      render: (row) => (
        <Badge tone={row.counted ? "ok" : "neutral"}>
          {row.counted ? "Counted" : "Filtered"}
        </Badge>
      ),
    },
    {
      key: "region",
      header: "Coarse Region",
      render: (row) => <span>{row.region_code ?? "Masked / Unknown"}</span>,
    },
  ];

  return (
    <PortalLayout title="Fraud Alerts" crumb="Manufacturer / Fraud Alerts">
      <div className="page-head">
        <div>
          <h1>Brand Fraud Alerts & Verification Activity</h1>
          <p>
            Read-only fraud signal status and sanitized regional scan visibility for your serialized
            units.
          </p>
        </div>
      </div>

      <Callout title="Privacy-Preserved Brand Visibility">
        <p>
          Internal investigation notes, dispositions, device hashes, IP prefixes, and exclusion
          classifications are managed by platform analysts and withheld to protect consumer privacy.
        </p>
      </Callout>

      {errorMsg && (
        <Callout title="Error Loading Fraud Data" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Open Brand Alerts (Loaded)" value={openAlertsCount} accent="gold" />
        <KPICard label="High Severity Signals" value={highAlertsCount} accent="red" />
        <KPICard label="Sanitized Scans Loaded" value={scans.length} accent="blue" />
      </div>

      <Card flush>
        <div className="card-head">
          <h3>Fraud Alerts</h3>
        </div>
        <div className="card-body">
          <div className="filters">
            <div className="field">
              <label htmlFor="brand-alert-status">Status</label>
              <select
                id="brand-alert-status"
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
              <label htmlFor="brand-alert-type">Alert Type</label>
              <select
                id="brand-alert-type"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
              >
                <option value="">All Types</option>
                <option value="MULTI_DEVICE">MULTI_DEVICE</option>
                <option value="IMPOSSIBLE_TRAVEL">IMPOSSIBLE_TRAVEL</option>
                <option value="SCANNED_MISSING_UNIT">SCANNED_MISSING_UNIT</option>
                <option value="SCANNED_PRE_RETAIL_UNIT">SCANNED_PRE_RETAIL_UNIT</option>
              </select>
            </div>
          </div>
        </div>
        <DataTable
          columns={alertColumns}
          rows={alerts}
          rowKey={(r) => r.id}
          nextCursor={alertsCursor}
          onLoadMore={(c) => void loadAlerts(c)}
          emptyText={loadingAlerts ? "Loading brand alerts..." : "No fraud alerts raised for your brand."}
        />
      </Card>

      <Card flush>
        <div className="card-head">
          <h3>Sanitized Public Scan Events</h3>
        </div>
        <div className="card-body">
          <div className="filters">
            <div className="field">
              <label htmlFor="brand-scan-unit">QR Unit UUID</label>
              <input
                id="brand-scan-unit"
                value={unitFilter}
                onChange={(e) => setUnitFilter(e.target.value)}
                placeholder="Optional QR unit UUID"
              />
            </div>
            <div className="field">
              <label htmlFor="brand-scan-from">From (UTC/Local)</label>
              <input
                id="brand-scan-from"
                type="datetime-local"
                value={fromFilter}
                onChange={(e) => setFromFilter(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="brand-scan-to">To (UTC/Local)</label>
              <input
                id="brand-scan-to"
                type="datetime-local"
                value={toFilter}
                onChange={(e) => setToFilter(e.target.value)}
              />
            </div>
            <Button
              variant="line"
              size="sm"
              onClick={() => {
                setUnitFilter("");
                setFromFilter("");
                setToFilter("");
              }}
            >
              Clear Filters
            </Button>
          </div>
        </div>
        <DataTable
          columns={scanColumns}
          rows={scans}
          rowKey={(r) => `${r.created_at}-${r.scan_result}-${r.region_code ?? "na"}`}
          nextCursor={scansCursor}
          onLoadMore={(c) => void loadScans(c)}
          emptyText={loadingScans ? "Loading scan events..." : "No scan events match these filters."}
        />
      </Card>
    </PortalLayout>
  );
}
