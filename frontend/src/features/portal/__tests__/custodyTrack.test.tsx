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
    <MemoryRouter
      initialEntries={[initialEntry]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <AuthProvider>
        <AppRouter />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("Dynamic Canonical Custody Track", () => {
  beforeEach(() => {
    clearAccessToken();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("loads live custody track counts for Manufacturer, highlights MFR, and refreshes on demand", async () => {
    let callCount = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-token" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u1", email: "mfr@example.com", phone: null, platform_role: "NONE" },
          active_company: {
            id: "c-mfr",
            name: "Acme Pharma",
            type: "MANUFACTURER",
            role: "COMPANY_ADMIN",
            status: "ACTIVE",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "c-mfr",
          name: "Acme Pharma",
          type: "MANUFACTURER",
          gstin: null,
          primary_category_id: null,
          city: "Mumbai",
          state: "MH",
          status: "ACTIVE",
          my_role: "COMPANY_ADMIN",
        });
      }
      if (url.endsWith("/api/v1/custody-track")) {
        callCount += 1;
        return jsonResponse({
          company_id: "c-mfr",
          company_type: "MANUFACTURER",
          manufacturer: callCount === 1 ? 120 : 100,
          distributor: callCount === 1 ? 45 : 65,
          supplier: 20,
          dealer: 10,
          retailer: 15,
          customer: 30,
          in_transit: 5,
          total_units: 245,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });

    renderWithRoute("/manufacturer");

    await waitFor(() => {
      expect(screen.getByText("120 units")).toBeTruthy();
    });
    expect(screen.getByText("45 units")).toBeTruthy();
    expect(screen.getByText("30 units")).toBeTruthy();
    expect(screen.getByText("5 in transit")).toBeTruthy();

    const currentNodes = document.querySelectorAll('.chain-node.current');
    expect(currentNodes).toHaveLength(1);
    expect(currentNodes[0]?.textContent).toContain("CUS");
    expect(document.querySelectorAll('.chain-conn.completed')).toHaveLength(5);

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => {
      expect(screen.getByText("100 units")).toBeTruthy();
      expect(screen.getByText("65 units")).toBeTruthy();
    });
  });

  it("loads live tenant-scoped custody track counts for Distributor and highlights DST", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-token" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u2", email: "dst@example.com", phone: null, platform_role: "NONE" },
          active_company: {
            id: "c-dst",
            name: "Metro Distributors",
            type: "DISTRIBUTOR",
            role: "MANAGER",
            status: "ACTIVE",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "c-dst",
          name: "Metro Distributors",
          type: "DISTRIBUTOR",
          gstin: null,
          primary_category_id: null,
          city: "Delhi",
          state: "DL",
          status: "ACTIVE",
          my_role: "MANAGER",
        });
      }
      if (url.endsWith("/api/v1/custody-track")) {
        return jsonResponse({
          company_id: "c-dst",
          company_type: "DISTRIBUTOR",
          manufacturer: 80,
          distributor: 50,
          supplier: 18,
          dealer: 12,
          retailer: 0,
          customer: 0,
          in_transit: 4,
          total_units: 80,
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });

    renderWithRoute("/custody");

    await waitFor(() => {
      expect(screen.getByText("80 units")).toBeTruthy();
    });
    expect(screen.getByText("50 units")).toBeTruthy();
    expect(screen.getByText("18 units")).toBeTruthy();
    expect(screen.getByText("12 units")).toBeTruthy();
    expect(screen.getByText("4 in transit")).toBeTruthy();

    const activeNodes = document.querySelectorAll('.chain-node.current');
    expect(activeNodes).toHaveLength(1);
    expect(activeNodes[0]?.textContent).toContain("DLR");
    const conns = Array.from(document.querySelectorAll('.chain-conn'));
    expect(conns.map((el) => el.classList.contains('completed'))).toEqual([
      true,
      true,
      true,
      false,
      false,
    ]);
  });

  it("shows in-transit connector and preserves workspace switching after page reload", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-token" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u3", email: "multi@example.com", phone: null, platform_role: "NONE" },
          active_company: {
            id: "c-rtl",
            name: "City Pharmacy",
            type: "RETAILER",
            role: "COMPANY_ADMIN",
            status: "ACTIVE",
          },
          memberships: [
            {
              company_id: "c-rtl",
              company_name: "City Pharmacy",
              company_type: "RETAILER",
              role: "COMPANY_ADMIN",
            },
            {
              company_id: "c-dst",
              company_name: "Metro Distributors",
              company_type: "DISTRIBUTOR",
              role: "MANAGER",
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "c-rtl",
          name: "City Pharmacy",
          type: "RETAILER",
          gstin: null,
          primary_category_id: null,
          city: "Pune",
          state: "MH",
          status: "ACTIVE",
          my_role: "COMPANY_ADMIN",
        });
      }
      if (url.endsWith("/api/v1/custody-track")) {
        return jsonResponse({
          company_id: "c-rtl",
          company_type: "RETAILER",
          manufacturer: 0,
          distributor: 0,
          supplier: 0,
          dealer: 0,
          retailer: 0,
          customer: 0,
          in_transit: 7,
          total_units: 0,
          in_transit_legs: [{ from_tier: "dealer", to_tier: "retailer", quantity: 7 }],
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });

    renderWithRoute("/retailer");

    await waitFor(() => {
      expect(screen.getByText("7 in transit")).toBeTruthy();
    });
    const conns = Array.from(document.querySelectorAll('.chain-conn'));
    expect(conns.map((el) => el.classList.contains('in-transit'))).toEqual([
      false,
      false,
      false,
      true,
      false,
    ]);
    expect(screen.getByRole("button", { name: "Switch Company" })).toBeTruthy();
  });

  it("highlights the dispatched leg connector even when upstream tiers already have accepted counts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-token" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u4", email: "dst2@example.com", phone: null, platform_role: "NONE" },
          active_company: {
            id: "c-dst2",
            name: "Metro Distributors",
            type: "DISTRIBUTOR",
            role: "MANAGER",
            status: "ACTIVE",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "c-dst2",
          name: "Metro Distributors",
          type: "DISTRIBUTOR",
          gstin: null,
          primary_category_id: null,
          city: "Delhi",
          state: "DL",
          status: "ACTIVE",
          my_role: "MANAGER",
        });
      }
      if (url.endsWith("/api/v1/custody-track")) {
        return jsonResponse({
          company_id: "c-dst2",
          company_type: "DISTRIBUTOR",
          manufacturer: 10,
          distributor: 0,
          supplier: 0,
          dealer: 0,
          retailer: 0,
          customer: 0,
          in_transit: 10,
          total_units: 10,
          in_transit_legs: [{ from_tier: "distributor", to_tier: "supplier", quantity: 10 }],
          stage_batches: [
            {
              stage: "manufacturer",
              batch_id: "b-1",
              batch_number: "BATCH-2026-01",
              dispatched_units: 10,
              total_units: 10,
            },
            {
              stage: "distributor",
              batch_id: "b-1",
              batch_number: "BATCH-2026-01",
              dispatched_units: 10,
              total_units: 10,
            },
          ],
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });

    renderWithRoute("/custody");

    await waitFor(() => {
      expect(screen.getByText("10 in transit")).toBeTruthy();
    });
    const currentNodes = document.querySelectorAll('.chain-node.current');
    expect(currentNodes).toHaveLength(1);
    expect(currentNodes[0]?.textContent).toContain("DST");

    expect(screen.getAllByText("BATCH-2026-01")).toHaveLength(2);
    expect(screen.getAllByText("10/10")).toHaveLength(2);

    const conns = Array.from(document.querySelectorAll('.chain-conn'));
    expect(conns.map((el) => el.classList.contains('completed'))).toEqual([
      true,
      false,
      false,
      false,
      false,
    ]);
    expect(conns.map((el) => el.classList.contains('in-transit'))).toEqual([
      false,
      true,
      false,
      false,
      false,
    ]);
  });

  it("defaults the batch dropdown to the latest shipment batch and reloads on selection change", async () => {
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-token" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u5", email: "dst3@example.com", phone: null, platform_role: "NONE" },
          active_company: {
            id: "c-dst3",
            name: "Metro Distributors",
            type: "DISTRIBUTOR",
            role: "MANAGER",
            status: "ACTIVE",
          },
        });
      }
      if (url.endsWith("/api/v1/companies/current")) {
        return jsonResponse({
          id: "c-dst3",
          name: "Metro Distributors",
          type: "DISTRIBUTOR",
          gstin: null,
          primary_category_id: null,
          city: "Delhi",
          state: "DL",
          status: "ACTIVE",
          my_role: "MANAGER",
        });
      }
      if (url.includes("/api/v1/custody-track")) {
        requestedUrls.push(url);
        const isOlder = url.includes("batch_id=b-older");
        const isAll = url.includes("all_batches=true");
        return jsonResponse({
          company_id: "c-dst3",
          company_type: "DISTRIBUTOR",
          manufacturer: isAll ? 30 : isOlder ? 20 : 10,
          distributor: isAll ? 15 : isOlder ? 10 : 5,
          supplier: 0,
          dealer: 0,
          retailer: 0,
          customer: 0,
          in_transit: 0,
          total_units: isAll ? 30 : isOlder ? 20 : 10,
          selected_batch_id: isAll ? null : isOlder ? "b-older" : "b-latest",
          batches: [
            { batch_id: "b-latest", batch_number: "BATCH-NEW" },
            { batch_id: "b-older", batch_number: "BATCH-OLD" },
          ],
          in_transit_legs: [],
          stage_batches: [],
        });
      }
      return jsonResponse({ items: [], next_cursor: null });
    });

    renderWithRoute("/custody");

    const select = (await screen.findByLabelText("Select batch")) as HTMLSelectElement;
    expect(select.value).toBe("b-latest");
    expect(screen.getByText("10 units")).toBeTruthy();

    fireEvent.change(select, { target: { value: "b-older" } });
    await waitFor(() => {
      expect(screen.getByText("20 units")).toBeTruthy();
    });
    expect(requestedUrls.some((u) => u.endsWith("/api/v1/custody-track?batch_id=b-older"))).toBe(true);

    fireEvent.change(select, { target: { value: "ALL" } });
    await waitFor(() => {
      expect(screen.getByText("30 units")).toBeTruthy();
    });
    expect(requestedUrls.some((u) => u.endsWith("/api/v1/custody-track?all_batches=true"))).toBe(true);
  });
});
