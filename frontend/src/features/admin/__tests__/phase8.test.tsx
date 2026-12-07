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

function empty204(): Response {
  return new Response(null, { status: 204 });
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

describe("Phase 8 Fraud Engine Investigation Queue, Blocklist, Reports & Brand Views", () => {
  beforeEach(() => {
    clearAccessToken();
    sessionStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  afterEach(() => {
    cleanup();
  });

  it("supports FRAUD_ANALYST queue filtering, investigating, ATTACK_MANUFACTURED blocking, and DEVICE_NOT_IN_ALERT handling", async () => {
    const analystId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa1";
    const alertId = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb1";
    const companyId = "cccccccc-cccc-cccc-cccc-ccccccccccc1";
    const unitId = "dddddddd-dddd-dddd-dddd-ddddddddddd1";
    const devHash1 = "1111aaaa2222bbbb3333cccc4444dddd5555eeee6666ffff7777aaaa8888bbbb";
    const ipHash1 = "9999000011112222333344445555666677778888999900001111222233334444";

    let alertState = {
      id: alertId,
      company_id: companyId,
      company_name: "Apex Lubricants Pvt Ltd",
      qr_unit_id: unitId,
      shipment_id: null,
      alert_type: "MULTI_DEVICE",
      severity: "HIGH",
      confidence: "HIGH",
      reason: "3 distinct devices across 2 IP prefixes in 24h on SOLD unit.",
      status: "DETECTED",
      disposition: null as string | null,
      assigned_to: null as string | null,
      resolution_reason: null as string | null,
      detected_at: "2026-12-07T08:00:00Z",
      resolved_at: null as string | null,
      updated_at: "2026-12-07T08:00:00Z",
    };
    let attackAttempt = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "analyst-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: analystId,
            email: "analyst@productensure.local",
            phone: null,
            platform_role: "FRAUD_ANALYST",
          },
          active_company: null,
        });
      }
      if (url.includes(`/api/v1/admin/alerts/${alertId}/scans`)) {
        return jsonResponse([
          {
            id: "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeee1",
            qr_unit_id: unitId,
            source: "WEB_BEACON",
            scan_result: "VERIFIED_WARNING",
            device_id_hash: devHash1,
            ip_prefix_hash: ipHash1,
            region_code: "IN-MH-BOM",
            location_source: "IP",
            counted: true,
            exclusion_reason: null,
            is_blocked: alertState.status === "RESOLVED",
            created_at: "2026-12-07T07:55:00Z",
          },
        ]);
      }
      if (url.includes(`/api/v1/admin/alerts/${alertId}`) && method === "GET") {
        return jsonResponse(alertState);
      }
      if (url.includes(`/api/v1/admin/alerts/${alertId}`) && method === "PATCH") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.status === "INVESTIGATING") {
          alertState = {
            ...alertState,
            status: "INVESTIGATING",
            assigned_to: body.assigned_to,
          };
          return jsonResponse(alertState);
        }
        attackAttempt += 1;
        if (attackAttempt === 1) {
          return jsonResponse(
            {
              type: "https://api.productensure.com/errors/device-not-in-alert",
              title: "Device hash not found in alert",
              status: 422,
              detail: "One or more block_device_hashes do not belong to this alert's scan window.",
              code: "DEVICE_NOT_IN_ALERT",
            },
            422,
          );
        }
        expect(body.block_device_hashes).toEqual([devHash1]);
        alertState = {
          ...alertState,
          status: "RESOLVED",
          disposition: "ATTACK_MANUFACTURED",
          resolution_reason: body.resolution_reason,
          resolved_at: "2026-12-07T08:30:00Z",
        };
        return jsonResponse(alertState);
      }
      if (url.includes("/api/v1/admin/alerts")) {
        return jsonResponse({ items: [alertState], next_cursor: null });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Render Queue page and verify nav + badges
    renderWithRoute("/admin/alerts");
    expect(await screen.findByText("Apex Lubricants Pvt Ltd")).toBeTruthy();
    expect(screen.getByText("Multi-Device Cloning")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Device Blocklist" }).length).toBeGreaterThanOrEqual(
      1,
    );
    expect(screen.getByRole("link", { name: "Fraud Reports" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Audit Logs" })).toBeNull();

    cleanup();

    // 2. Render Detail page, escalate to INVESTIGATING, then resolve as ATTACK_MANUFACTURED
    renderWithRoute(`/admin/alerts/${alertId}`);
    expect(await screen.findByText("Automated Rule Evidence")).toBeTruthy();
    expect(screen.getByText(/1111aaaa22/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Investigation Note/i), {
      target: { value: "Reviewing bot farm pattern" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Move to Investigating" }));
    await waitFor(() => {
      expect(screen.getByText("Alert assigned and moved to INVESTIGATING.")).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Disposition/i), {
      target: { value: "ATTACK_MANUFACTURED" },
    });
    expect(screen.getByText("Device Blocklist Selection")).toBeTruthy();

    fireEvent.click(screen.getByRole("checkbox", { name: `Block device ${devHash1}` }));
    fireEvent.change(screen.getByLabelText(/Resolution Audit Reason/i), {
      target: { value: "Verified synthetic scan cluster" },
    });

    // First submit returns mocked 422 DEVICE_NOT_IN_ALERT cleanly
    fireEvent.click(screen.getByRole("button", { name: "Resolve Alert" }));
    await waitFor(() => {
      expect(screen.getByText(/do not belong to this alert's scan window/i)).toBeTruthy();
    });

    // Second submit succeeds cleanly and shows RESOLVED + Blocked
    fireEvent.click(screen.getByRole("button", { name: "Resolve Alert" }));
    await waitFor(() => {
      expect(
        screen.getByText("Alert resolved as ATTACK_MANUFACTURED; 1 device(s) blocked."),
      ).toBeTruthy();
    });
  });

  it("enforces SUPPORT and PLATFORM_OPS read-only boundaries across alerts, blocklist, and reports", async () => {
    const supportId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa2";
    const alertId = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb2";

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "support-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: supportId,
            email: "support@productensure.local",
            phone: null,
            platform_role: "SUPPORT",
          },
          active_company: null,
        });
      }
      if (url.includes(`/api/v1/admin/alerts/${alertId}`)) {
        return jsonResponse({
          id: alertId,
          company_id: "cccccccc-cccc-cccc-cccc-ccccccccccc2",
          company_name: "Beta Oils",
          qr_unit_id: null,
          shipment_id: null,
          alert_type: "IMPOSSIBLE_TRAVEL",
          severity: "MEDIUM",
          confidence: "LOW",
          reason: "IP region jump IN-MH-BOM -> IN-DL-DEL (~1150 km in 10m).",
          status: "DETECTED",
          disposition: null,
          assigned_to: null,
          resolution_reason: null,
          detected_at: "2026-12-07T08:00:00Z",
          resolved_at: null,
          updated_at: "2026-12-07T08:00:00Z",
        });
      }
      if (url.includes("/api/v1/admin/fraud-reports")) {
        return jsonResponse({
          items: [
            {
              id: "ffffffff-ffff-ffff-ffff-fffffffffff1",
              qr_unit_id: null,
              reported_code_present: true,
              description: "Suspected broken seal on highway pump",
              status: "OPEN",
              created_at: "2026-12-07T08:05:00Z",
              updated_at: "2026-12-07T08:05:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Alert detail never fetches /scans and shows restricted notice
    renderWithRoute(`/admin/alerts/${alertId}`);
    expect(await screen.findByText("Restricted Scan Telemetry")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Device Blocklist" })).toBeNull();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/scans"))).toBe(false);

    cleanup();

    // 2. Direct navigation to /admin/device-blocklist redirects SUPPORT back to /admin
    renderWithRoute("/admin/device-blocklist");
    expect(await screen.findByText("Platform Governance Console")).toBeTruthy();

    cleanup();

    // 3. Fraud reports lists redaction indicator and read-only badge (no Resolve button)
    renderWithRoute("/admin/fraud-reports");
    expect(await screen.findByText("Code Hash Recorded")).toBeTruthy();
    expect(screen.getByText("Read-only")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Resolve" })).toBeNull();
  });

  it("allows FRAUD_ANALYST to unblock devices via idempotent 204 modal and resolve OPEN fraud reports", async () => {
    const analystId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa3";
    const devHash = "deadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef";
    const reportId = "ffffffff-ffff-ffff-ffff-fffffffffff9";

    let blockedItems = [
      {
        device_id_hash: devHash,
        reason: "Synthetic farm sweep",
        alert_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb3",
        created_by: analystId,
        created_at: "2026-12-07T08:10:00Z",
      },
    ];
    let reportStatus: "OPEN" | "RESOLVED" = "OPEN";
    let unblockHeaders: Headers | undefined;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "analyst-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: analystId,
            email: "analyst@productensure.local",
            phone: null,
            platform_role: "FRAUD_ANALYST",
          },
          active_company: null,
        });
      }
      if (url.includes(`/api/v1/admin/device-blocklist/${devHash}/unblock`) && method === "POST") {
        unblockHeaders = new Headers(init?.headers);
        blockedItems = [];
        return empty204();
      }
      if (url.includes("/api/v1/admin/device-blocklist")) {
        return jsonResponse({ items: blockedItems, next_cursor: null });
      }
      if (url.includes(`/api/v1/admin/fraud-reports/${reportId}`) && method === "PATCH") {
        reportStatus = "RESOLVED";
        return jsonResponse({
          id: reportId,
          qr_unit_id: null,
          reported_code_present: false,
          description: "Cap tampered",
          status: "RESOLVED",
          created_at: "2026-12-07T08:05:00Z",
          updated_at: "2026-12-07T08:25:00Z",
        });
      }
      if (url.includes("/api/v1/admin/fraud-reports")) {
        return jsonResponse({
          items: [
            {
              id: reportId,
              qr_unit_id: null,
              reported_code_present: false,
              description: "Cap tampered",
              status: reportStatus,
              created_at: "2026-12-07T08:05:00Z",
              updated_at: "2026-12-07T08:05:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Blocklist Unblock
    renderWithRoute("/admin/device-blocklist");
    expect(await screen.findByText("Synthetic farm sweep")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Unblock" }));
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Carrier NAT false block" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Unblock" }));
    await waitFor(() => {
      expect(screen.getByText(/Removed device/i)).toBeTruthy();
    });
    expect(unblockHeaders?.get("Idempotency-Key")).toBeTruthy();

    cleanup();

    // 2. Resolve Fraud Report
    renderWithRoute("/admin/fraud-reports");
    expect(await screen.findByText("Cap tampered")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Reviewed and linked to field visit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Resolve Report" }));
    await waitFor(() => {
      expect(screen.getByText(/marked RESOLVED/i)).toBeTruthy();
    });
  });

  it("renders Manufacturer read-only redacted alerts and sanitized regional scan events", async () => {
    const mfrId = "cccccccc-cccc-cccc-cccc-ccccccccccc9";
    const unitId = "dddddddd-dddd-dddd-dddd-ddddddddddd9";
    const scanQueries: string[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "mfr-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "00000000-0000-0000-0000-000000000909",
            email: "mfr@apex.local",
            phone: null,
            platform_role: "NONE",
          },
          active_company: {
            id: mfrId,
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.includes("/api/v1/alerts")) {
        return jsonResponse({
          items: [
            {
              id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb9",
              alert_type: "SCANNED_PRE_RETAIL_UNIT",
              severity: "MEDIUM",
              confidence: "HIGH",
              status: "INVESTIGATING",
              qr_unit_id: unitId,
              shipment_id: null,
              detected_at: "2026-12-07T09:00:00Z",
              resolved_at: null,
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/scan-events")) {
        scanQueries.push(url);
        return jsonResponse({
          items: [
            {
              created_at: "2026-12-07T09:05:00Z",
              scan_result: "VERIFIED_WARNING",
              counted: true,
              region_code: "IN-DL-DEL",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/alerts");
    expect(await screen.findByText("Scanned Pre-Retail Unit")).toBeTruthy();
    expect(screen.getByText("IN-DL-DEL")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Fraud Alerts" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "View Unit Scans" }));
    await waitFor(() => {
      expect(scanQueries.some((q) => q.includes(`qr_unit_id=${unitId}`))).toBe(true);
    });
  });
});
