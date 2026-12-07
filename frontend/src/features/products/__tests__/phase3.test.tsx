import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearAccessToken } from "../../../lib/auth";
import type { ProductItem } from "../../../lib/types";
import { AuthProvider } from "../../auth/AuthContext";
import { AppRouter } from "../../../router";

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

describe("Phase 3 Categories, Products, Batches & Units UI", () => {
  beforeEach(() => {
    clearAccessToken();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("allows PLATFORM_OPS to create categories with auto-slug while keeping SUPPORT read-only", async () => {
    const categories = [
      {
        id: "cat-1",
        name: "Lubricants",
        slug: "lubricants",
        description: "Engine oils",
        is_active: true,
        created_at: "2026-12-03T10:00:00Z",
        updated_at: "2026-12-03T10:00:00Z",
      },
    ];

    const opsFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
      if (url.includes("/api/v1/admin/categories") && init?.method === "POST") {
        const created = {
          id: "cat-2",
          name: "Beverages",
          slug: "beverages",
          description: "Bottled drinks",
          is_active: true,
          created_at: "2026-12-03T11:00:00Z",
          updated_at: "2026-12-03T11:00:00Z",
        };
        categories.unshift(created);
        return jsonResponse(created, 201);
      }
      if (url.includes("/api/v1/admin/categories")) {
        return jsonResponse({ items: categories, next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", opsFetch);

    renderWithRoute("/admin/categories");
    await waitFor(() => expect(screen.getByText("Product Categories")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "+ Add Category" }));

    fireEvent.change(screen.getByLabelText(/Category Name/i), {
      target: { value: "Beverages" },
    });
    expect((screen.getByLabelText(/URL Slug/i) as HTMLInputElement).value).toBe("beverages");

    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "New beverage sector" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Category" }));

    await waitFor(() => expect(screen.getByText('Created category "Beverages".')).toBeTruthy());
    cleanup();

    const supFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse({ access_token: "sup-jwt" });
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: {
            id: "u-sup",
            email: "sup@productensure.local",
            phone: null,
            platform_role: "SUPPORT",
          },
          active_company: null,
        });
      }
      if (url.includes("/api/v1/admin/categories")) {
        return jsonResponse({ items: categories, next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", supFetch);

    renderWithRoute("/admin/categories");
    await waitFor(() => expect(screen.getByText("Lubricants")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "+ Add Category" })).toBeNull();
  });

  it("supports Manufacturer product CRUD and renders HAS_BATCHES conflict clearly", async () => {
    const productList: ProductItem[] = [
      {
        id: "prod-1",
        category_id: "cat-1",
        category_name: "Lubricants",
        sku: "APEX-5W30",
        name: "Apex Engine Oil",
        pack_size: "4L",
        mrp: "1850.00",
        description: null,
        consumer_helpline: "1800-102-5555",
        created_at: "2026-12-03T10:00:00Z",
        updated_at: "2026-12-03T10:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse({ access_token: "mfr-jwt" });
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-mfr", email: "mfr@brand.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "co-mfr",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.includes("/api/v1/categories")) {
        return jsonResponse({
          items: [
            {
              id: "cat-1",
              name: "Lubricants",
              slug: "lubricants",
              description: null,
              is_active: true,
              created_at: "2026-12-03T09:00:00Z",
              updated_at: "2026-12-03T09:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.endsWith("/api/v1/products/prod-1") && init?.method === "DELETE") {
        return new Response(
          JSON.stringify({
            type: "https://api.productensure.com/problems/has-batches",
            title: "Product has batches",
            status: 409,
            code: "HAS_BATCHES",
            detail: "A product with existing batches cannot be deleted.",
            instance: "/api/v1/products/prod-1",
          }),
          { status: 409, headers: { "content-type": "application/problem+json" } },
        );
      }
      if (url.includes("/api/v1/products") && init?.method === "POST") {
        const created = {
          id: "prod-2",
          category_id: "cat-1",
          category_name: "Lubricants",
          sku: "APEX-10W40",
          name: "Apex Ultra 10W-40",
          pack_size: "1L",
          mrp: "620.00",
          description: null,
          consumer_helpline: null,
          created_at: "2026-12-03T11:00:00Z",
          updated_at: "2026-12-03T11:00:00Z",
        };
        productList.unshift(created);
        return jsonResponse(created, 201);
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({ items: productList, next_cursor: null });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/products");
    await waitFor(() => expect(screen.getByText("Apex Engine Oil")).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(screen.getByText("A product with existing batches cannot be deleted.")).toBeTruthy(),
    );

    fireEvent.click(screen.getByRole("button", { name: "+ Add Product" }));
    fireEvent.change(screen.getByLabelText(/SKU Code/i), { target: { value: "APEX-10W40" } });
    fireEvent.change(screen.getByLabelText(/Product Name/i), {
      target: { value: "Apex Ultra 10W-40" },
    });
    fireEvent.change(screen.getByLabelText(/MRP/i), { target: { value: "620.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Product" }));

    await waitFor(() => expect(screen.getByText('Created product SKU "APEX-10W40".')).toBeTruthy());
  });

  it("enforces CA-only batch revocation and displays unit timeline lookup", async () => {
    const batchRow = {
      id: "bat-1",
      product_id: "prod-1",
      batch_number: "BATCH-2026-01",
      mfg_date: "2026-11-01",
      exp_date: "2028-11-01",
      total_units: 200,
      generated_units: 10,
      revoked_at: null as string | null,
      revoked_reason: null as string | null,
      created_at: "2026-12-03T10:00:00Z",
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse({ access_token: "ca-jwt" });
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-ca", email: "ca@brand.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "co-mfr",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "COMPANY_ADMIN",
          },
        });
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({
          items: [
            {
              id: "prod-1",
              category_id: "cat-1",
              category_name: "Lubricants",
              sku: "APEX-5W30",
              name: "Apex Engine Oil",
              pack_size: "4L",
              mrp: "1850.00",
              description: null,
              consumer_helpline: null,
              created_at: "2026-12-03T10:00:00Z",
              updated_at: "2026-12-03T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.endsWith("/api/v1/batches/bat-1/revoke") && init?.method === "POST") {
        batchRow.revoked_at = "2026-12-03T12:00:00Z";
        batchRow.revoked_reason = "Safety recall";
        return jsonResponse(batchRow);
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({ items: [batchRow], next_cursor: null });
      }
      if (url.endsWith("/api/v1/units/lookup") && init?.method === "POST") {
        return jsonResponse({
          id: "unit-1",
          batch_id: "bat-1",
          product_id: "prod-1",
          status: "MANUFACTURED",
          effective_status: "MANUFACTURED",
          expired: false,
          current_holder_id: "co-mfr",
          current_shipment_id: null,
          key_version: 1,
          created_at: "2026-12-03T10:05:00Z",
        });
      }
      if (url.endsWith("/api/v1/units/unit-1/revoke") && init?.method === "POST") {
        return jsonResponse({
          id: "unit-1",
          batch_id: "bat-1",
          product_id: "prod-1",
          status: "REVOKED",
          effective_status: "REVOKED",
          expired: false,
          current_holder_id: "co-mfr",
          current_shipment_id: null,
          key_version: 1,
          created_at: "2026-12-03T10:05:00Z",
        });
      }
      if (url.endsWith("/api/v1/units/unit-1")) {
        return jsonResponse({
          id: "unit-1",
          batch_id: "bat-1",
          product_id: "prod-1",
          status: "MANUFACTURED",
          effective_status: "MANUFACTURED",
          expired: false,
          current_holder_id: "co-mfr",
          current_shipment_id: null,
          key_version: 1,
          created_at: "2026-12-03T10:05:00Z",
          history: [
            {
              id: "ev-1",
              previous_status: null,
              new_status: "MANUFACTURED",
              action: "GENERATE",
              actor_type: "SYSTEM",
              actor_user_id: null,
              company_id: "co-mfr",
              shipment_id: null,
              sale_id: null,
              reason: null,
              created_at: "2026-12-03T10:05:00Z",
            },
          ],
        });
      }
      if (url.includes("/api/v1/units")) {
        return jsonResponse({
          items: [
            {
              id: "unit-1",
              batch_id: "bat-1",
              product_id: "prod-1",
              status: "MANUFACTURED",
              effective_status: "MANUFACTURED",
              expired: false,
              current_holder_id: "co-mfr",
              current_shipment_id: null,
              key_version: 1,
              created_at: "2026-12-03T10:05:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/batches");
    await waitFor(() => expect(screen.getByText("BATCH-2026-01")).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Revoke Batch" }));
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Safety recall" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Batch Recall" }));

    await waitFor(() => expect(screen.getByText("REVOKED")).toBeTruthy());
    cleanup();

    renderWithRoute("/manufacturer/units");
    await waitFor(() => expect(screen.getByText("Serialized QR Units")).toBeTruthy());

    fireEvent.change(screen.getByLabelText(/QR Verify URL/i), {
      target: { value: "https://verify.productensure.com/v/1.abcd.efgh" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Verify & Inspect/i }));

    await waitFor(() => expect(screen.getByText("Unit Inspection")).toBeTruthy());
    expect(screen.getByRole("dialog", { name: "Unit Inspection Details" })).toBeTruthy();
    expect(screen.getByText(/GENERATE — INIT → MANUFACTURED/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Unit Inspection Details" })).toBeNull();

    // Open lifecycle history directly from table View History button
    fireEvent.click(screen.getByRole("button", { name: "View History" }));
    await waitFor(() =>
      expect(screen.getByRole("dialog", { name: "Unit Inspection Details" })).toBeTruthy(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Revoke Unit" }));
    fireEvent.change(screen.getByLabelText(/Audit Reason/i), {
      target: { value: "Damaged bottle" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Revoke Unit" }));

    await waitFor(() => expect(screen.getByText(/Unit unit-1 has been revoked\./)).toBeTruthy());
  });
});
