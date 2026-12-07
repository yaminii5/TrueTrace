import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Callout, Card, ChainStrip, KPICard } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, type CompanyType } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type {
  CompanyRole,
  CompanyStatus,
  InventorySummaryItem,
  PageResponse,
  ShipmentRecord,
  Stock360Response,
} from "../../lib/types";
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
  const [stock360, setStock360] = useState<Stock360Response | null>(null);
  const [invSummary, setInvSummary] = useState<InventorySummaryItem[]>([]);
  const [incomingShipments, setIncomingShipments] = useState<ShipmentRecord[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const company = me?.active_company;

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

  useEffect(() => {
    if (!company) return;
    let active = true;
    (async () => {
      if (company.type === "MANUFACTURER") {
        try {
          const s360 = await apiRequest<Stock360Response>("/api/v1/stock-360", {
            onCompanySuspended: notifyCompanySuspended,
          });
          if (active) setStock360(s360);
        } catch {
          // Optional live KPIs should not block Overview if unavailable
        }
      } else {
        try {
          const [invRes, shipRes] = await Promise.all([
            apiRequest<PageResponse<InventorySummaryItem>>("/api/v1/inventory/summary?limit=50", {
              onCompanySuspended: notifyCompanySuspended,
            }),
            apiRequest<PageResponse<ShipmentRecord>>(
              "/api/v1/shipments?direction=incoming&status=DISPATCHED&limit=25",
              { onCompanySuspended: notifyCompanySuspended },
            ),
          ]);
          if (active) {
            setInvSummary(invRes.items);
            setIncomingShipments(shipRes.items);
          }
        } catch {
          // Optional live KPIs should not block Overview if unavailable
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [company, notifyCompanySuspended]);

  if (!company) return null;

  const partnerRoute =
    company.type === "MANUFACTURER"
      ? "/manufacturer/partners"
      : company.type === "RETAILER"
        ? null
        : "/custody/partners";

  const availableUnits = invSummary.reduce((sum, item) => sum + item.available_qty, 0);
  const inTransitOut = invSummary.reduce((sum, item) => sum + item.reserved_qty, 0);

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
              <Link to="/manufacturer/stock-360" className="btn btn-pri">
                Stock 360°
              </Link>
              <Link to="/manufacturer/shipments" className="btn btn-gold">
                Shipments & Dispatch
              </Link>
              <Link to="/manufacturer/alerts" className="btn btn-line">
                Fraud Alerts
              </Link>
              <Link to="/manufacturer/products" className="btn btn-line">
                Products
              </Link>
              <Link to="/manufacturer/batches" className="btn btn-line">
                Batches
              </Link>
            </>
          )}
          {company.type !== "MANUFACTURER" && company.type !== "RETAILER" && (
            <>
              <Link to="/custody/dispatch" className="btn btn-pri">
                Dispatch Shipment
              </Link>
              <Link to="/custody/shipments" className="btn btn-gold">
                Shipments
              </Link>
              <Link to="/custody/inventory" className="btn btn-line">
                Inventory
              </Link>
            </>
          )}
          {company.type === "RETAILER" && (
            <>
              <Link to="/retailer/pos" className="btn btn-pri">
                POS Scan-to-Sell
              </Link>
              <Link to="/retailer/sales" className="btn btn-gold">
                Sales History
              </Link>
              <Link to="/retailer/shipments" className="btn btn-line">
                Incoming Shipments
              </Link>
              <Link to="/retailer/inventory" className="btn btn-line">
                Inventory
              </Link>
            </>
          )}
          {partnerRoute && (
            <Link to={partnerRoute} className="btn btn-line">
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
        <KPICard
          label={
            company.type === "MANUFACTURER"
              ? "Brand Tracked Units"
              : "Pending Incoming Shipments"
          }
          value={
            company.type === "MANUFACTURER"
              ? (stock360 ? stock360.total_units : company.role)
              : incomingShipments.length > 0 || invSummary.length > 0
                ? `${incomingShipments.length} (${availableUnits} held / ${inTransitOut} out)`
                : company.role
          }
          accent="blue"
        />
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
        <div className="flex-between" style={{ marginBottom: 10 }}>
          <h3>Canonical Custody Track</h3>
          {stock360 && (
            <Link to="/manufacturer/stock-360" className="btn btn-line btn-sm">
              Open Full Stock 360°
            </Link>
          )}
        </div>
        <ChainStrip
          counts={
            stock360
              ? {
                  manufacturer: stock360.manufactured,
                  distributor: stock360.at_distributor,
                  supplier: stock360.at_supplier,
                  dealer: stock360.at_dealer,
                  retailer: stock360.at_retailer,
                  customer: stock360.sold,
                }
              : {}
          }
        />
      </Card>
    </PortalLayout>
  );
}
