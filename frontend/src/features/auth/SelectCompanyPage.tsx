import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Badge, Button, Callout, PubShell } from "../../components/ui";
import { TIER_LABELS } from "../../lib/format";
import { extractProblemFeedback } from "../../lib/formErrors";
import { useAuth } from "./AuthContext";

export function SelectCompanyPage() {
  const {
    me,
    pendingTicket,
    pendingUser,
    pendingMemberships,
    selectCompany,
    logout,
  } = useAuth();
  const navigate = useNavigate();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const platformRole = me?.user.platform_role ?? pendingUser?.platform_role ?? "NONE";
  const hasPlatformOption = platformRole !== "NONE";

  if (!pendingTicket && !me) {
    return <Navigate to="/login" replace />;
  }

  async function chooseWorkspace(companyId: string | null) {
    setBusyId(companyId ?? "__platform__");
    setErrorMsg(null);
    try {
      const target = await selectCompany(companyId);
      navigate(target, { replace: true });
    } catch (err) {
      setErrorMsg(extractProblemFeedback(err).banner);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <PubShell
      asideTitle="Choose Workspace"
      asideBody="Select which business organization or platform administration mode should scope this session."
    >
      <div>
        <h2>Select Organization</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Signed in as{" "}
          <strong>{me?.user.email ?? me?.user.phone ?? pendingUser?.email ?? pendingUser?.phone}</strong>
        </p>

        {errorMsg && (
          <Callout title="Workspace Selection Failed" tone="bad">
            <p>{errorMsg}</p>
          </Callout>
        )}

        <div className="stack" style={{ marginBottom: 18 }}>
          {pendingMemberships.map((m) => (
            <button
              key={m.company_id}
              type="button"
              className="choice-card"
              disabled={busyId !== null}
              onClick={() => chooseWorkspace(m.company_id)}
            >
              <div>
                <div style={{ fontWeight: 700, color: "var(--ink)" }}>{m.company_name}</div>
                <div className="muted" style={{ fontSize: 12 }}>
                  Role: {m.role}
                </div>
              </div>
              <Badge tone="info">{TIER_LABELS[m.company_type]}</Badge>
            </button>
          ))}

          {hasPlatformOption && (
            <button
              type="button"
              className="choice-card"
              disabled={busyId !== null}
              onClick={() => chooseWorkspace(null)}
            >
              <div>
                <div style={{ fontWeight: 700, color: "var(--ink)" }}>Platform Operations Console</div>
                <div className="muted" style={{ fontSize: 12 }}>
                  Global governance &amp; tenant management
                </div>
              </div>
              <Badge tone="gold">{platformRole}</Badge>
            </button>
          )}

          {pendingMemberships.length === 0 && !hasPlatformOption && (
            <Callout title="Company List Unavailable After Reload" tone="warn">
              <p>Sign out and sign back in to choose another company membership.</p>
            </Callout>
          )}
        </div>

        <Button
          variant="line"
          className="btn-full"
          onClick={async () => {
            await logout();
            navigate("/login", { replace: true });
          }}
        >
          Sign out &amp; use another account
        </Button>
      </div>
    </PubShell>
  );
}
