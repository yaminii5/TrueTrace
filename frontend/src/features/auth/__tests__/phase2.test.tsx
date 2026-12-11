import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearAccessToken } from "../../../lib/auth";
import { AppRouter } from "../../../router";
import { AuthProvider } from "../AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function renderWithRoute(initialEntry: string) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuthProvider>
        <AppRouter />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("Phase 2 Auth, Dev OTP, Onboarding, Select-Company, and RBAC UI", () => {
  beforeEach(() => {
    clearAccessToken();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("displays Dev Mode OTP preview on Login Mobile OTP tab when API returns dev_otp and fills OTP cleanly", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ detail: "No cookie" }, 401);
      }
      if (url.endsWith("/api/v1/auth/otp/request")) {
        return jsonResponse(
          {
            otp_request_id: "00000000-0000-0000-0000-000000000101",
            expires_in: 300,
            resend_after: 60,
            dev_otp: "482910",
          },
          202,
        );
      }
      if (url.endsWith("/api/v1/auth/otp/verify")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000201",
            email: null,
            phone: "+919820000099",
            platform_role: "NONE",
          },
          memberships: [
            {
              company_id: "00000000-0000-0000-0000-000000000301",
              company_name: "Star Retail",
              company_type: "RETAILER",
              role: "COMPANY_ADMIN",
            },
          ],
          session: {
            type: "TOKENS",
            access_token: "retailer-jwt-token",
            expires_in: 900,
          },
        });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000201",
            email: null,
            phone: "+919820000099",
            platform_role: "NONE",
          },
          active_company: {
            id: "00000000-0000-0000-0000-000000000301",
            name: "Star Retail",
            type: "RETAILER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "00000000-0000-0000-0000-000000000301",
          name: "Star Retail",
          type: "RETAILER",
          gstin: null,
          primary_category_id: null,
          city: "Pune",
          state: "Maharashtra",
          status: "ACTIVE",
          my_role: "COMPANY_ADMIN",
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/login");

    await waitFor(() => expect(screen.getByText("Sign in to ProductEnsure")).toBeTruthy());
    expect(screen.queryByText(/Demo Login/i)).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Mobile OTP" }));
    fireEvent.change(screen.getByLabelText(/Mobile Number/i), {
      target: { value: "+919820000099" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send OTP" }));

    await waitFor(() => expect(screen.getByTestId("dev-otp-banner")).toBeTruthy());
    expect(screen.getByText("482910")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Fill OTP" }));
    expect((screen.getByLabelText(/6-Digit OTP/i) as HTMLInputElement).value).toBe("482910");

    fireEvent.click(screen.getByRole("button", { name: /Verify & Sign in/i }));
    await waitFor(() => expect(screen.getByText("Retailer Portal")).toBeTruthy());
  });

  it("hides Dev Mode OTP banner when API omits dev_otp (non-dev safety)", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({}, 401);
      }
      if (url.endsWith("/api/v1/auth/otp/request")) {
        return jsonResponse(
          {
            otp_request_id: "00000000-0000-0000-0000-000000000102",
            expires_in: 300,
            resend_after: 60,
            dev_otp: null,
          },
          202,
        );
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/login");
    await waitFor(() => expect(screen.getByText("Sign in to ProductEnsure")).toBeTruthy());

    fireEvent.click(screen.getByRole("tab", { name: "Mobile OTP" }));
    fireEvent.change(screen.getByLabelText(/Mobile Number/i), {
      target: { value: "+919820000088" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send OTP" }));

    await waitFor(() => expect(screen.getByLabelText(/6-Digit OTP/i)).toBeTruthy());
    expect(screen.queryByTestId("dev-otp-banner")).toBeNull();
  });

  it("supports retailer self-onboarding with dev OTP preview banner", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({}, 401);
      }
      if (url.endsWith("/api/v1/onboarding/otp")) {
        return jsonResponse(
          {
            otp_request_id: "00000000-0000-0000-0000-000000000103",
            expires_in: 300,
            resend_after: 60,
            dev_otp: "913579",
          },
          202,
        );
      }
      if (url.endsWith("/api/v1/onboarding/retailer")) {
        return jsonResponse(
          {
            company_id: "00000000-0000-0000-0000-000000000302",
            brand_company_id: "00000000-0000-0000-0000-000000000401",
            link_status: "ACTIVE",
            session: {
              type: "TOKENS",
              access_token: "onb-retailer-jwt",
              expires_in: 900,
            },
          },
          201,
        );
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000202",
            email: null,
            phone: "+919820000077",
            platform_role: "NONE",
          },
          active_company: {
            id: "00000000-0000-0000-0000-000000000302",
            name: "Kiran General Store",
            type: "RETAILER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "00000000-0000-0000-0000-000000000302",
          name: "Kiran General Store",
          type: "RETAILER",
          gstin: null,
          primary_category_id: null,
          city: "Pune",
          state: "Maharashtra",
          status: "ACTIVE",
          my_role: "COMPANY_ADMIN",
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/onboarding?invite=inv-secret-token-123");
    await waitFor(() => expect(screen.getByText("Retailer Self-Onboarding")).toBeTruthy());

    expect((screen.getByLabelText(/Invite Token/i) as HTMLInputElement).value).toBe(
      "inv-secret-token-123",
    );
    fireEvent.change(screen.getByLabelText(/Owner Mobile Number/i), {
      target: { value: "+919820000077" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send Verification OTP" }));

    await waitFor(() => expect(screen.getByTestId("dev-otp-banner")).toBeTruthy());
    expect(screen.getByText("913579")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Fill OTP" }));

    fireEvent.change(screen.getByLabelText(/Shop \/ Business Name/i), {
      target: { value: "Kiran General Store" },
    });
    fireEvent.change(screen.getByLabelText(/Country/i), { target: { value: "India" } });
    fireEvent.change(screen.getByLabelText(/State/i), { target: { value: "Maharashtra" } });
    fireEvent.change(screen.getByLabelText(/City/i), { target: { value: "Pune" } });
    fireEvent.click(screen.getByRole("button", { name: /Verify & Activate Shop/i }));

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Kiran General Store" })).toBeTruthy(),
    );
  });

  it("handles multi-company SELECT_COMPANY login flow into SUPER_ADMIN console", async () => {
    let selectedMode = false;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({}, 401);
      }
      if (url.endsWith("/api/v1/auth/login")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000950",
            email: "admin@productensure.local",
            phone: null,
            platform_role: "SUPER_ADMIN",
          },
          memberships: [
            {
              company_id: "00000000-0000-0000-0000-000000000777",
              company_name: "Demo Brand",
              company_type: "MANUFACTURER",
              role: "COMPANY_ADMIN",
            },
          ],
          session: {
            type: "SELECT_COMPANY",
            login_ticket: "ticket-xyz",
            ticket_expires_in: 300,
          },
        });
      }
      if (url.endsWith("/api/v1/auth/select-company")) {
        selectedMode = true;
        return jsonResponse({ access_token: "super-admin-jwt", expires_in: 900 });
      }
      if (url.endsWith("/api/v1/me") && selectedMode) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000950",
            email: "admin@productensure.local",
            phone: null,
            platform_role: "SUPER_ADMIN",
          },
          active_company: null,
        });
      }
      if (url.includes("/api/v1/admin/companies")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/login");
    await waitFor(() => expect(screen.getByLabelText(/Work Email/i)).toBeTruthy());

    fireEvent.change(screen.getByLabelText(/Work Email/i), {
      target: { value: "admin@productensure.local" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "TrueTraceDemo#2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(screen.getByText("Select Organization")).toBeTruthy());
    expect(screen.getByText("Demo Brand")).toBeTruthy();
    fireEvent.click(screen.getByText("Platform Operations Console"));

    await waitFor(() => expect(screen.getByText("Platform Governance Console")).toBeTruthy());
    expect(screen.getByText("Platform Staff")).toBeTruthy();
  });

  it("handles multi-company SELECT_COMPANY flow, Platform Admin RBAC nav, and suspended read-only banner", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "ops-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000901",
            email: "ops@productensure.local",
            phone: null,
            platform_role: "PLATFORM_OPS",
          },
          active_company: null,
        });
      }
      if (url.includes("/api/v1/admin/companies")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/admin");
    await waitFor(() => expect(screen.getByText("Platform Governance Console")).toBeTruthy());
    expect(screen.getByText("Audit Logs")).toBeTruthy();
    expect(screen.queryByText("Platform Staff")).toBeNull();

    cleanup();

    const suspendedMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "mfr-susp-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000902",
            email: "mfr@company.example",
            phone: null,
            platform_role: "NONE",
          },
          active_company: {
            id: "00000000-0000-0000-0000-000000000801",
            name: "Suspended Brand",
            type: "MANUFACTURER",
            status: "SUSPENDED",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "00000000-0000-0000-0000-000000000801",
          name: "Suspended Brand",
          type: "MANUFACTURER",
          gstin: null,
          primary_category_id: null,
          city: "Mumbai",
          state: "Maharashtra",
          status: "SUSPENDED",
          my_role: "COMPANY_ADMIN",
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", suspendedMock);

    renderWithRoute("/manufacturer");
    await waitFor(() =>
      expect(screen.getByText("Company Account Suspended (Read-Only Mode)")).toBeTruthy(),
    );
  });

  it("displays Dev Mode Invite Activation Link banner when Super Admin creates a Manufacturer", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "sa-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000950",
            email: "admin@productensure.local",
            phone: null,
            platform_role: "SUPER_ADMIN",
          },
          active_company: null,
        });
      }
      if (url.includes("/api/v1/admin/companies") && init?.method === "POST") {
        return jsonResponse(
          {
            id: "00000000-0000-0000-0000-000000000777",
            name: "New Brand Co",
            type: "MANUFACTURER",
            gstin: null,
            primary_category_id: null,
            city: "Mumbai",
            state: "Maharashtra",
            status: "ACTIVE",
            created_at: "2026-12-03T10:00:00Z",
            updated_at: "2026-12-03T10:00:00Z",
            dev_invite_url: "http://127.0.0.1:5173/reset-password?token=inv-mfr-xyz",
          },
          201,
        );
      }
      if (url.includes("/api/v1/admin/companies")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/admin/companies");
    await waitFor(() => expect(screen.getByText("Registered Companies")).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "+ Create Company" }));
    fireEvent.change(screen.getByLabelText(/Company Name/i), {
      target: { value: "New Brand Co" },
    });
    fireEvent.change(screen.getByLabelText(/Initial Company Admin Email/i), {
      target: { value: "owner@newbrand.local" },
    });
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "KYB approved" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Company" }));

    await waitFor(() => expect(screen.getByTestId("dev-invite-banner")).toBeTruthy());
    expect(
      screen.getByText("http://127.0.0.1:5173/reset-password?token=inv-mfr-xyz"),
    ).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open Activation Page" })).toBeTruthy();
  });
});
