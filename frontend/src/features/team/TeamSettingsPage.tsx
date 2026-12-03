import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  DevInviteBanner,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { CompanyRole, MemberItem, PageResponse } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function TeamSettingsPage() {
  const { me, notifyCompanySuspended } = useAuth();

  const [members, setMembers] = useState<MemberItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<CompanyRole>("MANAGER");
  const [inviting, setInviting] = useState(false);

  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [devInviteUrl, setDevInviteUrl] = useState<string | null>(null);

  const loadMembers = useCallback(
    async (cursor?: string) => {
      setFeedback(null);
      const params = new URLSearchParams({ limit: "25" });
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<MemberItem>>(
          `/api/v1/company/members?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setMembers((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      }
    },
    [notifyCompanySuspended],
  );

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  async function handleInvite(ev: FormEvent) {
    ev.preventDefault();
    setInviting(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const res = await apiRequest<{
        email: string;
        role: CompanyRole;
        dev_invite_url?: string | null;
      }>("/api/v1/company/members", {
        method: "POST",
        body: { email: inviteEmail.trim(), role: inviteRole },
        onCompanySuspended: notifyCompanySuspended,
      });
      setSuccessMsg(`Invitation dispatched for ${res.email} (${res.role}).`);
      setDevInviteUrl(res.dev_invite_url ?? null);
      setInviteEmail("");
      await loadMembers();
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setInviting(false);
    }
  }

  async function handleRoleChange(userId: string, role: CompanyRole) {
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const updated = await apiRequest<MemberItem>(`/api/v1/company/members/${userId}`, {
        method: "PATCH",
        body: { role },
        onCompanySuspended: notifyCompanySuspended,
      });
      setMembers((prev) => prev.map((m) => (m.user_id === userId ? updated : m)));
      setSuccessMsg(`Updated role to ${updated.role}.`);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  async function handleRemove(userId: string) {
    setFeedback(null);
    setSuccessMsg(null);
    try {
      await apiRequest<void>(`/api/v1/company/members/${userId}`, {
        method: "DELETE",
        onCompanySuspended: notifyCompanySuspended,
      });
      setMembers((prev) => prev.filter((m) => m.user_id !== userId));
      setSuccessMsg("Member removed from company.");
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  const columns: TableColumn<MemberItem>[] = [
    {
      key: "user",
      header: "Member",
      render: (row) => (
        <div>
          <strong>{row.email ?? row.phone ?? row.user_id}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.phone ?? row.user_id}
          </div>
        </div>
      ),
    },
    {
      key: "role",
      header: "Role",
      render: (row) => (
        <select
          aria-label={`Role for ${row.email ?? row.user_id}`}
          value={row.role}
          onChange={(e) => void handleRoleChange(row.user_id, e.target.value as CompanyRole)}
        >
          <option value="COMPANY_ADMIN">COMPANY_ADMIN</option>
          <option value="MANAGER">MANAGER</option>
          <option value="STAFF">STAFF</option>
        </select>
      ),
    },
    {
      key: "status",
      header: "Account Status",
      render: (row) => (
        <Badge tone={row.status === "ACTIVE" ? "ok" : row.status === "INVITED" ? "warn" : "bad"}>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "added",
      header: "Added",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) =>
        row.user_id === me?.user.id ? (
          <span className="muted">You (protected)</span>
        ) : (
          <Button variant="danger" size="sm" onClick={() => void handleRemove(row.user_id)}>
            Remove
          </Button>
        ),
    },
  ];

  return (
    <PortalLayout title="Team Settings" crumb="Organization / Team Settings">
      <div className="page-head">
        <div>
          <h1>Team Members &amp; Roles</h1>
          <p>
            Invite colleagues and manage COMPANY_ADMIN, MANAGER, or STAFF permissions. Last admin
            is strictly protected.
          </p>
        </div>
      </div>

      {feedback && (
        <Callout title="Action Failed" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Success" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}
      <DevInviteBanner
        inviteUrl={devInviteUrl}
        label="Dev Mode Team Member Activation Link"
        onDismiss={() => setDevInviteUrl(null)}
      />

      <Card>
        <h3>Invite Team Member</h3>
        <form onSubmit={handleInvite}>
          <div className="form-grid">
            <div className={`field ${feedback?.fields.email ? "has-error" : ""}`}>
              <label htmlFor="member-email">
                Work Email <span className="req">*</span>
              </label>
              <input
                id="member-email"
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="operator@company.example"
                required
              />
              {feedback?.fields.email && <span className="field-error">{feedback.fields.email}</span>}
            </div>
            <div className="field">
              <label htmlFor="member-role">
                Role <span className="req">*</span>
              </label>
              <select
                id="member-role"
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as CompanyRole)}
              >
                <option value="MANAGER">MANAGER</option>
                <option value="STAFF">STAFF</option>
                <option value="COMPANY_ADMIN">COMPANY_ADMIN</option>
              </select>
            </div>
          </div>
          <Button type="submit" variant="pri" disabled={inviting}>
            {inviting ? "Inviting..." : "Send Invite"}
          </Button>
        </form>
      </Card>

      <Card flush className="mt-16">
        <DataTable
          columns={columns}
          rows={members}
          rowKey={(row) => row.user_id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadMembers(c)}
          emptyText="No members found."
        />
      </Card>
    </PortalLayout>
  );
}
