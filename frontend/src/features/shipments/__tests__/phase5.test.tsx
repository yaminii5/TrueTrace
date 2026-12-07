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

function renderWithRoute(initialEntry: string) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuthProvider>
        <AppRouter />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("Phase 5 Scanner, Dispatch, Accept, Custody Inventory, and Stock 360 UI", () => {
  beforeEach(() => {
    clearAccessToken();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("handles DispatchPanel (insufficient 409, QR normalization, dispatch POST), Cancel, Details rejections, and Resolve Lost", async () => {
    let resolvedLost = false;
    let cancelledShip1 = false;
    let capturedDispatchBody: Record<string, unknown> | null = null;
    let capturedResolveReason: string | null = null;

    const mfrCompanyId = "00000000-0000-0000-0000-000000000101";
    const dstCompanyId = "00000000-0000-0000-0000-000000000202";
    const prodId = "00000000-0000-0000-0000-000000000301";
    const batchId = "00000000-0000-0000-0000-000000000401";
    const ship1Id = "11111111-1111-1111-1111-111111111111";
    const ship2Id = "22222222-2222-2222-2222-222222222222";
    const missUnitId = "99999999-9999-9999-9999-999999999999";
    const sampleCompact = "1.ABCDEFGHJKLMNPQRSTUVWX.1234567890ABCDEFGHJK";

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "mfr-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000901",
            email: "mfr@apex.local",
            phone: null,
            platform_role: "NONE",
          },
          active_company: {
            id: mfrCompanyId,
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.includes("/api/v1/partners")) {
        return jsonResponse({
          items: [
            {
              id: "link-1",
              brand_company_id: mfrCompanyId,
              partner: {
                id: dstCompanyId,
                name: "North Star Distributors",
                type: "DISTRIBUTOR",
                city: "Delhi",
                state: "Delhi",
                status: "ACTIVE",
              },
              status: "ACTIVE",
              invited_by_company_id: null,
              approved_at: "2026-12-01T10:00:00Z",
              suspended_at: null,
              created_at: "2026-12-01T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({
          items: [
            {
              id: prodId,
              category_id: "cat-1",
              category_name: "Lubricants",
              sku: "APX-5W30",
              name: "Apex Synthetic 5W-30",
              pack_size: "1L",
              mrp: "850.00",
              description: null,
              consumer_helpline: null,
              created_at: "2026-12-01T10:00:00Z",
              updated_at: "2026-12-01T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({
          items: [
            {
              id: batchId,
              product_id: prodId,
              batch_number: "BATCH-JAN-01",
              mfg_date: "2026-12-01",
              exp_date: "2028-12-01",
              total_units: 100,
              generated_units: 12,
              revoked_at: null,
              revoked_reason: null,
              created_at: "2026-12-01T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.endsWith(`/api/v1/shipments/${ship1Id}/cancel`) && method === "POST") {
        cancelledShip1 = true;
        return jsonResponse({
          id: ship1Id,
          brand: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
          sender: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
          receiver: { id: dstCompanyId, name: "North Star Distributors", type: "DISTRIBUTOR" },
          status: "CANCELLED",
          expected_qty: 5,
          accepted_qty: 0,
          missing_qty: 0,
          dispatched_at: "2026-12-03T10:00:00Z",
          dispatched_by: "u-1",
          accepted_at: null,
          accepted_by: null,
          cancelled_at: "2026-12-04T09:00:00Z",
          created_at: "2026-12-03T10:00:00Z",
        });
      }
      if (url.endsWith(`/api/v1/shipments/${ship2Id}/items/${missUnitId}/resolve-lost`) && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { reason: string };
        capturedResolveReason = body.reason;
        resolvedLost = true;
        return jsonResponse({
          qr_unit_id: missUnitId,
          resolution: "LOST",
          unit_status: "REVOKED",
        });
      }
      if (url.includes(`/api/v1/shipments/${ship2Id}/rejections`)) {
        return jsonResponse({
          items: [
            {
              id: "rej-1",
              reason: "FOREIGN_UNIT",
              scanned_by: "user-dst",
              qr_unit_id: "33333333-3333-3333-3333-333333333333",
              created_at: "2026-12-03T12:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.endsWith(`/api/v1/shipments/${ship2Id}`)) {
        return jsonResponse({
          id: ship2Id,
          brand: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
          sender: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
          receiver: { id: dstCompanyId, name: "North Star Distributors", type: "DISTRIBUTOR" },
          status: "RECEIVED_WITH_DISCREPANCY",
          expected_qty: 10,
          accepted_qty: 9,
          missing_qty: 1,
          dispatched_at: "2026-12-02T10:00:00Z",
          dispatched_by: "u-1",
          accepted_at: "2026-12-03T12:00:00Z",
          accepted_by: "u-2",
          cancelled_at: null,
          created_at: "2026-12-02T10:00:00Z",
          items: [
            {
              qr_unit_id: missUnitId,
              status: "MISSING",
              resolution: resolvedLost ? "LOST" : null,
              resolved_at: resolvedLost ? "2026-12-04T09:10:00Z" : null,
              resolved_by: resolvedLost ? "u-1" : null,
            },
          ],
        });
      }
      if (url.includes("/api/v1/shipments") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        if (body.batch_id) {
          return jsonResponse(
            {
              type: "https://productensure.local/errors/insufficient-units",
              title: "Insufficient Units",
              status: 409,
              detail: "Not enough available units in batch.",
              code: "INSUFFICIENT_UNITS",
              available: 12,
            },
            409,
          );
        }
        capturedDispatchBody = body;
        return jsonResponse(
          {
            id: "44444444-4444-4444-4444-444444444444",
            brand: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
            sender: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
            receiver: { id: dstCompanyId, name: "North Star Distributors", type: "DISTRIBUTOR" },
            status: "DISPATCHED",
            expected_qty: 1,
            accepted_qty: 0,
            missing_qty: 0,
            dispatched_at: "2026-12-04T09:05:00Z",
            dispatched_by: "u-1",
            accepted_at: null,
            accepted_by: null,
            cancelled_at: null,
            created_at: "2026-12-04T09:05:00Z",
            items: [],
          },
          201,
        );
      }
      if (url.includes("/api/v1/shipments")) {
        return jsonResponse({
          items: [
            {
              id: ship1Id,
              brand: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
              sender: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
              receiver: { id: dstCompanyId, name: "North Star Distributors", type: "DISTRIBUTOR" },
              status: cancelledShip1 ? "CANCELLED" : "DISPATCHED",
              expected_qty: 5,
              accepted_qty: 0,
              missing_qty: 0,
              dispatched_at: "2026-12-03T10:00:00Z",
              dispatched_by: "u-1",
              accepted_at: null,
              accepted_by: null,
              cancelled_at: cancelledShip1 ? "2026-12-04T09:00:00Z" : null,
              created_at: "2026-12-03T10:00:00Z",
            },
            {
              id: ship2Id,
              brand: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
              sender: { id: mfrCompanyId, name: "Apex Brand", type: "MANUFACTURER" },
              receiver: { id: dstCompanyId, name: "North Star Distributors", type: "DISTRIBUTOR" },
              status: "RECEIVED_WITH_DISCREPANCY",
              expected_qty: 10,
              accepted_qty: 9,
              missing_qty: 1,
              dispatched_at: "2026-12-02T10:00:00Z",
              dispatched_by: "u-1",
              accepted_at: "2026-12-03T12:00:00Z",
              accepted_by: "u-2",
              cancelled_at: null,
              created_at: "2026-12-02T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/shipments");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Supply Chain Shipments" })).toBeTruthy(),
    );
    await waitFor(() => expect(screen.getByText(/11111111/)).toBeTruthy());

    // Open Dispatch form and trigger 409 INSUFFICIENT_UNITS first
    fireEvent.click(screen.getByRole("button", { name: "+ Dispatch Shipment" }));
    await waitFor(() => expect(screen.getByLabelText(/Downstream Receiver/i)).toBeTruthy());
    await waitFor(() =>
      expect(screen.getByRole("option", { name: /North Star Distributors/ })).toBeTruthy(),
    );

    fireEvent.change(screen.getByLabelText(/Downstream Receiver/i), {
      target: { value: dstCompanyId },
    });
    fireEvent.change(screen.getByLabelText(/Source Batch/i), {
      target: { value: batchId },
    });
    fireEvent.change(screen.getByLabelText(/Quantity \(Units\)/i), {
      target: { value: "50" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Shipment" }));

    await waitFor(() => expect(screen.getByText(/Only 12 unit\(s\) available\./i)).toBeTruthy());

    // Switch to QR scan mode and scan a full verify URL -> normalizes to compact code
    fireEvent.click(screen.getByRole("button", { name: "By Scanned QR Codes" }));
    fireEvent.change(screen.getByLabelText(/Scanned QR Units to Dispatch/i), {
      target: { value: `https://verify.truetrace.local/v/${sampleCompact}` },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Scanned Code(s)" }));
    expect(screen.getByText("Buffered QR Codes (1)")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Create Shipment" }));
    await waitFor(() =>
      expect(screen.getByText(/Dispatched shipment 44444444-4444-4444-4444-444444444444/i)).toBeTruthy(),
    );
    expect(capturedDispatchBody).toEqual({
      receiver_company_id: dstCompanyId,
      qr_codes: [sampleCompact],
    });

    // Cancel DISPATCHED shipment #1
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(screen.getByText(/cancelled and custody restored to sender/i)).toBeTruthy(),
    );

    // Open Details for ship2 -> verify rejections & Resolve Lost
    const detailButtons = screen.getAllByRole("button", { name: "Details" });
    fireEvent.click(detailButtons[1]!);
    await waitFor(() => expect(screen.getByRole("dialog", { name: "Shipment Details" })).toBeTruthy());
    expect(screen.getByText("FOREIGN_UNIT")).toBeTruthy();
    expect(screen.getByText("33333333-3333-3333-3333-333333333333")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Resolve Lost" }));
    await waitFor(() =>
      expect(screen.getByRole("dialog", { name: "Resolve Missing Unit as Lost" })).toBeTruthy(),
    );
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Damaged carton confirmed lost in transit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Resolve Lost" }));

    await waitFor(() => expect(screen.getByText(/resolved as LOST and revoked/i)).toBeTruthy());
    expect(capturedResolveReason).toBe("Damaged carton confirmed lost in transit");
  });

  it("handles AcceptPage sessionStorage buffer, 422 MISSING_NOT_CONFIRMED confirmation, and Idempotency-Key rotation", async () => {
    const rtlId = "00000000-0000-0000-0000-000000000505";
    const shipId = "55555555-5555-5555-5555-555555555555";
    const observedKeys: string[] = [];
    const observedConfirmFlags: boolean[] = [];

    // Pre-seed one buffered scan from previous interrupted session
    sessionStorage.setItem(
      `pe_accept_draft_${shipId}`,
      JSON.stringify({
        codes: ["1.AAAAAAAAAAAAAAAAAAAAAA.BBBBBBBBBBBBBBBBBBBBBB"],
        idempotencyKey: "initial-draft-key-001",
      }),
    );

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "rtl-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "u-rtl",
            email: null,
            phone: "+919800000010",
            platform_role: "NONE",
          },
          active_company: {
            id: rtlId,
            name: "Star Retail",
            type: "RETAILER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.endsWith(`/api/v1/shipments/${shipId}`) && method === "GET") {
        return jsonResponse({
          id: shipId,
          brand: { id: "b-1", name: "Apex Brand", type: "MANUFACTURER" },
          sender: { id: "d-1", name: "City Dealer", type: "DEALER" },
          receiver: { id: rtlId, name: "Star Retail", type: "RETAILER" },
          status: "DISPATCHED",
          expected_qty: 3,
          accepted_qty: 0,
          missing_qty: 0,
          dispatched_at: "2026-12-04T08:00:00Z",
          dispatched_by: "u-d1",
          accepted_at: null,
          accepted_by: null,
          cancelled_at: null,
          created_at: "2026-12-04T08:00:00Z",
          items: [],
        });
      }
      if (url.endsWith(`/api/v1/shipments/${shipId}/accept`) && method === "POST") {
        const headers = new Headers(init?.headers);
        observedKeys.push(headers.get("Idempotency-Key") ?? "");
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          qr_codes: string[];
          confirm_missing: boolean;
        };
        observedConfirmFlags.push(body.confirm_missing);

        if (!body.confirm_missing) {
          return jsonResponse(
            {
              type: "https://productensure.local/errors/missing-not-confirmed",
              title: "Missing Units Not Confirmed",
              status: 422,
              detail: "1 expected unit not scanned.",
              code: "MISSING_NOT_CONFIRMED",
              missing_count: 1,
            },
            422,
          );
        }

        return jsonResponse({
          shipment: {
            id: shipId,
            brand: { id: "b-1", name: "Apex Brand", type: "MANUFACTURER" },
            sender: { id: "d-1", name: "City Dealer", type: "DEALER" },
            receiver: { id: rtlId, name: "Star Retail", type: "RETAILER" },
            status: "RECEIVED_WITH_DISCREPANCY",
            expected_qty: 3,
            accepted_qty: 2,
            missing_qty: 1,
            dispatched_at: "2026-12-04T08:00:00Z",
            dispatched_by: "u-d1",
            accepted_at: "2026-12-04T09:30:00Z",
            accepted_by: "u-rtl",
            cancelled_at: null,
            created_at: "2026-12-04T08:00:00Z",
          },
          summary: { accepted: 2, missing: 1, rejected: 1 },
          items: [
            { qr_unit_id: "u1", status: "ACCEPTED" },
            { qr_unit_id: "u2", status: "ACCEPTED" },
            { qr_unit_id: "u3", status: "MISSING" },
          ],
          rejected: [{ index: 2, reason: "WRONG_STATUS" }],
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute(`/retailer/accept/${shipId}`);
    await waitFor(() => expect(screen.getByText("Accept Incoming Shipment")).toBeTruthy());
    // Buffered scan restored from sessionStorage
    expect(screen.getByText("Buffered QR Codes (1)")).toBeTruthy();

    // Scan another unit
    fireEvent.change(screen.getByLabelText(/Scan Received Labels/i), {
      target: { value: "1.CCCCCCCCCCCCCCCCCCCCCC.DDDDDDDDDDDDDDDDDDDDDD" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Scanned Code(s)" }));
    expect(screen.getByText("Buffered QR Codes (2)")).toBeTruthy();
    expect(sessionStorage.getItem(`pe_accept_draft_${shipId}`)).toContain(
      "1.CCCCCCCCCCCCCCCCCCCCCC.DDDDDDDDDDDDDDDDDDDDDD",
    );

    // First submit returns 422 MISSING_NOT_CONFIRMED -> prompt renders and Idempotency-Key rotates
    fireEvent.click(screen.getByRole("button", { name: "Submit Acceptance" }));
    await waitFor(() => expect(screen.getByText("Unscanned Units Detected")).toBeTruthy());
    expect(observedConfirmFlags).toEqual([false]);
    expect(observedKeys[0]).toBe("initial-draft-key-001");

    // Confirm discrepancy
    fireEvent.click(screen.getByRole("button", { name: /Confirm & Accept With 1 Missing/i }));
    await waitFor(() => expect(screen.getByText("Shipment Accepted with Discrepancy")).toBeTruthy());

    expect(observedConfirmFlags).toEqual([false, true]);
    expect(observedKeys[1]).toBeDefined();
    expect(observedKeys[1]).not.toBe(observedKeys[0]);
    expect((observedKeys[1] ?? "").length).toBeGreaterThan(10);
    expect(screen.getByText("Scan #3: WRONG_STATUS")).toBeTruthy();
    expect(sessionStorage.getItem(`pe_accept_draft_${shipId}`)).toBeNull();
  });

  it("renders Stock360Page custody strip counts and InventoryPage FEFO ordering", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "mfr-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-m", email: "m@apex.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "mfr-1",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      if (url.includes("/api/v1/stock-360")) {
        return jsonResponse({
          brand_company_id: "mfr-1",
          total_units: 205,
          manufactured: 100,
          in_transit: 10,
          at_distributor: 40,
          at_supplier: 30,
          at_dealer: 20,
          at_retailer: 10,
          sold: 5,
          missing: 2,
          revoked: 1,
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/stock-360");
    await waitFor(() => expect(screen.getByText("Stock 360° Custody Visibility")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("100 units")).toBeTruthy());
    expect(screen.getByText("40 units")).toBeTruthy();
    expect(screen.getByText("30 units")).toBeTruthy();
    expect(screen.getByText("20 units")).toBeTruthy();
    expect(screen.getByText("10 units")).toBeTruthy();
    expect(screen.getByText("5 units")).toBeTruthy();

    cleanup();

    const holderFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "dst-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-d", email: "d@north.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "dst-1",
            name: "North Star Distributors",
            type: "DISTRIBUTOR",
            status: "ACTIVE",
            role: "MANAGER",
          },
        });
      }
      if (url.includes("/api/v1/inventory/summary")) {
        return jsonResponse({
          items: [
            {
              brand_id: "mfr-1",
              brand_name: "Apex Brand",
              batch_id: "bat-soon",
              batch_number: "EXP-SOON",
              product_id: "p-1",
              product_sku: "SKU-1",
              product_name: "Oil 1L",
              pack_size: "1L",
              exp_date: "2027-01-01",
              available_qty: 15,
              reserved_qty: 5,
              total_qty: 20,
            },
            {
              brand_id: "mfr-1",
              brand_name: "Apex Brand",
              batch_id: "bat-later",
              batch_number: "EXP-LATER",
              product_id: "p-1",
              product_sku: "SKU-1",
              product_name: "Oil 1L",
              pack_size: "1L",
              exp_date: "2028-06-01",
              available_qty: 25,
              reserved_qty: 0,
              total_qty: 25,
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/inventory")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", holderFetch);

    renderWithRoute("/custody/inventory");
    await waitFor(() => expect(screen.getByText("Custody Inventory (FEFO)")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("EXP-SOON")).toBeTruthy());
    expect(screen.getByText("EXP-LATER")).toBeTruthy();
    expect(screen.getByText("40")).toBeTruthy(); // totalAvailable KPI
  });

  it("populates intermediary brand dropdown via /partners/brands and exposes Admin Resolve Missing Found", async () => {
    const brandId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
    const dstId = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
    const shipId = "cccccccc-cccc-cccc-cccc-cccccccccccc";
    const unitId = "dddddddd-dddd-dddd-dddd-dddddddddddd";

    const dstMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "dst-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-d", email: "d@north.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: dstId,
            name: "North Star Distributors",
            type: "DISTRIBUTOR",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.endsWith("/api/v1/partners/brands")) {
        return jsonResponse([{ brand_company_id: brandId, brand_name: "Apex Lubricants Pvt Ltd" }]);
      }
      if (url.includes("/api/v1/partners")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", dstMock);

    renderWithRoute("/custody/partners");
    await waitFor(() => expect(screen.getByText("Authorized Partner Network")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "+ Add Downstream Partner" }));
    await waitFor(() =>
      expect(
        screen.getAllByRole("option", { name: /Apex Lubricants Pvt Ltd/i }).length,
      ).toBe(2),
    );

    cleanup();

    let resolvedBody: Record<string, unknown> | null = null;
    const opsMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "ops-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "u-ops",
            email: "ops@productensure.local",
            phone: null,
            platform_role: "PLATFORM_OPS",
          },
          active_company: null,
        });
      }
      if (
        url.endsWith(`/api/v1/admin/companies/${brandId}/shipments/${shipId}/items/${unitId}/resolve-found`) &&
        init?.method === "POST"
      ) {
        resolvedBody = JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>;
        return jsonResponse({
          qr_unit_id: unitId,
          resolution: "FOUND",
          unit_status: "AT_RETAILER",
        });
      }
      if (url.includes("/api/v1/admin/companies")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", opsMock);

    renderWithRoute("/admin/companies");
    await waitFor(() => expect(screen.getByText("Registered Companies")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Resolve Missing Found" }));
    await waitFor(() =>
      expect(screen.getByText("Resolve Missing Shipment Unit as Found")).toBeTruthy(),
    );

    fireEvent.change(screen.getByLabelText(/Party Company ID/i), { target: { value: brandId } });
    fireEvent.change(screen.getByLabelText(/Shipment ID \(UUID\)/i), {
      target: { value: shipId },
    });
    fireEvent.change(screen.getByLabelText(/Missing QR Unit ID/i), { target: { value: unitId } });
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Found sealed box in back warehouse" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Resolve Found" }));

    await waitFor(() =>
      expect(screen.getByText(/Resolved missing unit dddddddd-dddd-dddd-dddd-dddddddddddd/i)).toBeTruthy(),
    );
    expect(resolvedBody).toEqual({ reason: "Found sealed box in back warehouse" });
  });
});
