import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearAccessToken } from "../../../lib/auth";
import type { QrJobItem } from "../../../lib/types";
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

describe("Phase 4 Batch QR Labels Panel, Non-Reprint Warning & Confirm Printed UI", () => {
  beforeEach(() => {
    clearAccessToken();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("reserves CUSTOM QR job, polls PENDING -> COMPLETED, gates download on warning modal & confirms printed", async () => {
    let generatedUnits = 0;
    const jobs: QrJobItem[] = [];
    let pollCalls = 0;
    const calledUrls: Array<{ url: string; method: string; headers: HeadersInit | undefined; body?: string }> = [];

    const createObjectUrlSpy = vi.fn(() => "blob:qr-labels-pdf");
    const revokeObjectUrlSpy = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { writable: true, value: createObjectUrlSpy });
    Object.defineProperty(URL, "revokeObjectURL", { writable: true, value: revokeObjectUrlSpy });

    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      calledUrls.push({
        url,
        method,
        headers: init?.headers,
        body: typeof init?.body === "string" ? init.body : undefined,
      });

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "mgr-jwt" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-mgr", email: "mgr@brand.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "co-mfr",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "MANAGER",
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
              name: "Apex Synthetic Oil",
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
      if (url.endsWith("/api/v1/batches/bat-1/qr-jobs") && method === "POST") {
        const parsed = JSON.parse(String(init?.body)) as {
          requested_units: number;
          label_format: "CUSTOM";
        };
        if (parsed.requested_units > 100 - generatedUnits) {
          return new Response(
            JSON.stringify({
              type: "https://api.productensure.com/problems/units-exceed-batch",
              title: "Units exceed batch",
              status: 422,
              code: "UNITS_EXCEED_BATCH",
              detail: "Requested units exceed remaining batch capacity.",
              instance: "/api/v1/batches/bat-1/qr-jobs",
              available: 100 - generatedUnits,
            }),
            { status: 422, headers: { "content-type": "application/problem+json" } },
          );
        }
        generatedUnits += parsed.requested_units;
        const job: QrJobItem = {
          job_id: "job-qr-1",
          batch_id: "bat-1",
          status: "PENDING",
          label_format: parsed.label_format,
          progress: 0,
          requested_units: parsed.requested_units,
          failure_reason: null,
          created_at: "2026-12-03T11:00:00Z",
          completed_at: null,
          pdf_available: false,
          pdf_expires_at: null,
        };
        jobs.splice(0, jobs.length, job);
        return jsonResponse(
          {
            job_id: job.job_id,
            status: job.status,
            requested_units: job.requested_units,
            label_format: job.label_format,
          },
          202,
        );
      }
      if (url.includes("/api/v1/batches/bat-1/qr-jobs")) {
        pollCalls += 1;
        const firstJob = jobs[0];
        if (firstJob && pollCalls >= 3) {
          jobs[0] = {
            ...firstJob,
            status: "COMPLETED",
            progress: firstJob.requested_units,
            completed_at: "2026-12-03T11:00:03Z",
            pdf_available: true,
            pdf_expires_at: "2027-01-02T11:00:03Z",
          };
        }
        return jsonResponse({ items: [...jobs], next_cursor: null });
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({
          items: [
            {
              id: "bat-1",
              product_id: "prod-1",
              batch_number: "BAT-2026-PH4",
              mfg_date: "2026-11-01",
              exp_date: "2028-11-01",
              total_units: 100,
              generated_units: generatedUnits,
              revoked_at: null,
              revoked_reason: null,
              created_at: "2026-12-03T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.endsWith("/api/v1/qr-jobs/job-qr-1/pdf")) {
        return new Response(new Blob(["%PDF-1.4 mock"], { type: "application/pdf" }), {
          status: 200,
          headers: { "content-type": "application/pdf" },
        });
      }
      if (url.endsWith("/api/v1/qr-jobs/job-qr-1/confirm-printed") && method === "POST") {
        const current = jobs[0];
        if (current) {
          jobs[0] = { ...current, pdf_available: false };
        }
        return jsonResponse({ pdf_available: false });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/batches");
    await waitFor(() => expect(screen.getByText("BAT-2026-PH4")).toBeTruthy());

    // Open QR Panel
    fireEvent.click(screen.getByRole("button", { name: "QR Labels" }));
    await waitFor(() => expect(screen.getByText("QR Labels — BAT-2026-PH4")).toBeTruthy());

    // Select CUSTOM format and verify custom dimension fields appear cleanly
    fireEvent.change(screen.getByLabelText(/Label Format/i), { target: { value: "CUSTOM" } });
    expect(screen.getByLabelText(/Page Width \(mm\)/i)).toBeTruthy();

    // Test capacity error feedback showing remaining units
    fireEvent.change(screen.getByLabelText(/Units to Generate/i), { target: { value: "101" } });
    const qrUnitsInput = screen.getByLabelText(/Units to Generate/i) as HTMLInputElement;
    qrUnitsInput.max = "999";
    fireEvent.click(screen.getByRole("button", { name: "Generate QR Labels" }));
    await waitFor(() =>
      expect(screen.getByText(/Available unreserved units: 100/i)).toBeTruthy(),
    );

    fireEvent.change(screen.getByLabelText(/Units to Generate/i), { target: { value: "12" } });
    fireEvent.click(screen.getByLabelText(/Include short product name/i));
    fireEvent.click(screen.getByRole("button", { name: "Generate QR Labels" }));

    await waitFor(() =>
      expect(screen.getByText("Queued QR generation job (12 units, CUSTOM).")).toBeTruthy(),
    );

    const postCall = calledUrls.filter((c) => c.url.endsWith("/qr-jobs") && c.method === "POST").at(-1);
    expect(postCall).toBeTruthy();
    const sentBody = JSON.parse(String(postCall?.body)) as Record<string, unknown>;
    expect(sentBody.requested_units).toBe(12);
    expect(sentBody.label_format).toBe("CUSTOM");
    expect(sentBody.show_product_name).toBe(true);
    expect(sentBody.label_config).toEqual({
      page_width_mm: 210,
      page_height_mm: 297,
      label_width_mm: 50,
      label_height_mm: 30,
      columns: 3,
      rows: 8,
      margin_mm: 10,
    });

    // Polling tick transitions PENDING -> COMPLETED automatically and switches button to Generated
    expect(screen.getByText("PENDING")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Generating QR Labels..." })).toBeTruthy();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 2100));
    });
    await waitFor(() => expect(screen.getByText("COMPLETED")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Generated" })).toBeTruthy();
    expect(
      screen.getByText(/Generated 12 QR label\(s\) \(CUSTOM\)\. Click Download PDF below/i),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Generate More" })).toBeTruthy();

    // Clicking Download PDF opens Non-Reprint Warning Modal WITHOUT fetching /pdf yet
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(screen.getByRole("dialog", { name: "Non-Reprint Security Warning" })).toBeTruthy();
    expect(screen.getByText(/cannot be reprinted/i)).toBeTruthy();
    expect(calledUrls.some((c) => c.url.endsWith("/pdf"))).toBe(false);

    // Cancel leaves PDF untouched
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "Non-Reprint Security Warning" })).toBeNull();
    expect(calledUrls.some((c) => c.url.endsWith("/pdf"))).toBe(false);

    // Clicking Confirm Printed BEFORE download opens warning modal highlighting un-downloaded PDF
    // First test cancelling Confirm Printed leaves PDF intact, then test confirming after download
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge & Download PDF" }));

    await waitFor(() =>
      expect(calledUrls.some((c) => c.url.endsWith("/api/v1/qr-jobs/job-qr-1/pdf"))).toBe(true),
    );
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlSpy).toHaveBeenCalledTimes(1);

    // Confirm Printed opens warning modal BEFORE purging PDF
    fireEvent.click(screen.getByRole("button", { name: "Confirm Printed" }));
    expect(screen.getByRole("dialog", { name: "Confirm Printed Warning" })).toBeTruthy();
    expect(screen.getByText(/Download Before Confirming Printed/i)).toBeTruthy();
    expect(calledUrls.some((c) => c.url.endsWith("/confirm-printed"))).toBe(false);

    // Cancelling leaves PDF available
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "Confirm Printed Warning" })).toBeNull();
    expect(calledUrls.some((c) => c.url.endsWith("/confirm-printed"))).toBe(false);

    // Confirming inside modal purges PDF and replaces actions with Deleted / Expired
    fireEvent.click(screen.getByRole("button", { name: "Confirm Printed" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm & Delete PDF" }));
    await waitFor(() =>
      expect(
        screen.getByText("Confirmed printed and purged QR PDF permanently from object storage."),
      ).toBeTruthy(),
    );
    expect(screen.getByText("Deleted / Expired")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Download PDF" })).toBeNull();
  });

  it("warns explicitly when Confirm Printed is clicked before downloading the PDF and lets user switch to Download PDF", async () => {
    const calledUrls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calledUrls.push(`${init?.method ?? "GET"} ${url}`);
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse({ access_token: "mgr-jwt" });
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-mgr", email: "mgr@brand.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "co-mfr",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "MANAGER",
          },
        });
      }
      if (url.includes("/api/v1/products")) return jsonResponse({ items: [], next_cursor: null });
      if (url.includes("/api/v1/batches/bat-1/qr-jobs")) {
        return jsonResponse({
          items: [
            {
              job_id: "job-unprinted",
              batch_id: "bat-1",
              status: "COMPLETED",
              label_format: "A4_4x10",
              progress: 5,
              requested_units: 5,
              failure_reason: null,
              created_at: "2026-12-03T10:00:00Z",
              completed_at: "2026-12-03T10:00:04Z",
              pdf_available: true,
              pdf_expires_at: "2027-01-02T10:00:04Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({
          items: [
            {
              id: "bat-1",
              product_id: "prod-1",
              batch_number: "BAT-UNPRINTED",
              mfg_date: "2026-11-01",
              exp_date: "2028-11-01",
              total_units: 50,
              generated_units: 5,
              revoked_at: null,
              revoked_reason: null,
              created_at: "2026-12-03T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/batches");
    await waitFor(() => expect(screen.getByText("BAT-UNPRINTED")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "QR Labels" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Confirm Printed" })).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Confirm Printed" }));
    expect(screen.getByRole("dialog", { name: "Confirm Printed Warning" })).toBeTruthy();
    expect(screen.getByText("You Have Not Downloaded This PDF Yet")).toBeTruthy();
    expect(calledUrls.some((u) => u.includes("confirm-printed"))).toBe(false);

    // Switching straight to Download PDF opens the download security warning modal instead
    fireEvent.click(screen.getByRole("button", { name: "Download PDF Instead" }));
    expect(screen.getByRole("dialog", { name: "Non-Reprint Security Warning" })).toBeTruthy();
    expect(calledUrls.some((u) => u.includes("confirm-printed"))).toBe(false);
  });

  it("keeps STAFF read-only on Batch QR panel without generation or download controls", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse({ access_token: "st-jwt" });
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user: { id: "u-st", email: "staff@brand.local", phone: null, platform_role: "NONE" },
          active_company: {
            id: "co-mfr",
            name: "Apex Brand",
            type: "MANUFACTURER",
            status: "ACTIVE",
            role: "STAFF",
          },
        });
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({ items: [], next_cursor: null });
      }
      if (url.includes("/api/v1/batches/bat-1/qr-jobs")) {
        return jsonResponse({
          items: [
            {
              job_id: "job-st-1",
              batch_id: "bat-1",
              status: "COMPLETED",
              label_format: "A4_4x10",
              progress: 25,
              requested_units: 25,
              failure_reason: null,
              created_at: "2026-12-03T10:00:00Z",
              completed_at: "2026-12-03T10:00:04Z",
              pdf_available: true,
              pdf_expires_at: "2027-01-02T10:00:04Z",
            },
          ],
          next_cursor: null,
        });
      }
      if (url.includes("/api/v1/batches")) {
        return jsonResponse({
          items: [
            {
              id: "bat-1",
              product_id: "prod-1",
              batch_number: "BAT-STAFF",
              mfg_date: "2026-11-01",
              exp_date: "2028-11-01",
              total_units: 100,
              generated_units: 25,
              revoked_at: null,
              revoked_reason: null,
              created_at: "2026-12-03T10:00:00Z",
            },
          ],
          next_cursor: null,
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithRoute("/manufacturer/batches");
    await waitFor(() => expect(screen.getByText("BAT-STAFF")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "QR Labels" }));
    await waitFor(() => expect(screen.getByText("25 / 25")).toBeTruthy());

    expect(screen.queryByRole("button", { name: "Generate QR Labels" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Download PDF" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm Printed" })).toBeNull();
  });
});
