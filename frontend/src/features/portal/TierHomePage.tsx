import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Callout, Card, ChainStrip, KPICard } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, type CompanyType } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type { CompanyRole, CompanyStatus } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "./PortalLayout";

interface CurrentCompanyDetail {
  id: string;
  name: string;
  type: CompanyType;
  gstin: string | null;
  primary_category_id: string | null;
  city: string | null;
  state: string | null;
  status: CompanyStatus;
  my_role: CompanyRole;
}

export function TierHomePage() {
  const { me, notifyCompanySuspended } = useAuth();
  const [detail, setDetail] = useState<CurrentCompanyDetail | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const res = await apiRequest<CurrentCompanyDetail>("/api/v1/companies/current", {
          onCompanySuspended: notifyCompanySuspended,
        });
        if (active) setDetail(res);
      } catch (err) {
        if (active) setErrorMsg(extractProblemFeedback(err).banner);
      }
    })();
    return () => {
      active = false;
    };
  }, [notifyCompanySuspended]);

  const company = me?.active_company;
  if (!company) return null;

  const partnerRoute =
    company.type === "MANUFACTURER"
      ? "/manufacturer/partners"
      : company.type === "RETAILER"
        ? null
        : "/custody/partners";

  return (
    <PortalLayout
      title={`${TIER_LABELS[company.type]} Portal`}
      crumb={`${TIER_LABELS[company.type]} / Overview`}
    >
      <div className="page-head">
        <div>
          <h1>{detail?.name ?? company.name}</h1>
          <p>
            Signed in with role <strong>{detail?.my_role ?? company.role}</strong>. Canonical supply
            chain custody track active.
          </p>
        </div>
        <div className="row-actions">
          {company.type === "MANUFACTURER" && (
            <>
              <Link to="/manufacturer/products" className="btn btn-pri">
                Products
              </Link>
              <Link to="/manufacturer/batches" className="btn btn-gold">
                Batches
              </Link>
            </>
          )}
          {partnerRoute && (
            <Link to={partnerRoute} className={company.type === "MANUFACTURER" ? "btn btn-line" : "btn btn-pri"}>
              Manage Partners
            </Link>
          )}
          {company.role === "COMPANY_ADMIN" && (
            <Link to="/settings/team" className="btn btn-line">
              Team Settings
            </Link>
          )}
        </div>
      </div>

      {errorMsg && (
        <Callout title="Unable to Load Company Details" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard label="Supply Tier" value={TIER_LABELS[company.type]} accent="gold" />
        <KPICard
          label="Account Status"
          value={detail?.status ?? company.status}
          accent={company.status === "ACTIVE" ? "green" : "red"}
        />
        <KPICard label="Access Role" value={company.role} accent="blue" />
      </div>

      <Card className="mb-20">
        <div className="flex-between" style={{ marginBottom: 12 }}>
          <h3>Organization Profile</h3>
          <Badge tone={company.status === "ACTIVE" ? "ok" : "bad"} dot>
            {detail?.status ?? company.status}
          </Badge>
        </div>
        <div className="form-grid">
          <div>
            <div className="muted" style={{ fontSize: 12 }}>
              Company ID
            </div>
            <div className="mono">{detail?.id ?? company.id}</div>
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12 }}>
              GSTIN
            </div>
            <div className="mono">{detail?.gstin ?? "Not registered / Optional"}</div>
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12 }}>
              Location
            </div>
            <div>{[detail?.city, detail?.state].filter(Boolean).join(", ") || "—"}</div>
          </div>
        </div>
      </Card>

      <Card>
        <h3 style={{ marginBottom: 10 }}>Canonical Custody Track</h3>
        <ChainStrip counts={{}} />
      </Card>
    </PortalLayout>
  );
}
