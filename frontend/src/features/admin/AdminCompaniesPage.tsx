import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  DevInviteBanner,
  LocationFields,
  ReasonModal,
  UnitDetailCard,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp, type CompanyType } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  AdminCompanyItem,
  CompanyRole,
  CompanyStatus,
  PageResponse,
  UnitDetailItem,
} from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { AdminLayout } from "./AdminLayout";

type StatusAction = { company: AdminCompanyItem; target: "SUSPENDED" | "ACTIVE" } | null;

export function AdminCompaniesPage() {
  const { me } = useAuth();
  const canMutate =
    me?.user.platform_role === "SUPER_ADMIN" || me?.user.platform_role === "PLATFORM_OPS";

  const [items, setItems] = useState<AdminCompanyItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [filterType, setFilterType] = useState<string>("");
  const [filterStatus, setFilterStatus] = useState<string>("");
  const [searchQ, setSearchQ] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState("");
  const [newType, setNewType] = useState<CompanyType>("MANUFACTURER");
  const [newCity, setNewCity] = useState("");
  const [newState, setNewState] = useState("");
  const [newCountry, setNewCountry] = useState("");
  const [newGstin, setNewGstin] = useState("");
  const [newAdminEmail, setNewAdminEmail] = useState("");
  const [newAdminPhone, setNewAdminPhone] = useState("");
  const [newReason, setNewReason] = useState("");
  const [createFeedback, setCreateFeedback] = useState<FormFeedback | null>(null);
  const [creating, setCreating] = useState(false);

  const [inviteTargetCompany, setInviteTargetCompany] = useState<AdminCompanyItem | null>(null);
  const [memberEmail, setMemberEmail] = useState("");
  const [memberRole, setMemberRole] = useState<CompanyRole>("COMPANY_ADMIN");
  const [memberReason, setMemberReason] = useState("");
  const [invitingMember, setInvitingMember] = useState(false);

  const [devInviteUrl, setDevInviteUrl] = useState<string | null>(null);

  const [showClearRejected, setShowClearRejected] = useState(false);
  const [clearBrandId, setClearBrandId] = useState("");
  const [clearPartnerId, setClearPartnerId] = useState("");
  const [clearReason, setClearReason] = useState("");
  const [clearing, setClearing] = useState(false);

  const [showResolveFound, setShowResolveFound] = useState(false);
  const [rfCompanyId, setRfCompanyId] = useState("");
  const [rfShipmentId, setRfShipmentId] = useState("");
  const [rfUnitId, setRfUnitId] = useState("");
  const [rfReason, setRfReason] = useState("");
  const [resolvingFound, setResolvingFound] = useState(false);

  const [statusModal, setStatusModal] = useState<StatusAction>(null);

  const [inspectCompany, setInspectCompany] = useState<AdminCompanyItem | null>(null);
  const [inspectUnitId, setInspectUnitId] = useState("");
  const [inspectedUnit, setInspectedUnit] = useState<UnitDetailItem | null>(null);
  const [inspectingUnit, setInspectingUnit] = useState(false);
  const [unitRevokeOpen, setUnitRevokeOpen] = useState(false);

  const loadCompanies = useCallback(
    async (cursor?: string) => {
      setErrorMsg(null);
      const params = new URLSearchParams({ limit: "20" });
      if (filterType) params.set("type", filterType);
      if (filterStatus) params.set("status", filterStatus);
      if (searchQ.trim()) params.set("q", searchQ.trim());
      if (cursor) params.set("cursor", cursor);

      try {
        const res = await apiRequest<PageResponse<AdminCompanyItem>>(
          `/api/v1/admin/companies?${params.toString()}`,
        );
        setItems((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setErrorMsg(extractProblemFeedback(err).banner);
      }
    },
    [filterStatus, filterType, searchQ],
  );

  useEffect(() => {
    void loadCompanies();
  }, [loadCompanies]);

  async function handleCreateCompany(ev: FormEvent) {
    ev.preventDefault();
    setCreating(true);
    setCreateFeedback(null);
    setSuccessMsg(null);
    try {
      const created = await apiRequest<AdminCompanyItem>("/api/v1/admin/companies", {
        method: "POST",
        body: {
          name: newName.trim(),
          type: newType,
          city: newCity.trim() || null,
          state: newState.trim() || null,
          country: newCountry.trim() || null,
          gstin: newGstin.trim() ? newGstin.trim().toUpperCase() : null,
          admin_email: newAdminEmail.trim() || null,
          admin_phone: newAdminPhone.trim() || null,
          reason: newReason.trim(),
        },
      });
      setSuccessMsg(`Created company "${created.name}" (${TIER_LABELS[created.type]}).`);
      setDevInviteUrl(created.dev_invite_url ?? null);
      setNewName("");
      setNewCity("");
      setNewState("");
      setNewCountry("");
      setNewGstin("");
      setNewAdminEmail("");
      setNewAdminPhone("");
      setNewReason("");
      setShowCreate(false);
      await loadCompanies();
    } catch (err) {
      setCreateFeedback(extractProblemFeedback(err));
    } finally {
      setCreating(false);
    }
  }

  async function handleInviteCompanyMember(ev: FormEvent) {
    ev.preventDefault();
    if (!inviteTargetCompany) return;
    setInvitingMember(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await apiRequest<{ email: string; role: CompanyRole; dev_invite_url?: string }>(
        `/api/v1/admin/companies/${inviteTargetCompany.id}/members`,
        {
          method: "POST",
          body: {
            email: memberEmail.trim(),
            role: memberRole,
            reason: memberReason.trim(),
          },
        },
      );
      setSuccessMsg(
        `Invited ${res.email} (${res.role}) to "${inviteTargetCompany.name}".`,
      );
      setDevInviteUrl(res.dev_invite_url ?? null);
      setInviteTargetCompany(null);
      setMemberEmail("");
      setMemberReason("");
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setInvitingMember(false);
    }
  }

  async function handleClearRejected(ev: FormEvent) {
    ev.preventDefault();
    setClearing(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await apiRequest(
        `/api/v1/admin/companies/${clearBrandId.trim()}/partners/${clearPartnerId.trim()}/clear-rejected`,
        {
          method: "POST",
          body: { reason: clearReason.trim() },
        },
      );
      setSuccessMsg("Cleared rejected partner brand link. The partner can be re-invited.");
      setClearPartnerId("");
      setClearReason("");
      setShowClearRejected(false);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setClearing(false);
    }
  }

  async function handleResolveFound(ev: FormEvent) {
    ev.preventDefault();
    setResolvingFound(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await apiRequest<{
        qr_unit_id: string;
        resolution: string;
        unit_status: string;
      }>(
        `/api/v1/admin/companies/${rfCompanyId.trim()}/shipments/${rfShipmentId.trim()}/items/${rfUnitId.trim()}/resolve-found`,
        {
          method: "POST",
          body: { reason: rfReason.trim() },
        },
      );
      setSuccessMsg(
        `Resolved missing unit ${res.qr_unit_id} as ${res.resolution} (${res.unit_status} at receiver).`,
      );
      setRfShipmentId("");
      setRfUnitId("");
      setRfReason("");
      setShowResolveFound(false);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setResolvingFound(false);
    }
  }

  async function confirmStatusChange(reason: string) {
    if (!statusModal) return;
    const action = statusModal.target === "SUSPENDED" ? "suspend" : "reactivate";
    const updated = await apiRequest<AdminCompanyItem>(
      `/api/v1/admin/companies/${statusModal.company.id}/${action}`,
      {
        method: "POST",
        body: { reason },
      },
    );
    setItems((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
    setSuccessMsg(
      `Company "${updated.name}" is now ${updated.status}.`,
    );
    setStatusModal(null);
  }

  async function handleInspectUnit(ev: FormEvent) {
    ev.preventDefault();
    if (!inspectCompany) return;
    setInspectingUnit(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const detail = await apiRequest<UnitDetailItem>(
        `/api/v1/admin/companies/${inspectCompany.id}/units/${inspectUnitId.trim()}`,
      );
      setInspectedUnit(detail);
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setInspectingUnit(false);
    }
  }

  async function confirmEmergencyUnitRevoke(reason: string) {
    if (!inspectCompany || !inspectedUnit) return;
    await apiRequest(
      `/api/v1/admin/companies/${inspectCompany.id}/units/${inspectedUnit.id}/revoke`,
      {
        method: "POST",
        body: { reason },
      },
    );
    const refreshed = await apiRequest<UnitDetailItem>(
      `/api/v1/admin/companies/${inspectCompany.id}/units/${inspectedUnit.id}`,
    );
    setInspectedUnit(refreshed);
    setSuccessMsg(`Emergency revoked unit ${refreshed.id}.`);
    setUnitRevokeOpen(false);
  }

  const columns: TableColumn<AdminCompanyItem>[] = [
    {
      key: "name",
      header: "Company",
      render: (row) => (
        <div>
          <strong>{row.name}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.id}
          </div>
        </div>
      ),
    },
    {
      key: "type",
      header: "Tier",
      render: (row) => <Badge tone="info">{TIER_LABELS[row.type]}</Badge>,
    },
    {
      key: "gstin",
      header: "GSTIN",
      render: (row) => <span className="mono">{row.gstin ?? "—"}</span>,
    },
    {
      key: "location",
      header: "Location",
      render: (row) => [row.city, row.state, row.country].filter(Boolean).join(", ") || "—",
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <Badge tone={row.status === "ACTIVE" ? "ok" : "bad"} dot>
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
      render: (row) => (
        <div className="row-actions">
          <Button
            variant="line"
            size="sm"
            onClick={() => {
              setInspectCompany(row);
              setInspectUnitId("");
              setInspectedUnit(null);
            }}
          >
            Inspect Unit
          </Button>
          {canMutate ? (
            <>
              <Button
                variant="line"
                size="sm"
                onClick={() => {
                  setInviteTargetCompany(row);
                  setMemberEmail("");
                  setMemberRole("COMPANY_ADMIN");
                  setMemberReason("");
                }}
              >
                Invite Member
              </Button>
              {row.status === "ACTIVE" ? (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={() => setStatusModal({ company: row, target: "SUSPENDED" })}
                >
                  Suspend
                </Button>
              ) : (
                <Button
                  variant="pri"
                  size="sm"
                  onClick={() => setStatusModal({ company: row, target: "ACTIVE" })}
                >
                  Reactivate
                </Button>
              )}
            </>
          ) : (
            <span className="muted">Read-only</span>
          )}
        </div>
      ),
    },
  ];

  return (
    <AdminLayout title="Companies" crumb="Admin / Companies">
      <div className="page-head">
        <div>
          <h1>Registered Companies</h1>
          <p>Global kill-switches revoke all company sessions and enforce 403 read-only protection.</p>
        </div>
        {canMutate && (
          <div className="row-actions">
            <Button variant="line" onClick={() => setShowResolveFound((v) => !v)}>
              {showResolveFound ? "Close Resolve Found" : "Resolve Missing Found"}
            </Button>
            <Button variant="line" onClick={() => setShowClearRejected((v) => !v)}>
              {showClearRejected ? "Close Override" : "Clear Rejected Link"}
            </Button>
            <Button variant="pri" onClick={() => setShowCreate((v) => !v)}>
              {showCreate ? "Close Form" : "+ Create Company"}
            </Button>
          </div>
        )}
      </div>

      {errorMsg && (
        <Callout title="Request Error" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Success" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}
      <DevInviteBanner
        inviteUrl={devInviteUrl}
        label="Dev Mode Invite Activation Link"
        onDismiss={() => setDevInviteUrl(null)}
      />

      {inspectCompany && (
        <Card className="mt-16 mb-16">
          <div className="flex-between" style={{ marginBottom: 12 }}>
            <h3>Inspect Unit for {inspectCompany.name}</h3>
            <Button
              variant="line"
              size="sm"
              onClick={() => {
                setInspectCompany(null);
                setInspectedUnit(null);
              }}
            >
              Close
            </Button>
          </div>
          <form onSubmit={handleInspectUnit}>
            <div className="filter-bar">
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor="adm-unit-id">
                  QR Unit UUID <span className="req">*</span>
                </label>
                <input
                  id="adm-unit-id"
                  value={inspectUnitId}
                  onChange={(e) => setInspectUnitId(e.target.value)}
                  placeholder="Enter serialized qr_unit_id..."
                  required
                />
              </div>
              <Button type="submit" variant="pri" disabled={inspectingUnit}>
                {inspectingUnit ? "Loading..." : "Lookup Unit"}
              </Button>
            </div>
          </form>
          {inspectedUnit && (
            <UnitDetailCard
              unit={inspectedUnit}
              canRevoke={canMutate}
              onRevoke={() => setUnitRevokeOpen(true)}
            />
          )}
        </Card>
      )}

      {inviteTargetCompany && canMutate && (
        <Card className="mt-16">
          <h3>Invite Member to {inviteTargetCompany.name}</h3>
          <form onSubmit={handleInviteCompanyMember}>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="adm-inv-email">
                  Member Email <span className="req">*</span>
                </label>
                <input
                  id="adm-inv-email"
                  type="email"
                  value={memberEmail}
                  onChange={(e) => setMemberEmail(e.target.value)}
                  placeholder="operator@company.example"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="adm-inv-role">
                  Role <span className="req">*</span>
                </label>
                <select
                  id="adm-inv-role"
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value as CompanyRole)}
                >
                  <option value="COMPANY_ADMIN">COMPANY_ADMIN</option>
                  <option value="MANAGER">MANAGER</option>
                  <option value="STAFF">STAFF</option>
                </select>
              </div>
              <div className="field full">
                <label htmlFor="adm-inv-reason">
                  Audit Reason <span className="req">*</span>
                </label>
                <input
                  id="adm-inv-reason"
                  value={memberReason}
                  onChange={(e) => setMemberReason(e.target.value)}
                  placeholder="Initial admin onboarding"
                  required
                />
              </div>
            </div>
            <div className="row-actions">
              <Button type="submit" variant="pri" disabled={invitingMember}>
                {invitingMember ? "Inviting..." : "Send Member Invite"}
              </Button>
              <Button variant="line" onClick={() => setInviteTargetCompany(null)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      {showCreate && canMutate && (
        <Card className="mt-16" >
          <h3>Create B2B Company &amp; Initial Admin</h3>
          {createFeedback && (
            <Callout title="Creation Failed" tone="bad">
              <p>{createFeedback.banner}</p>
            </Callout>
          )}
          <form onSubmit={handleCreateCompany}>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="co-name">
                  Company Name <span className="req">*</span>
                </label>
                <input
                  id="co-name"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Acme Pharma Pvt Ltd"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="co-type">
                  Supply Chain Tier <span className="req">*</span>
                </label>
                <select
                  id="co-type"
                  value={newType}
                  onChange={(e) => setNewType(e.target.value as CompanyType)}
                >
                  <option value="MANUFACTURER">Manufacturer</option>
                  <option value="DISTRIBUTOR">Distributor</option>
                  <option value="SUPPLIER">Supplier</option>
                  <option value="DEALER">Dealer</option>
                  <option value="RETAILER">Retailer</option>
                </select>
              </div>
              <LocationFields
                idPrefix="co"
                country={newCountry}
                state={newState}
                city={newCity}
                onCountryChange={setNewCountry}
                onStateChange={setNewState}
                onCityChange={setNewCity}
              />
              <div className="field">
                <label htmlFor="co-gstin">GSTIN</label>
                <input
                  id="co-gstin"
                  value={newGstin}
                  onChange={(e) => setNewGstin(e.target.value.toUpperCase())}
                  placeholder="27ABCDE1234F1Z5"
                />
              </div>
              <div className="field">
                <label htmlFor="co-admin-email">Initial Company Admin Email</label>
                <input
                  id="co-admin-email"
                  type="email"
                  value={newAdminEmail}
                  onChange={(e) => setNewAdminEmail(e.target.value)}
                  placeholder="admin@company.example"
                />
              </div>
              <div className="field">
                <label htmlFor="co-admin-phone">Initial Admin Phone (Optional E.164)</label>
                <input
                  id="co-admin-phone"
                  value={newAdminPhone}
                  onChange={(e) => setNewAdminPhone(e.target.value)}
                  placeholder="+919820001234"
                />
              </div>
              <div className="field">
                <label htmlFor="co-reason">
                  Audit Reason <span className="req">*</span>
                </label>
                <input
                  id="co-reason"
                  value={newReason}
                  onChange={(e) => setNewReason(e.target.value)}
                  placeholder="KYB verified manufacturer onboarding"
                  required
                />
              </div>
            </div>
            <Button type="submit" variant="pri" disabled={creating}>
              {creating ? "Creating..." : "Create Company"}
            </Button>
          </form>
        </Card>
      )}

      {showClearRejected && canMutate && (
        <Card className="mt-16">
          <h3>Clear Terminal Rejected Brand Link</h3>
          <p className="muted" style={{ marginBottom: 14 }}>
            Only Platform Operations or Super Admin can clear a terminally REJECTED link so the
            partner may be re-invited.
          </p>
          <form onSubmit={handleClearRejected}>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="clr-brand-id">
                  Brand Manufacturer ID <span className="req">*</span>
                </label>
                <input
                  id="clr-brand-id"
                  value={clearBrandId}
                  onChange={(e) => setClearBrandId(e.target.value)}
                  placeholder="UUID of Manufacturer"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="clr-partner-id">
                  Partner Company ID <span className="req">*</span>
                </label>
                <input
                  id="clr-partner-id"
                  value={clearPartnerId}
                  onChange={(e) => setClearPartnerId(e.target.value)}
                  placeholder="UUID of Partner Company"
                  required
                />
              </div>
              <div className="field full">
                <label htmlFor="clr-reason">
                  Audit Reason <span className="req">*</span>
                </label>
                <input
                  id="clr-reason"
                  value={clearReason}
                  onChange={(e) => setClearReason(e.target.value)}
                  placeholder="Compliance dispute resolved per ticket"
                  required
                />
              </div>
            </div>
            <Button type="submit" variant="gold" disabled={clearing}>
              {clearing ? "Clearing..." : "Clear Rejected Link"}
            </Button>
          </form>
        </Card>
      )}

      {showResolveFound && canMutate && (
        <Card className="mt-16">
          <h3>Resolve Missing Shipment Unit as Found</h3>
          <p className="muted" style={{ marginBottom: 14 }}>
            Platform Operations correction: moves a confirmed MISSING shipment unit back into the
            shipment receiver&apos;s active custody inventory (§9.9).
          </p>
          <form onSubmit={handleResolveFound}>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="rf-comp-id">
                  Party Company ID (Brand, Sender, or Receiver) <span className="req">*</span>
                </label>
                <input
                  id="rf-comp-id"
                  value={rfCompanyId}
                  onChange={(e) => setRfCompanyId(e.target.value)}
                  placeholder="UUID of company in shipment"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="rf-ship-id">
                  Shipment ID (UUID) <span className="req">*</span>
                </label>
                <input
                  id="rf-ship-id"
                  value={rfShipmentId}
                  onChange={(e) => setRfShipmentId(e.target.value)}
                  placeholder="UUID of shipment"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="rf-unit-id">
                  Missing QR Unit ID (UUID) <span className="req">*</span>
                </label>
                <input
                  id="rf-unit-id"
                  value={rfUnitId}
                  onChange={(e) => setRfUnitId(e.target.value)}
                  placeholder="UUID of missing qr_unit"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="rf-reason">
                  Audit Reason <span className="req">*</span>
                </label>
                <input
                  id="rf-reason"
                  value={rfReason}
                  onChange={(e) => setRfReason(e.target.value)}
                  placeholder="Carton located at receiver receiving bay"
                  required
                />
              </div>
            </div>
            <Button type="submit" variant="pri" disabled={resolvingFound}>
              {resolvingFound ? "Resolving..." : "Confirm Resolve Found"}
            </Button>
          </form>
        </Card>
      )}

      <Card flush className="mt-16">
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="flt-search">Search Name / GSTIN</label>
              <input
                id="flt-search"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Search..."
              />
            </div>
            <div className="field">
              <label htmlFor="flt-type">Tier</label>
              <select
                id="flt-type"
                value={filterType}
                onChange={(e) => setFilterType(e.target.value)}
              >
                <option value="">All Tiers</option>
                <option value="MANUFACTURER">Manufacturer</option>
                <option value="DISTRIBUTOR">Distributor</option>
                <option value="SUPPLIER">Supplier</option>
                <option value="DEALER">Dealer</option>
                <option value="RETAILER">Retailer</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="flt-status">Status</label>
              <select
                id="flt-status"
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value as CompanyStatus | "")}
              >
                <option value="">All Statuses</option>
                <option value="ACTIVE">ACTIVE</option>
                <option value="SUSPENDED">SUSPENDED</option>
              </select>
            </div>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadCompanies(c)}
          emptyText="No companies match the active filters."
        />
      </Card>

      {statusModal && (
        <ReasonModal
          title={
            statusModal.target === "SUSPENDED"
              ? `Suspend ${statusModal.company.name}`
              : `Reactivate ${statusModal.company.name}`
          }
          description={
            statusModal.target === "SUSPENDED"
              ? "Suspending this company revokes all active user refresh tokens immediately and locks write routes platform-wide."
              : "Reactivating restores full write access to authorized company users."
          }
          confirmLabel={
            statusModal.target === "SUSPENDED" ? "Confirm Global Suspend" : "Confirm Reactivate"
          }
          confirmVariant={statusModal.target === "SUSPENDED" ? "danger" : "pri"}
          onCancel={() => setStatusModal(null)}
          onConfirm={confirmStatusChange}
        />
      )}

      {unitRevokeOpen && inspectCompany && inspectedUnit && (
        <ReasonModal
          title={`Emergency Unit Revoke — ${inspectCompany.name}`}
          description="Immediately marks this unit REVOKED across verification and custody inventory."
          confirmLabel="Confirm Emergency Revoke"
          confirmVariant="danger"
          onCancel={() => setUnitRevokeOpen(false)}
          onConfirm={confirmEmergencyUnitRevoke}
        />
      )}
    </AdminLayout>
  );
}
