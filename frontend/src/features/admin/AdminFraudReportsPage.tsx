import { useCallback, useEffect, useState } from "react";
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
import { extractProblemFeedback } from "../../lib/formErrors";
import { REPORT_STATUS_TONES, canManageFraudRole, shortHash } from "../../lib/fraudDisplay";
import type { AdminFraudReportItem, PageResponse } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { AdminLayout } from "./AdminLayout";

export function AdminFraudReportsPage() {
  const { me } = useAuth();
  const canManageFraud = canManageFraudRole(me?.user.platform_role);

  const [items, setItems] = useState<AdminFraudReportItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("OPEN");
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [resolveTarget, setResolveTarget] = useState<AdminFraudReportItem | null>(null);

  const loadReports = useCallback(
    async (cursor?: string) => {
      setErrorMsg(null);
      if (!cursor) setLoading(true);
      const params = new URLSearchParams({ limit: "25" });
      if (statusFilter) params.set("status", statusFilter);
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<AdminFraudReportItem>>(
          `/api/v1/admin/fraud-reports?${params.toString()}`,
        );
        setItems((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      } finally {
        setLoading(false);
      }
    },
    [statusFilter],
  );

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  async function confirmResolve(reason: string) {
    if (!resolveTarget) return;
    await apiRequest<AdminFraudReportItem>(`/api/v1/admin/fraud-reports/${resolveTarget.id}`, {
      method: "PATCH",
      body: { status: "RESOLVED", reason },
    });
    setSuccessMsg(`Fraud report ${shortHash(resolveTarget.id)} marked RESOLVED.`);
    setResolveTarget(null);
    await loadReports();
  }

  const columns: TableColumn<AdminFraudReportItem>[] = [
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <Badge tone={REPORT_STATUS_TONES[row.status]} dot>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "unit",
      header: "Unit / Code Indicator",
      render: (row) => (
        <div>
          <div className="mono" style={{ fontSize: 12 }}>
            {row.qr_unit_id ? `Unit ${shortHash(row.qr_unit_id)}` : "Unmatched Code"}
          </div>
          <div style={{ marginTop: 4 }}>
            <Badge tone={row.reported_code_present ? "info" : "neutral"}>
              {row.reported_code_present ? "Code Hash Recorded" : "No Unknown Hash"}
            </Badge>
          </div>
        </div>
      ),
    },
    {
      key: "description",
      header: "Consumer Report Description",
      render: (row) => <div style={{ maxWidth: 420 }}>{row.description}</div>,
    },
    {
      key: "created",
      header: "Submitted At",
      render: (row) => <span style={{ fontSize: 12 }}>{formatUtcTimestamp(row.created_at)}</span>,
    },
    {
      key: "action",
      header: "Action",
      render: (row) =>
        canManageFraud && row.status === "OPEN" ? (
          <Button variant="pri" size="sm" onClick={() => setResolveTarget(row)}>
            Resolve
          </Button>
        ) : (
          <span className="muted" style={{ fontSize: 12 }}>
            {row.status === "RESOLVED" ? "Resolved" : "Read-only"}
          </span>
        ),
    },
  ];

  return (
    <AdminLayout title="Consumer Fraud Reports" crumb="Admin / Fraud Reports">
      <div className="page-head">
        <div>
          <h1>Consumer OTP Fraud Reports</h1>
          <p>
            Public incident reports verified via consumer OTP. Phone numbers and unknown code hashes
            are redacted from platform displays.
          </p>
        </div>
      </div>

      {errorMsg && (
        <Callout title="Failed to load reports" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Report Resolved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filters">
            <div className="field">
              <label htmlFor="report-status-filter">Status</label>
              <select
                id="report-status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">All Statuses</option>
                <option value="OPEN">OPEN</option>
                <option value="RESOLVED">RESOLVED</option>
              </select>
            </div>
            <Button variant="line" size="sm" onClick={() => void loadReports()}>
              Refresh
            </Button>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={items}
          rowKey={(r) => r.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadReports(c)}
          emptyText={loading ? "Loading fraud reports..." : "No consumer fraud reports found."}
        />
      </Card>

      {resolveTarget && (
        <ReasonModal
          title="Resolve Consumer Fraud Report"
          description={`Resolve report ${shortHash(resolveTarget.id)} after review or escalation.`}
          confirmLabel="Resolve Report"
          confirmVariant="pri"
          onCancel={() => setResolveTarget(null)}
          onConfirm={confirmResolve}
        />
      )}
    </AdminLayout>
  );
}
