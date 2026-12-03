import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  DevInviteBanner,
  ReasonModal,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type { AdminStaffItem, PageResponse, PlatformRole, UserStatus } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { AdminLayout } from "./AdminLayout";

type PendingStaffEdit = {
  staff: AdminStaffItem;
  nextRole?: PlatformRole;
  nextStatus?: UserStatus;
} | null;

export function AdminStaffPage() {
  const { me } = useAuth();
  const [staffList, setStaffList] = useState<AdminStaffItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [devInviteUrl, setDevInviteUrl] = useState<string | null>(null);

  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [platformRole, setPlatformRole] = useState<PlatformRole>("PLATFORM_OPS");
  const [reason, setReason] = useState("");
  const [creating, setCreating] = useState(false);

  const [pendingEdit, setPendingEdit] = useState<PendingStaffEdit>(null);

  const loadStaff = useCallback(async (cursor?: string) => {
    setErrorMsg(null);
    const params = new URLSearchParams({ limit: "25" });
    if (cursor) params.set("cursor", cursor);
    try {
      const res = await apiRequest<PageResponse<AdminStaffItem>>(
        `/api/v1/admin/staff?${params.toString()}`,
      );
      setStaffList((prev) => (cursor ? [...prev, ...res.items] : res.items));
      setNextCursor(res.next_cursor);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    }
  }, []);

  useEffect(() => {
    void loadStaff();
  }, [loadStaff]);

  async function handleInviteStaff(ev: FormEvent) {
    ev.preventDefault();
    setCreating(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const created = await apiRequest<AdminStaffItem>("/api/v1/admin/staff", {
        method: "POST",
        body: {
          email: email.trim(),
          phone: phone.trim() || null,
          platform_role: platformRole,
          reason: reason.trim(),
        },
      });
      setSuccessMsg(`Invited / promoted ${created.email} as ${created.platform_role}.`);
      setDevInviteUrl(created.dev_invite_url ?? null);
      setEmail("");
      setPhone("");
      setReason("");
      await loadStaff();
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setCreating(false);
    }
  }

  async function confirmStaffPatch(auditReason: string) {
    if (!pendingEdit) return;
    const updated = await apiRequest<AdminStaffItem>(
      `/api/v1/admin/staff/${pendingEdit.staff.id}`,
      {
        method: "PATCH",
        body: {
          ...(pendingEdit.nextRole ? { platform_role: pendingEdit.nextRole } : {}),
          ...(pendingEdit.nextStatus ? { status: pendingEdit.nextStatus } : {}),
          reason: auditReason,
        },
      },
    );
    setStaffList((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
    setSuccessMsg(`Updated staff user ${updated.email ?? updated.id}.`);
    setPendingEdit(null);
  }

  const columns: TableColumn<AdminStaffItem>[] = [
    {
      key: "contact",
      header: "Staff Member",
      render: (row) => (
        <div>
          <strong>{row.email ?? "—"}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.phone ?? row.id}
          </div>
        </div>
      ),
    },
    {
      key: "role",
      header: "Platform Role",
      render: (row) => (
        <select
          aria-label={`Role for ${row.email ?? row.id}`}
          value={row.platform_role}
          disabled={row.id === me?.user.id}
          onChange={(e) =>
            setPendingEdit({
              staff: row,
              nextRole: e.target.value as PlatformRole,
            })
          }
        >
          <option value="SUPER_ADMIN">SUPER_ADMIN</option>
          <option value="PLATFORM_OPS">PLATFORM_OPS</option>
          <option value="FRAUD_ANALYST">FRAUD_ANALYST</option>
          <option value="SUPPORT">SUPPORT</option>
          <option value="NONE">NONE</option>
        </select>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <Badge tone={row.status === "ACTIVE" ? "ok" : row.status === "INVITED" ? "warn" : "bad"}>
          {row.status}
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
      render: (row) =>
        row.id === me?.user.id ? (
          <span className="muted">Current operator</span>
        ) : row.status === "SUSPENDED" ? (
          <Button
            variant="pri"
            size="sm"
            onClick={() => setPendingEdit({ staff: row, nextStatus: "ACTIVE" })}
          >
            Activate
          </Button>
        ) : (
          <Button
            variant="danger"
            size="sm"
            onClick={() => setPendingEdit({ staff: row, nextStatus: "SUSPENDED" })}
          >
            Suspend
          </Button>
        ),
    },
  ];

  return (
    <AdminLayout title="Platform Staff" crumb="Admin / Platform Staff">
      <div className="page-head">
        <div>
          <h1>Internal Platform Staff</h1>
          <p>SUPER_ADMIN only governance for internal operators, analysts, and support.</p>
        </div>
      </div>

      {errorMsg && (
        <Callout title="Staff Governance Error" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Saved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}
      <DevInviteBanner
        inviteUrl={devInviteUrl}
        label="Dev Mode Staff Invite Link"
        onDismiss={() => setDevInviteUrl(null)}
      />

      <Card>
        <h3>Invite or Promote Platform Staff</h3>
        <form onSubmit={handleInviteStaff}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="staff-email">
                Work Email <span className="req">*</span>
              </label>
              <input
                id="staff-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="ops.member@productensure.local"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="staff-role">
                Platform Role <span className="req">*</span>
              </label>
              <select
                id="staff-role"
                value={platformRole}
                onChange={(e) => setPlatformRole(e.target.value as PlatformRole)}
              >
                <option value="PLATFORM_OPS">PLATFORM_OPS</option>
                <option value="FRAUD_ANALYST">FRAUD_ANALYST</option>
                <option value="SUPPORT">SUPPORT</option>
                <option value="SUPER_ADMIN">SUPER_ADMIN</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="staff-phone">Mobile Phone (Optional E.164)</label>
              <input
                id="staff-phone"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+919820001122"
              />
            </div>
            <div className="field">
              <label htmlFor="staff-reason">
                Audit Reason <span className="req">*</span>
              </label>
              <input
                id="staff-reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Approved security/ops appointment"
                required
              />
            </div>
          </div>
          <Button type="submit" variant="pri" disabled={creating}>
            {creating ? "Submitting..." : "Invite / Promote Staff"}
          </Button>
        </form>
      </Card>

      <Card flush className="mt-16">
        <DataTable
          columns={columns}
          rows={staffList}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadStaff(c)}
          emptyText="No internal staff accounts found."
        />
      </Card>

      {pendingEdit && (
        <ReasonModal
          title={`Update ${pendingEdit.staff.email ?? pendingEdit.staff.id}`}
          description="Platform role and suspension updates take effect immediately and record an immutable audit trail entry."
          confirmLabel="Apply Change"
          confirmVariant={pendingEdit.nextStatus === "SUSPENDED" ? "danger" : "pri"}
          onCancel={() => setPendingEdit(null)}
          onConfirm={confirmStaffPatch}
        />
      )}
    </AdminLayout>
  );
}
