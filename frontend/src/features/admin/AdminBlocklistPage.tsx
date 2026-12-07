import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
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
import { shortHash } from "../../lib/fraudDisplay";
import type { DeviceBlocklistItem, PageResponse } from "../../lib/types";
import { AdminLayout } from "./AdminLayout";

export function AdminBlocklistPage() {
  const [items, setItems] = useState<DeviceBlocklistItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [unblockTarget, setUnblockTarget] = useState<DeviceBlocklistItem | null>(null);

  const loadBlocklist = useCallback(async (cursor?: string) => {
    setErrorMsg(null);
    if (!cursor) setLoading(true);
    const params = new URLSearchParams({ limit: "25" });
    if (cursor) params.set("cursor", cursor);
    try {
      const res = await apiRequest<PageResponse<DeviceBlocklistItem>>(
        `/api/v1/admin/device-blocklist?${params.toString()}`,
      );
      setItems((prev) => (cursor ? [...prev, ...res.items] : res.items));
      setNextCursor(res.next_cursor);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBlocklist();
  }, [loadBlocklist]);

  async function confirmUnblock(reason: string) {
    if (!unblockTarget) return;
    await apiRequest<void>(
      `/api/v1/admin/device-blocklist/${encodeURIComponent(unblockTarget.device_id_hash)}/unblock`,
      {
        method: "POST",
        body: { reason },
      },
    );
    setSuccessMsg(`Removed device ${shortHash(unblockTarget.device_id_hash)} from blocklist.`);
    setUnblockTarget(null);
    await loadBlocklist();
  }

  const columns: TableColumn<DeviceBlocklistItem>[] = [
    {
      key: "hash",
      header: "Device ID Hash",
      render: (row) => (
        <code title={row.device_id_hash} style={{ fontSize: 12 }}>
          {shortHash(row.device_id_hash)}
        </code>
      ),
    },
    {
      key: "alert",
      header: "Source Alert",
      render: (row) => (
        <Link to={`/admin/alerts/${row.alert_id}`} className="mono" style={{ fontSize: 12 }}>
          {shortHash(row.alert_id)}
        </Link>
      ),
    },
    {
      key: "reason",
      header: "Block Reason",
      render: (row) => <span>{row.reason}</span>,
    },
    {
      key: "created",
      header: "Blocked At",
      render: (row) => <span style={{ fontSize: 12 }}>{formatUtcTimestamp(row.created_at)}</span>,
    },
    {
      key: "action",
      header: "Action",
      render: (row) => (
        <Button variant="danger" size="sm" onClick={() => setUnblockTarget(row)}>
          Unblock
        </Button>
      ),
    },
  ];

  return (
    <AdminLayout title="Device Blocklist" crumb="Admin / Fraud Alerts / Blocklist">
      <div className="page-head">
        <div>
          <h1>Synthetic / Attack Device Blocklist</h1>
          <p>
            Devices blocked under ATTACK_MANUFACTURED dispositions are excluded from future fraud
            rule aggregation.
          </p>
        </div>
        <Link to="/admin/alerts" className="btn btn-line">
          ← Fraud Alerts
        </Link>
      </div>

      {errorMsg && (
        <Callout title="Blocklist Error" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Device Unblocked" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      <Card flush>
        <DataTable
          columns={columns}
          rows={items}
          rowKey={(r) => r.device_id_hash}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadBlocklist(c)}
          emptyText={loading ? "Loading blocklist..." : "No device hashes are currently blocked."}
        />
      </Card>

      {unblockTarget && (
        <ReasonModal
          title="Unblock Device Fingerprint"
          description={`Allow ${shortHash(unblockTarget.device_id_hash)} to contribute counted fraud rule events again?`}
          confirmLabel="Confirm Unblock"
          confirmVariant="danger"
          onCancel={() => setUnblockTarget(null)}
          onConfirm={confirmUnblock}
        />
      )}
    </AdminLayout>
  );
}
