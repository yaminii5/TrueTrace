import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  DevInviteBanner,
  ReasonModal,
  type BadgeTone,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp, type CompanyType } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type {
  AuthorizedBrandItem,
  PageResponse,
  PartnerInviteResponse,
  PartnerLinkItem,
  PartnerLinkStatus,
} from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

const STATUS_TONE: Record<PartnerLinkStatus, BadgeTone> = {
  ACTIVE: "ok",
  PENDING_APPROVAL: "warn",
  SUSPENDED: "bad",
  REJECTED: "bad",
};

const DOWNSTREAM_BY_TIER: Record<CompanyType, CompanyType[]> = {
  MANUFACTURER: ["DISTRIBUTOR", "SUPPLIER", "DEALER", "RETAILER"],
  DISTRIBUTOR: ["SUPPLIER", "DEALER", "RETAILER"],
  SUPPLIER: ["DEALER", "RETAILER"],
  DEALER: ["RETAILER"],
  RETAILER: [],
};

type PartnerModalState = {
  link: PartnerLinkItem;
  action: "reject" | "suspend" | "reactivate";
} | null;

export function PartnersPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const company = me?.active_company;
  const isManufacturer = company?.type === "MANUFACTURER";
  const canManage = company?.role === "COMPANY_ADMIN" || company?.role === "MANAGER";
  const canAddPartner =
    canManage &&
    (company?.type === "MANUFACTURER" ||
      company?.type === "DISTRIBUTOR" ||
      company?.type === "SUPPLIER");
  const canCreateInvite =
    canManage &&
    (company?.type === "MANUFACTURER" ||
      company?.type === "DISTRIBUTOR" ||
      company?.type === "SUPPLIER" ||
      company?.type === "DEALER");

  const allowedChildTypes = company ? DOWNSTREAM_BY_TIER[company.type] : [];

  const [links, setLinks] = useState<PartnerLinkItem[]>([]);
  const [authorizedBrands, setAuthorizedBrands] = useState<AuthorizedBrandItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [filterType, setFilterType] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [searchQ, setSearchQ] = useState("");

  const [showAdd, setShowAdd] = useState(false);
  const [brandId, setBrandId] = useState("");
  const [partnerType, setPartnerType] = useState<CompanyType>(
    allowedChildTypes[0] ?? "DISTRIBUTOR",
  );
  const [partnerName, setPartnerName] = useState("");
  const [gstin, setGstin] = useState("");
  const [city, setCity] = useState("");
  const [stateName, setStateName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [adding, setAdding] = useState(false);

  const [inviteTarget, setInviteTarget] = useState<CompanyType>("RETAILER");
  const [inviteBrandId, setInviteBrandId] = useState("");
  const [maxUses, setMaxUses] = useState("10");
  const [createdInvite, setCreatedInvite] = useState<PartnerInviteResponse | null>(null);
  const [creatingInvite, setCreatingInvite] = useState(false);

  const [modal, setModal] = useState<PartnerModalState>(null);
  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [devInviteUrl, setDevInviteUrl] = useState<string | null>(null);

  useEffect(() => {
    if (allowedChildTypes.length > 0 && !allowedChildTypes.includes(partnerType)) {
      const first = allowedChildTypes[0];
      if (first) setPartnerType(first);
    }
  }, [allowedChildTypes, partnerType]);

  const loadPartners = useCallback(
    async (cursor?: string) => {
      setFeedback(null);
      const params = new URLSearchParams({ limit: "20" });
      if (filterType) params.set("type", filterType);
      if (filterStatus) params.set("status", filterStatus);
      if (searchQ.trim()) params.set("q", searchQ.trim());
      if (cursor) params.set("cursor", cursor);

      try {
        const res = await apiRequest<PageResponse<PartnerLinkItem>>(
          `/api/v1/partners?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setLinks((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      }
    },
    [filterStatus, filterType, notifyCompanySuspended, searchQ],
  );

  useEffect(() => {
    void loadPartners();
  }, [loadPartners]);

  useEffect(() => {
    if (!company || isManufacturer) return;
    let active = true;
    (async () => {
      try {
        const res = await apiRequest<AuthorizedBrandItem[]>("/api/v1/partners/brands", {
          onCompanySuspended: notifyCompanySuspended,
        });
        if (active) {
          setAuthorizedBrands(res);
          const first = res[0];
          if (first) {
            setBrandId((prev) => prev || first.brand_company_id);
            setInviteBrandId((prev) => prev || first.brand_company_id);
          }
        }
      } catch {
        // Gracefully ignore when endpoint is unavailable in legacy mocks
      }
    })();
    return () => {
      active = false;
    };
  }, [company, isManufacturer, notifyCompanySuspended]);

  async function handleAddPartner(ev: FormEvent) {
    ev.preventDefault();
    setAdding(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const created = await apiRequest<PartnerLinkItem>("/api/v1/partners", {
        method: "POST",
        onCompanySuspended: notifyCompanySuspended,
        body: {
          brand_company_id: isManufacturer ? null : brandId.trim() || null,
          type: partnerType,
          name: partnerName.trim(),
          gstin: gstin.trim() ? gstin.trim().toUpperCase() : null,
          city: city.trim() || null,
          state: stateName.trim() || null,
          contact_email: contactEmail.trim() || null,
          contact_phone: contactPhone.trim() || null,
        },
      });
      setSuccessMsg(
        `Added ${created.partner.name} (${TIER_LABELS[created.partner.type]}) — link status: ${created.status}.`,
      );
      setDevInviteUrl(created.dev_invite_url ?? null);
      setPartnerName("");
      setGstin("");
      setCity("");
      setStateName("");
      setContactEmail("");
      setContactPhone("");
      setShowAdd(false);
      await loadPartners();
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setAdding(false);
    }
  }

  async function handleGenerateInvite(ev: FormEvent) {
    ev.preventDefault();
    setCreatingInvite(true);
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const res = await apiRequest<PartnerInviteResponse>("/api/v1/partner-invites", {
        method: "POST",
        onCompanySuspended: notifyCompanySuspended,
        body: {
          brand_company_id: isManufacturer ? null : inviteBrandId.trim() || null,
          target_type: inviteTarget,
          max_uses: Number(maxUses) || 1,
        },
      });
      setCreatedInvite(res);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setCreatingInvite(false);
    }
  }

  async function handleApprove(link: PartnerLinkItem) {
    setFeedback(null);
    setSuccessMsg(null);
    try {
      const updated = await apiRequest<PartnerLinkItem>(
        `/api/v1/partners/${link.partner.id}/approve`,
        {
          method: "POST",
          onCompanySuspended: notifyCompanySuspended,
        },
      );
      setLinks((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      setSuccessMsg(`Approved partner "${updated.partner.name}".`);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  async function confirmPartnerModal(reason: string) {
    if (!modal) return;
    const updated = await apiRequest<PartnerLinkItem>(
      `/api/v1/partners/${modal.link.partner.id}/${modal.action}`,
      {
        method: "POST",
        body: { reason },
        onCompanySuspended: notifyCompanySuspended,
      },
    );
    setLinks((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
    setSuccessMsg(`Partner "${updated.partner.name}" link status is now ${updated.status}.`);
    setModal(null);
  }

  const knownBrandIds = Array.from(
    new Set([
      ...authorizedBrands.map((b) => b.brand_company_id),
      ...links.map((l) => l.brand_company_id),
    ]),
  );
  const brandOptions: AuthorizedBrandItem[] = knownBrandIds.map((id) => ({
    brand_company_id: id,
    brand_name:
      authorizedBrands.find((b) => b.brand_company_id === id)?.brand_name ??
      `Brand ${id.slice(0, 8)}…`,
  }));

  const columns: TableColumn<PartnerLinkItem>[] = [
    {
      key: "partner",
      header: "Partner",
      render: (row) => (
        <div>
          <strong>{row.partner.name}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.partner.id}
          </div>
        </div>
      ),
    },
    {
      key: "tier",
      header: "Tier",
      render: (row) => <Badge tone="info">{TIER_LABELS[row.partner.type]}</Badge>,
    },
    {
      key: "location",
      header: "Location",
      render: (row) => [row.partner.city, row.partner.state].filter(Boolean).join(", ") || "—",
    },
    {
      key: "brand",
      header: "Brand ID",
      render: (row) => (
        <span className="mono" style={{ fontSize: 11 }}>
          {row.brand_company_id.slice(0, 8)}…
        </span>
      ),
    },
    {
      key: "status",
      header: "Link Status",
      render: (row) => (
        <Badge tone={STATUS_TONE[row.status]} dot>
          {row.status}
        </Badge>
      ),
    },
    {
      key: "created",
      header: "Linked On",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "actions",
      header: "Brand Controls",
      render: (row) => {
        if (!isManufacturer || !canManage) {
          return <span className="muted">—</span>;
        }
        if (row.status === "PENDING_APPROVAL") {
          return (
            <div className="row-actions">
              <Button variant="pri" size="sm" onClick={() => void handleApprove(row)}>
                Approve
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => setModal({ link: row, action: "reject" })}
              >
                Reject
              </Button>
            </div>
          );
        }
        if (row.status === "ACTIVE") {
          return (
            <Button
              variant="danger"
              size="sm"
              onClick={() => setModal({ link: row, action: "suspend" })}
            >
              Suspend Link
            </Button>
          );
        }
        if (row.status === "SUSPENDED") {
          return (
            <Button
              variant="pri"
              size="sm"
              onClick={() => setModal({ link: row, action: "reactivate" })}
            >
              Reactivate
            </Button>
          );
        }
        return <span className="muted">Terminal (OPS override required)</span>;
      },
    },
  ];

  return (
    <PortalLayout
      title="Partners & Onboarding"
      crumb={`${company ? TIER_LABELS[company.type] : ""} / Partners`}
    >
      <div className="page-head">
        <div>
          <h1>Authorized Partner Network</h1>
          <p>
            Manage downstream supply chain links, brand approvals, kill-switches, and shop
            onboarding invites.
          </p>
        </div>
        {canAddPartner && (
          <Button variant="pri" onClick={() => setShowAdd((v) => !v)}>
            {showAdd ? "Close Form" : "+ Add Downstream Partner"}
          </Button>
        )}
      </div>

      {feedback && (
        <Callout title="Partner Action Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Saved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}
      <DevInviteBanner
        inviteUrl={devInviteUrl}
        label="Dev Mode Partner Activation Link"
        onDismiss={() => setDevInviteUrl(null)}
      />

      {showAdd && canAddPartner && (
        <Card className="mb-16">
          <h3>Add Downstream Partner</h3>
          <form onSubmit={handleAddPartner}>
            <div className="form-grid">
              {!isManufacturer && (
                <div className="field full">
                  <label htmlFor="prt-brand-id">
                    Manufacturer Brand <span className="req">*</span>
                  </label>
                  {brandOptions.length > 0 ? (
                    <select
                      id="prt-brand-id"
                      value={brandId}
                      onChange={(e) => setBrandId(e.target.value)}
                      required
                    >
                      <option value="">Select Authorized Brand...</option>
                      {brandOptions.map((b) => (
                        <option key={b.brand_company_id} value={b.brand_company_id}>
                          {b.brand_name} ({b.brand_company_id.slice(0, 8)}…)
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="prt-brand-id"
                      value={brandId}
                      onChange={(e) => setBrandId(e.target.value)}
                      placeholder="Enter Manufacturer UUID"
                      required
                    />
                  )}
                </div>
              )}
              <div className="field">
                <label htmlFor="prt-type">
                  Partner Tier <span className="req">*</span>
                </label>
                <select
                  id="prt-type"
                  value={partnerType}
                  onChange={(e) => setPartnerType(e.target.value as CompanyType)}
                >
                  {allowedChildTypes.map((t) => (
                    <option key={t} value={t}>
                      {TIER_LABELS[t]}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="prt-name">
                  Partner Business Name <span className="req">*</span>
                </label>
                <input
                  id="prt-name"
                  value={partnerName}
                  onChange={(e) => setPartnerName(e.target.value)}
                  placeholder="Shree Ganesh Traders"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="prt-gstin">GSTIN</label>
                <input
                  id="prt-gstin"
                  value={gstin}
                  onChange={(e) => setGstin(e.target.value.toUpperCase())}
                  placeholder="27ABCDE1234F1Z5"
                />
              </div>
              <div className="field">
                <label htmlFor="prt-city">City</label>
                <input id="prt-city" value={city} onChange={(e) => setCity(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="prt-state">State</label>
                <input
                  id="prt-state"
                  value={stateName}
                  onChange={(e) => setStateName(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="prt-email">Contact Email</label>
                <input
                  id="prt-email"
                  type="email"
                  value={contactEmail}
                  onChange={(e) => setContactEmail(e.target.value)}
                  placeholder="owner@partner.example"
                />
              </div>
              <div className="field">
                <label htmlFor="prt-phone">Contact Phone (E.164)</label>
                <input
                  id="prt-phone"
                  value={contactPhone}
                  onChange={(e) => setContactPhone(e.target.value)}
                  placeholder="+919820001234"
                />
              </div>
            </div>
            <Button type="submit" variant="pri" disabled={adding}>
              {adding ? "Adding..." : isManufacturer ? "Add & Activate Partner" : "Submit for Brand Approval"}
            </Button>
          </form>
        </Card>
      )}

      {canCreateInvite && (
        <Card className="mb-16">
          <h3>Generate Shop Self-Onboarding Invite Link</h3>
          <form onSubmit={handleGenerateInvite}>
            <div className="filter-bar">
              {!isManufacturer && (
                <div className="field">
                  <label htmlFor="inv-brand">
                    Brand <span className="req">*</span>
                  </label>
                  {brandOptions.length > 0 ? (
                    <select
                      id="inv-brand"
                      value={inviteBrandId}
                      onChange={(e) => setInviteBrandId(e.target.value)}
                      required
                    >
                      <option value="">Select Brand...</option>
                      {brandOptions.map((b) => (
                        <option key={b.brand_company_id} value={b.brand_company_id}>
                          {b.brand_name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="inv-brand"
                      value={inviteBrandId}
                      onChange={(e) => setInviteBrandId(e.target.value)}
                      placeholder="Manufacturer UUID"
                      required
                    />
                  )}
                </div>
              )}
              <div className="field">
                <label htmlFor="inv-target">Target Tier</label>
                <select
                  id="inv-target"
                  value={inviteTarget}
                  onChange={(e) => setInviteTarget(e.target.value as CompanyType)}
                >
                  <option value="RETAILER">Retailer</option>
                  {company?.type !== "DEALER" && <option value="DEALER">Dealer</option>}
                </select>
              </div>
              <div className="field">
                <label htmlFor="inv-max">Max Uses</label>
                <input
                  id="inv-max"
                  type="number"
                  min={1}
                  max={500}
                  value={maxUses}
                  onChange={(e) => setMaxUses(e.target.value)}
                />
              </div>
              <Button type="submit" variant="gold" disabled={creatingInvite}>
                {creatingInvite ? "Generating..." : "Create Invite Link"}
              </Button>
            </div>
          </form>

          {createdInvite && (
            <Callout title="Invite Link Ready" tone="ok">
              <p className="mono" style={{ wordBreak: "break-all" }}>
                {createdInvite.invite_url}
              </p>
            </Callout>
          )}
        </Card>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="prt-q">Search Partner</label>
              <input
                id="prt-q"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Name or city..."
              />
            </div>
            <div className="field">
              <label htmlFor="prt-flt-type">Tier</label>
              <select
                id="prt-flt-type"
                value={filterType}
                onChange={(e) => setFilterType(e.target.value)}
              >
                <option value="">All Tiers</option>
                <option value="DISTRIBUTOR">Distributor</option>
                <option value="SUPPLIER">Supplier</option>
                <option value="DEALER">Dealer</option>
                <option value="RETAILER">Retailer</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="prt-flt-status">Link Status</label>
              <select
                id="prt-flt-status"
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value)}
              >
                <option value="">All Statuses</option>
                <option value="ACTIVE">ACTIVE</option>
                <option value="PENDING_APPROVAL">PENDING_APPROVAL</option>
                <option value="SUSPENDED">SUSPENDED</option>
                <option value="REJECTED">REJECTED</option>
              </select>
            </div>
          </div>
        </div>

        <DataTable
          columns={columns}
          rows={links}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadPartners(c)}
          emptyText="No partner links found."
        />
      </Card>

      {modal && (
        <ReasonModal
          title={`${modal.action.toUpperCase()} — ${modal.link.partner.name}`}
          description={
            modal.action === "reject"
              ? "Rejecting is terminal for this brand link until cleared by Platform Operations."
              : modal.action === "suspend"
                ? "Suspending this link blocks shipments from this brand while leaving other brand links untouched."
                : "Reactivate this partner link so shipments and scans resume."
          }
          confirmLabel={`Confirm ${modal.action}`}
          confirmVariant={modal.action === "reactivate" ? "pri" : "danger"}
          onCancel={() => setModal(null)}
          onConfirm={confirmPartnerModal}
        />
      )}
    </PortalLayout>
  );
}
