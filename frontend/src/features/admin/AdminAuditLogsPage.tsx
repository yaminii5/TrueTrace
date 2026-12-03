import { useCallback, useEffect, useState } from "react";
import { Badge, Callout, Card, DataTable, type TableColumn } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type { AuditLogItem, PageResponse } from "../../lib/types";
import { AdminLayout } from "./AdminLayout";

export function AdminAuditLogsPage() {
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [entityType, setEntityType] = useState("");
  const [companyId, setCompanyId] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadLogs = useCallback(
    async (cursor?: string) => {
      setErrorMsg(null);
      const params = new URLSearchParams({ limit: "30" });
      if (entityType.trim()) params.set("entity_type", entityType.trim());
      if (companyId.trim()) params.set("company_id", companyId.trim());
      if (cursor) params.set("cursor", cursor);

      try {
        const res = await apiRequest<PageResponse<AuditLogItem>>(
          `/api/v1/admin/audit-logs?${params.toString()}`,
        );
        setLogs((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      }
    },
    [companyId, entityType],
  );

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const columns: TableColumn<AuditLogItem>[] = [
    {
      key: "ts",
      header: "Timestamp",
      render: (row) => <span className="mono">{formatUtcTimestamp(row.created_at)}</span>,
    },
    {
      key: "action",
      header: "Action",
      render: (row) => <Badge tone="info">{row.action}</Badge>,
    },
    {
      key: "entity",
      header: "Entity",
      render: (row) => (
        <div>
          <strong>{row.entity_type}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.entity_id ?? "—"}
          </div>
        </div>
      ),
    },
    {
      key: "actor",
      header: "Actor",
      render: (row) => (
        <div>
          <span>{row.actor_type}</span>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.actor_user_id ?? "—"}
          </div>
        </div>
      ),
    },
    {
      key: "reason",
      header: "Reason",
      render: (row) => row.reason ?? "—",
    },
  ];

  return (
    <AdminLayout title="Audit Logs" crumb="Admin / Audit Logs">
      <div className="page-head">
        <div>
          <h1>Immutable Audit Logs</h1>
          <p>Append-only governance ledger tracking platform reads, writes, and overrides.</p>
        </div>
      </div>

      {errorMsg && (
        <Callout title="Failed to Load Audit Logs" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="audit-entity">Entity Type</label>
              <input
                id="audit-entity"
                value={entityType}
                onChange={(e) => setEntityType(e.target.value)}
                placeholder="e.g. company, partner_brand_link"
              />
            </div>
            <div className="field">
              <label htmlFor="audit-company">Company ID (UUID)</label>
              <input
                id="audit-company"
                value={companyId}
                onChange={(e) => setCompanyId(e.target.value)}
                placeholder="Filter by company UUID..."
              />
            </div>
          </div>
        </div>

        <DataTable
          columns={columns}
          rows={logs}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadLogs(c)}
          emptyText="No audit records found."
        />
      </Card>
    </AdminLayout>
  );
}
