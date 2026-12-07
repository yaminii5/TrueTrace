import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { AppShell, type NavGroup } from "../../components/ui";
import { useAuth } from "../auth/AuthContext";

export function AdminLayout({
  title,
  crumb,
  children,
}: {
  title: string;
  crumb: string;
  children: ReactNode;
}) {
  const { me, pendingMemberships, logout } = useAuth();
  const navigate = useNavigate();

  const role = me?.user.platform_role ?? "NONE";
  const userName = me?.user.email ?? me?.user.phone ?? "Platform Operator";

  const items: NavGroup["items"] = [
    { to: "/admin", label: "Overview" },
    { to: "/admin/companies", label: "Companies" },
    { to: "/admin/categories", label: "Categories" },
    { to: "/admin/alerts", label: "Fraud Alerts" },
    { to: "/admin/fraud-reports", label: "Fraud Reports" },
  ];
  if (role === "SUPER_ADMIN" || role === "FRAUD_ANALYST") {
    items.push({ to: "/admin/device-blocklist", label: "Device Blocklist" });
  }
  if (role === "SUPER_ADMIN" || role === "PLATFORM_OPS") {
    items.push({ to: "/admin/audit-logs", label: "Audit Logs" });
  }
  if (role === "SUPER_ADMIN") {
    items.push({ to: "/admin/staff", label: "Platform Staff" });
  }

  const navGroups: NavGroup[] = [{ label: "Platform Governance", items }];

  return (
    <AppShell
      title={title}
      crumb={crumb}
      companyName="Platform Admin"
      roleTag={role}
      userName={userName}
      navGroups={navGroups}
      onSwitchCompany={
        pendingMemberships.length > 0 ? () => navigate("/select-company") : undefined
      }
      onLogout={async () => {
        await logout();
        navigate("/login", { replace: true });
      }}
    >
      {children}
    </AppShell>
  );
}
