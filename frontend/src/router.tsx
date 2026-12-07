import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import type { CompanyType } from "./lib/format";
import type { CompanyRole, PlatformRole } from "./lib/types";
import { useAuth, resolveHomeRoute } from "./features/auth/AuthContext";
import { LoginPage } from "./features/auth/LoginPage";
import { SelectCompanyPage } from "./features/auth/SelectCompanyPage";
import { ForgotPasswordPage } from "./features/auth/ForgotPasswordPage";
import { ResetPasswordPage } from "./features/auth/ResetPasswordPage";
import { RetailerOnboardingPage } from "./features/onboarding/RetailerOnboardingPage";
import { AdminDashboardPage } from "./features/admin/AdminDashboardPage";
import { AdminCompaniesPage } from "./features/admin/AdminCompaniesPage";
import { AdminCategoriesPage } from "./features/admin/AdminCategoriesPage";
import { AdminStaffPage } from "./features/admin/AdminStaffPage";
import { AdminAuditLogsPage } from "./features/admin/AdminAuditLogsPage";
import { AdminAlertsPage } from "./features/admin/AdminAlertsPage";
import { AdminAlertDetailPage } from "./features/admin/AdminAlertDetailPage";
import { AdminBlocklistPage } from "./features/admin/AdminBlocklistPage";
import { AdminFraudReportsPage } from "./features/admin/AdminFraudReportsPage";
import { TierHomePage } from "./features/portal/TierHomePage";
import { TeamSettingsPage } from "./features/team/TeamSettingsPage";
import { PartnersPage } from "./features/partners/PartnersPage";
import { ManufacturerProductsPage } from "./features/products/ManufacturerProductsPage";
import { ManufacturerBatchesPage } from "./features/batches/ManufacturerBatchesPage";
import { UnitsPage } from "./features/units/UnitsPage";
import { Stock360Page } from "./features/manufacturer/Stock360Page";
import { ManufacturerAlertsPage } from "./features/manufacturer/ManufacturerAlertsPage";
import { ShipmentsPage } from "./features/shipments/ShipmentsPage";
import { AcceptPage } from "./features/shipments/AcceptPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { POSPage } from "./features/retailer/POSPage";
import { SalesHistoryPage } from "./features/retailer/SalesHistoryPage";

function LoadingGate() {
  return (
    <div style={{ padding: 48, textAlign: "center" }} className="muted">
      Loading session…
    </div>
  );
}

function RequirePlatformAdmin({
  allowedRoles,
  children,
}: {
  allowedRoles?: PlatformRole[];
  children: ReactNode;
}) {
  const { loading, me } = useAuth();
  if (loading) return <LoadingGate />;
  if (!me) return <Navigate to="/login" replace />;
  if (me.active_company || me.user.platform_role === "NONE") {
    return <Navigate to={resolveHomeRoute(me)} replace />;
  }
  if (allowedRoles && !allowedRoles.includes(me.user.platform_role)) {
    return <Navigate to="/admin" replace />;
  }
  return <>{children}</>;
}

function RequireCompanyTypes({
  allowedTypes,
  allowedRoles,
  children,
}: {
  allowedTypes: CompanyType[];
  allowedRoles?: CompanyRole[];
  children: ReactNode;
}) {
  const { loading, me } = useAuth();
  if (loading) return <LoadingGate />;
  if (!me) return <Navigate to="/login" replace />;
  if (!me.active_company || !allowedTypes.includes(me.active_company.type)) {
    return <Navigate to={resolveHomeRoute(me)} replace />;
  }
  if (allowedRoles && !allowedRoles.includes(me.active_company.role)) {
    return <Navigate to={resolveHomeRoute(me)} replace />;
  }
  return <>{children}</>;
}

function HomeRedirect() {
  const { loading, me } = useAuth();
  if (loading) return <LoadingGate />;
  return <Navigate to={resolveHomeRoute(me)} replace />;
}

export function AppRouter() {
  return (
    <Routes>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/select-company" element={<SelectCompanyPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/onboarding" element={<RetailerOnboardingPage />} />

      <Route
        path="/admin"
        element={
          <RequirePlatformAdmin>
            <AdminDashboardPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/companies"
        element={
          <RequirePlatformAdmin>
            <AdminCompaniesPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/categories"
        element={
          <RequirePlatformAdmin>
            <AdminCategoriesPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/audit-logs"
        element={
          <RequirePlatformAdmin allowedRoles={["SUPER_ADMIN", "PLATFORM_OPS"]}>
            <AdminAuditLogsPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/staff"
        element={
          <RequirePlatformAdmin allowedRoles={["SUPER_ADMIN"]}>
            <AdminStaffPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/alerts"
        element={
          <RequirePlatformAdmin>
            <AdminAlertsPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/alerts/:id"
        element={
          <RequirePlatformAdmin>
            <AdminAlertDetailPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/device-blocklist"
        element={
          <RequirePlatformAdmin allowedRoles={["SUPER_ADMIN", "FRAUD_ANALYST"]}>
            <AdminBlocklistPage />
          </RequirePlatformAdmin>
        }
      />
      <Route
        path="/admin/fraud-reports"
        element={
          <RequirePlatformAdmin>
            <AdminFraudReportsPage />
          </RequirePlatformAdmin>
        }
      />

      <Route
        path="/manufacturer"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <TierHomePage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/products"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <ManufacturerProductsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/batches"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <ManufacturerBatchesPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/units"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <UnitsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/stock-360"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <Stock360Page />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/alerts"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <ManufacturerAlertsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/shipments"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <ShipmentsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/manufacturer/partners"
        element={
          <RequireCompanyTypes allowedTypes={["MANUFACTURER"]}>
            <PartnersPage />
          </RequireCompanyTypes>
        }
      />

      <Route
        path="/custody"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <TierHomePage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/dispatch"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <ShipmentsPage defaultShowDispatch />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/shipments"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <ShipmentsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/accept/:shipmentId"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <AcceptPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/inventory"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <InventoryPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/units"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <UnitsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/custody/partners"
        element={
          <RequireCompanyTypes allowedTypes={["DISTRIBUTOR", "SUPPLIER", "DEALER"]}>
            <PartnersPage />
          </RequireCompanyTypes>
        }
      />

      <Route
        path="/retailer"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <TierHomePage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/pos"
        element={
          <RequireCompanyTypes
            allowedTypes={["RETAILER"]}
            allowedRoles={["COMPANY_ADMIN", "MANAGER", "STAFF"]}
          >
            <POSPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/sales"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <SalesHistoryPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/shipments"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <ShipmentsPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/accept/:shipmentId"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <AcceptPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/inventory"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <InventoryPage />
          </RequireCompanyTypes>
        }
      />
      <Route
        path="/retailer/units"
        element={
          <RequireCompanyTypes allowedTypes={["RETAILER"]}>
            <UnitsPage />
          </RequireCompanyTypes>
        }
      />

      <Route
        path="/settings/team"
        element={
          <RequireCompanyTypes
            allowedTypes={["MANUFACTURER", "DISTRIBUTOR", "SUPPLIER", "DEALER", "RETAILER"]}
            allowedRoles={["COMPANY_ADMIN"]}
          >
            <TeamSettingsPage />
          </RequireCompanyTypes>
        }
      />

      <Route path="*" element={<HomeRedirect />} />
    </Routes>
  );
}
