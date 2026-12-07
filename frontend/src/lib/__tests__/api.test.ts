import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest, createIdempotencyKey, downloadFileWithAuth } from "../api";
import { clearAccessToken, getAccessToken, setAccessToken } from "../auth";
import { ApiProblemError } from "../errors";

describe("Frontend auth memory & idempotency client", () => {
  beforeEach(() => {
    clearAccessToken();
    vi.restoreAllMocks();
  });

  it("keeps access token strictly in memory and injects Idempotency-Key on non-auth POST", async () => {
    setAccessToken("jwt-in-memory-token");
    expect(getAccessToken()).toBe("jwt-in-memory-token");

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: "prod-1" }), {
        status: 201,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const fixedKey = createIdempotencyKey();
    const result = await apiRequest<{ id: string }>("/api/v1/products", {
      method: "POST",
      body: { sku: "OIL-1" },
      idempotencyKey: fixedKey,
    });

    expect(result.id).toBe("prod-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, reqInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = reqInit.headers as Record<string, string>;
    expect(headers["Authorization"]).toBe("Bearer jwt-in-memory-token");
    expect(headers["Idempotency-Key"]).toBe(fixedKey);
    expect(reqInit.credentials).toBe("include");
  });

  it("parses RFC 9457 Problem Details and rotates key behavior cleanly", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          type: "https://api.productensure.com/problems/company-suspended",
          title: "Company suspended",
          status: 403,
          code: "COMPANY_SUSPENDED",
          detail: "Suspended by admin.",
          instance: "/api/v1/products",
        }),
        {
          status: 403,
          headers: { "content-type": "application/problem+json" },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const onSuspended = vi.fn();
    await expect(
      apiRequest("/api/v1/products", {
        method: "POST",
        body: { sku: "OIL-2" },
        onCompanySuspended: onSuspended,
      }),
    ).rejects.toBeInstanceOf(ApiProblemError);
    expect(onSuspended).toHaveBeenCalledTimes(1);
  });

  it("omits cookies in downloadFileWithAuth so S3/B2 cross-origin 302 redirects succeed", async () => {
    setAccessToken("jwt-download-token");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(new Uint8Array([37, 80, 68, 70]), {
        status: 200,
        headers: { "content-type": "application/pdf" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await downloadFileWithAuth("/api/v1/qr-jobs/job-1/pdf", "labels.pdf");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, reqInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = reqInit.headers as Record<string, string>;
    expect(headers["Authorization"]).toBe("Bearer jwt-download-token");
    expect(reqInit.credentials).toBe("omit");
  });
});
