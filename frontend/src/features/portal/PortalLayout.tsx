import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { AppShell, Callout, type NavGroup } from "../../components/ui";
import { TIER_LABELS } from "../../lib/format";
import { useAuth } from "../auth/AuthContext";

export function PortalLayout({
  title,
  crumb,
  children,
}: {
  title: string;
  crumb: string;
  children: ReactNode;
}) {
  const { me, pendingMemberships, suspendedNotice, logout } = useAuth();
  const navigate = useNavigate();

  const company = me?.active_company;
  const user = me?.user;
  if (!company || !user) {
    return null;
  }

  const navItems: NavGroup["items"] = [];
  if (company.type === "MANUFACTURER") {
    navItems.push(
      { to: "/manufacturer", label: "Overview" },
      { to: "/manufacturer/stock-360", label: "Stock 360°" },
      { to: "/manufacturer/alerts", label: "Fraud Alerts" },
      { to: "/manufacturer/products", label: "Products" },
      { to: "/manufacturer/batches", label: "Batches" },
      { to: "/manufacturer/units", label: "Units" },
      { to: "/manufacturer/shipments", label: "Shipments" },
      { to: "/manufacturer/partners", label: "Partners & Invites" },
    );
  } else if (company.type === "RETAILER") {
    navItems.push(
      { to: "/retailer", label: "Shop Overview" },
      { to: "/retailer/pos", label: "POS Scan-to-Sell" },
      { to: "/retailer/sales", label: "Sales History" },
      { to: "/retailer/shipments", label: "Incoming Shipments" },
      { to: "/retailer/inventory", label: "Inventory (FEFO)" },
      { to: "/retailer/units", label: "Held Units" },
    );
  } else {
    navItems.push(
      { to: "/custody", label: "Custody Overview" },
      { to: "/custody/dispatch", label: "Dispatch" },
      { to: "/custody/shipments", label: "Shipments" },
      { to: "/custody/inventory", label: "Inventory (FEFO)" },
      { to: "/custody/units", label: "Held Units" },
      { to: "/custody/partners", label: "Downstream Partners" },
    );
  }

  const navGroups: NavGroup[] = [
    { label: `${TIER_LABELS[company.type]} Workspace`, items: navItems },
  ];

  if (company.role === "COMPANY_ADMIN") {
    navGroups.push({
      label: "Organization",
      items: [{ to: "/settings/team", label: "Team Settings" }],
    });
  }

  const canSwitch = pendingMemberships.length > 1 || user.platform_role !== "NONE";

  return (
    <AppShell
      title={title}
      crumb={crumb}
      companyName={company.name}
      roleTag={`${TIER_LABELS[company.type]} · ${company.role}`}
      userName={user.email ?? user.phone ?? "Operator"}
      navGroups={navGroups}
      onSwitchCompany={canSwitch ? () => navigate("/select-company") : undefined}
      onLogout={async () => {
        await logout();
        navigate("/login", { replace: true });
      }}
    >
      {(company.status === "SUSPENDED" || suspendedNotice) && (
        <Callout title="Company Account Suspended (Read-Only Mode)" tone="bad">
          <p>
            {suspendedNotice ??
              "This organization has been suspended by Platform Operations. Write operations are disabled."}
          </p>
        </Callout>
      )}
      {children}
    </AppShell>
  );
}
