import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Callout, Card, KPICard } from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { TIER_LABELS, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import type { AdminCompanyItem, PageResponse } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { AdminLayout } from "./AdminLayout";

export function AdminDashboardPage() {
  const { me } = useAuth();
  const [companies, setCompanies] = useState<AdminCompanyItem[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const res = await apiRequest<PageResponse<AdminCompanyItem>>(
          "/api/v1/admin/companies?limit=25",
        );
        if (active) setCompanies(res.items);
      } catch (err) {
        if (active) setErrorMsg(extractProblemFeedback(err).banner);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const activeCount = companies.filter((c) => c.status === "ACTIVE").length;
  const suspendedCount = companies.filter((c) => c.status === "SUSPENDED").length;
  const mfrCount = companies.filter((c) => c.type === "MANUFACTURER").length;

  return (
    <AdminLayout title="Platform Overview" crumb="Admin / Overview">
      <div className="page-head">
        <div>
          <h1>Platform Governance Console</h1>
          <p>
            Signed in as <strong>{me?.user.platform_role}</strong>. All writes require an explicit
            audit reason and idempotency key.
          </p>
        </div>
        <div className="row-actions">
          <Link to="/admin/alerts" className="btn btn-line">
            Fraud Queue
          </Link>
          <Link to="/admin/companies" className="btn btn-pri">
            Manage Companies
          </Link>
        </div>
      </div>

      {errorMsg && (
        <Callout title="Failed to load metrics" tone="bad">
          <p>{errorMsg}</p>
        </Callout>
      )}

      <div className="grid g-3" style={{ marginBottom: 20 }}>
        <KPICard
          label="Active Companies (Loaded)"
          value={loading ? "…" : activeCount}
          accent="green"
        />
        <KPICard
          label="Suspended Companies"
          value={loading ? "…" : suspendedCount}
          accent="red"
        />
        <KPICard
          label="Manufacturers"
          value={loading ? "…" : mfrCount}
          accent="gold"
        />
      </div>

      <Card flush>
        <div className="card-head">
          <h3>Recent Organizations</h3>
          <Link to="/admin/companies" className="muted" style={{ fontSize: 12 }}>
            View full directory →
          </Link>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Tier</th>
                <th>Location</th>
                <th>Status</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {companies.slice(0, 8).map((c) => (
                <tr key={c.id}>
                  <td>
                    <strong>{c.name}</strong>
                  </td>
                  <td>
                    <Badge tone="info">{TIER_LABELS[c.type]}</Badge>
                  </td>
                  <td>{[c.city, c.state, c.country].filter(Boolean).join(", ") || "—"}</td>
                  <td>
                    <Badge tone={c.status === "ACTIVE" ? "ok" : "bad"} dot>
                      {c.status}
                    </Badge>
                  </td>
                  <td>{formatUtcTimestamp(c.created_at)}</td>
                </tr>
              ))}
              {!loading && companies.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted">
                    No companies registered yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </AdminLayout>
  );
}
