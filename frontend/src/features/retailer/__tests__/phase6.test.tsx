import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearAccessToken } from "../../../lib/auth";
import { AppRouter } from "../../../router";
import { AuthProvider } from "../../auth/AuthContext";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function problemResponse(code: string, title: string, detail: string, status: number): Response {
  return new Response(
    JSON.stringify({
      type: `https://api.productensure.com/problems/${code.toLowerCase()}`,
      title,
      status,
      code,
      detail,
    }),
    {
      status,
      headers: { "content-type": "application/problem+json" },
    },
  );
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

const RETAILER_ME = {
  user: {
    id: "00000000-0000-0000-0000-000000000701",
    email: "cashier@kailashmart.local",
    phone: null,
    platform_role: "NONE",
  },
  active_company: {
    id: "00000000-0000-0000-0000-000000000601",
    name: "Kailash Auto Spares & Mart",
    type: "RETAILER",
    status: "ACTIVE",
    role: "STAFF",
  },
};

describe("Phase 6 Retailer POS Scan-to-Sell, Sales History & Mobile Drawer", () => {
  beforeEach(() => {
    clearAccessToken();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("handles POS scan-to-sell normalization, SOLD receipt, and distinct ALREADY_SOLD/REVOKED/BRAND_LINK_SUSPENDED/NOT_IN_INVENTORY alerts", async () => {
    const compactSell = "1.SELLCODE123456789012.SELLSIG12345678901234";
    const fullUrlSell = `https://verify.productensure.com/v/${compactSell}`;
    const compactDup = "1.DUPCODE1234567890123.DUPSIG123456789012345";
    const compactRev = "1.REVCODE1234567890123.REVSIG123456789012345";
    const compactSusp = "1.SUSPCODE123456789012.SUSPSIG12345678901234";
    const compactMissing = "1.MISSCODE123456789012.MISSSIG12345678901234";

    const soldBodies: Array<{ qr_code: string; idemKey: string | null }> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "rtl-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse(RETAILER_ME);
      }
      if (url.endsWith("/api/v1/sales") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { qr_code: string };
        const headers = init?.headers as Record<string, string> | undefined;
        const idemKey =
          headers?.["Idempotency-Key"] ?? headers?.["idempotency-key"] ?? null;
        soldBodies.push({ qr_code: body.qr_code, idemKey });

        if (body.qr_code === compactSell) {
          return jsonResponse(
            {
              id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
              qr_unit_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
              sold_by: RETAILER_ME.user.id,
              sold_by_email: RETAILER_ME.user.email,
              sold_at: "2026-12-07T06:00:00Z",
              brand: { id: "brand-1", name: "Apex Lubricants Pvt Ltd" },
              batch: { id: "batch-1", batch_number: "BATCH-2026-12", exp_date: "2028-02-23" },
              product: {
                id: "prod-1",
                name: "Apex Synth 5W-30",
                sku: "APEX-5W30-1L",
                pack_size: "1L",
                mrp: "599.00",
              },
            },
            201,
          );
        }
        if (body.qr_code === compactDup) {
          return problemResponse(
            "ALREADY_SOLD",
            "Already sold",
            "Unit was already sold at POS.",
            409,
          );
        }
        if (body.qr_code === compactRev) {
          return problemResponse(
            "UNIT_REVOKED",
            "Unit revoked",
            "Unit or batch has been revoked.",
            409,
          );
        }
        if (body.qr_code === compactSusp) {
          return problemResponse(
            "BRAND_LINK_SUSPENDED",
            "Brand link suspended",
            "Brand authorization is currently suspended.",
            403,
          );
        }
        if (body.qr_code === compactMissing) {
          return problemResponse(
            "UNIT_NOT_IN_INVENTORY",
            "Unit not in inventory",
            "Unit is not held as AT_RETAILER.",
            409,
          );
        }
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/retailer/pos");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Point of Sale Checkout" })).toBeTruthy(),
    );

    const scanInput = screen.getByLabelText("QR Verify URL or Compact Payload");
    fireEvent.change(scanInput, { target: { value: fullUrlSell } });
    fireEvent.click(screen.getByRole("button", { name: "Complete Sale" }));

    await waitFor(() =>
      expect(screen.getByText("Sale Recorded & Unit Locked (SOLD)")).toBeTruthy(),
    );
    expect(soldBodies[0]?.qr_code).toBe(compactSell);
    expect(soldBodies[0]?.idemKey).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
    );
    expect(screen.getAllByText(/Apex Synth 5W-30/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/BATCH-2026-12/).length).toBeGreaterThan(0);

    // Trigger 409 ALREADY_SOLD via Enter key (USB/HID behavior)
    fireEvent.change(scanInput, { target: { value: compactDup } });
    fireEvent.keyDown(scanInput, { key: "Enter", shiftKey: false });
    await waitFor(() =>
      expect(screen.getByText("Already Sold — Duplicate Checkout Blocked")).toBeTruthy(),
    );

    // Trigger 409 UNIT_REVOKED
    fireEvent.change(scanInput, { target: { value: compactRev } });
    fireEvent.click(screen.getByRole("button", { name: "Complete Sale" }));
    await waitFor(() =>
      expect(screen.getByText("Recalled / Revoked Unit — Do Not Sell")).toBeTruthy(),
    );

    // Trigger 403 BRAND_LINK_SUSPENDED
    fireEvent.change(scanInput, { target: { value: compactSusp } });
    fireEvent.click(screen.getByRole("button", { name: "Complete Sale" }));
    await waitFor(() => expect(screen.getByText("Brand Authorization Blocked")).toBeTruthy());

    // Trigger 409 UNIT_NOT_IN_INVENTORY + Incoming Shipments helper link
    fireEvent.change(scanInput, { target: { value: compactMissing } });
    fireEvent.click(screen.getByRole("button", { name: "Complete Sale" }));
    await waitFor(() => expect(screen.getByText("Unit Not in Shop Inventory")).toBeTruthy());
    expect(screen.getByRole("link", { name: "Check Incoming Shipments" })).toBeTruthy();
  });

  it("filters SalesHistoryPage by date range and loads paginated cursor results", async () => {
    const requestedUrls: string[] = [];

    const saleRow1 = {
      id: "11111111-1111-1111-1111-111111111111",
      qr_unit_id: "u-111111111111",
      sold_by: RETAILER_ME.user.id,
      sold_by_email: RETAILER_ME.user.email,
      sold_at: "2026-12-07T09:15:00Z",
      brand: { id: "brand-1", name: "Apex Lubricants Pvt Ltd" },
      batch: { id: "batch-1", batch_number: "BATCH-DEC-01", exp_date: "2028-01-01" },
      product: {
        id: "prod-1",
        name: "Apex CNG 15W-40",
        sku: "APEX-CNG-4L",
        pack_size: "4L",
        mrp: "1200.00",
      },
    };
    const saleRow2 = {
      id: "22222222-2222-2222-2222-222222222222",
      qr_unit_id: "u-222222222222",
      sold_by: RETAILER_ME.user.id,
      sold_by_email: RETAILER_ME.user.email,
      sold_at: "2026-12-06T14:20:00Z",
      brand: { id: "brand-2", name: "Veloce Fluids" },
      batch: { id: "batch-2", batch_number: "VEL-2026-09", exp_date: "2028-06-30" },
      product: {
        id: "prod-2",
        name: "Veloce DOT4 Brake Fluid",
        sku: "VEL-DOT4-500",
        pack_size: "500ml",
        mrp: "350.00",
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "rtl-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse(RETAILER_ME);
      }
      if (url.startsWith("/api/v1/sales")) {
        requestedUrls.push(url);
        if (url.includes("from=2026-12-07")) {
          return jsonResponse({ items: [saleRow1], next_cursor: null });
        }
        if (url.includes("cursor=page-2-tok")) {
          return jsonResponse({ items: [saleRow2], next_cursor: null });
        }
        return jsonResponse({ items: [saleRow1], next_cursor: "page-2-tok" });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/retailer/sales");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Retailer Sales History" })).toBeTruthy(),
    );
    expect(screen.getByText("Apex CNG 15W-40")).toBeTruthy();

    // Load next page via cursor
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(screen.getByText("Veloce DOT4 Brake Fluid")).toBeTruthy());

    // Apply date range filter
    fireEvent.change(screen.getByLabelText("From Date"), { target: { value: "2026-12-07" } });
    fireEvent.change(screen.getByLabelText("To Date"), { target: { value: "2026-12-07" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply Date Filter" }));

    await waitFor(() =>
      expect(
        requestedUrls.some((u) => u.includes("from=2026-12-07") && u.includes("to=2026-12-07")),
      ).toBe(true),
    );
    await waitFor(() => expect(screen.queryByText("Veloce DOT4 Brake Fluid")).toBeNull());
  });

  it("supports mobile 375px drawer toggle and exposes POS/Sales routes for retailers while blocking manufacturers", async () => {
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 375 });
    Object.defineProperty(window, "innerHeight", { writable: true, configurable: true, value: 812 });

    let activeType: "RETAILER" | "MANUFACTURER" = "RETAILER";

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "portal-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse(
          activeType === "RETAILER"
            ? RETAILER_ME
            : {
                user: RETAILER_ME.user,
                active_company: {
                  id: "00000000-0000-0000-0000-000000000101",
                  name: "Apex Lubricants Pvt Ltd",
                  type: "MANUFACTURER",
                  status: "ACTIVE",
                  role: "COMPANY_ADMIN",
                },
              },
        );
      }
      if (url.includes("/api/v1/companies/")) {
        return jsonResponse({
          id: RETAILER_ME.active_company.id,
          name: RETAILER_ME.active_company.name,
          type: activeType,
          status: "ACTIVE",
          my_role: "STAFF",
          member_count: 3,
          city: "Pune",
          state: "Maharashtra",
          gstin: null,
          active_brand_links: 2,
          pending_brand_links: 0,
          created_at: "2026-12-01T10:00:00Z",
        });
      }
      if (url.includes("/api/v1/stock-360")) {
        return jsonResponse({
          brand_company_id: "00000000-0000-0000-0000-000000000101",
          total_units: 0,
          manufactured: 0,
          in_transit: 0,
          at_distributor: 0,
          at_supplier: 0,
          at_dealer: 0,
          at_retailer: 0,
          sold: 0,
          missing: 0,
          revoked: 0,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/retailer");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Kailash Auto Spares & Mart" })).toBeTruthy(),
    );

    const sidebar = document.querySelector(".sidebar");
    expect(sidebar?.classList.contains("open")).toBe(false);

    const menuBtn = screen.getByRole("button", { name: "Toggle navigation" });
    fireEvent.click(menuBtn);
    expect(sidebar?.classList.contains("open")).toBe(true);

    expect(screen.getAllByRole("link", { name: "POS Scan-to-Sell" }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "Sales History" }).length).toBeGreaterThan(0);

    fireEvent.click(menuBtn);
    expect(sidebar?.classList.contains("open")).toBe(false);

    // Switch role check: manufacturer hitting /retailer/pos redirects cleanly away to /manufacturer
    cleanup();
    clearAccessToken();
    activeType = "MANUFACTURER";
    renderWithRoute("/retailer/pos");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Apex Lubricants Pvt Ltd" })).toBeTruthy(),
    );
    expect(screen.queryByRole("heading", { name: "Point of Sale Checkout" })).toBeNull();
  });
});
