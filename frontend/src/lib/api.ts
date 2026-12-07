import { API_BASE_URL } from "../config";
import { getAccessToken, refreshAccessToken } from "./auth";
import { ApiProblemError, parseProblemResponse } from "./errors";

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  idempotencyKey?: string;
  skipAuth?: boolean;
  onCompanySuspended?: (error: ApiProblemError) => void;
  onBrandLinkBlocked?: (error: ApiProblemError) => void;
}

function requiresIdempotencyKey(method: string, path: string): boolean {
  if (method !== "POST") return false;
  if (path.startsWith("/api/v1/auth/")) return false;
  if (path.startsWith("/api/v1/onboarding/")) return false;
  return true;
}

export function createIdempotencyKey(): string {
  return crypto.randomUUID();
}

export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};

  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (!options.skipAuth) {
    const token = getAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    if (requiresIdempotencyKey(method, path)) {
      headers["Idempotency-Key"] = options.idempotencyKey ?? createIdempotencyKey();
    }
  }

  const doFetch = async () =>
    fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      credentials: "include",
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });

  let resp = await doFetch();
  if (resp.status === 401 && !options.skipAuth && !path.startsWith("/api/v1/auth/")) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      headers["Authorization"] = `Bearer ${refreshed}`;
      resp = await doFetch();
    }
  }

  if (!resp.ok) {
    const problemErr = await parseProblemResponse(resp);
    if (problemErr.code === "COMPANY_SUSPENDED") {
      options.onCompanySuspended?.(problemErr);
    } else if (
      problemErr.code === "BRAND_LINK_SUSPENDED" ||
      problemErr.code === "BRAND_LINK_REJECTED"
    ) {
      options.onBrandLinkBlocked?.(problemErr);
    }
    throw problemErr;
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export async function downloadFileWithAuth(
  path: string,
  filename: string,
  options: Pick<ApiRequestOptions, "onCompanySuspended" | "onBrandLinkBlocked"> = {},
): Promise<void> {
  const headers: Record<string, string> = {};
  const token = getAccessToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const doFetch = async () =>
    fetch(`${API_BASE_URL}${path}`, {
      method: "GET",
      headers,
      // Omit cookies so 302 redirects to cross-origin S3/B2/R2 presigned URLs
      // do not require Access-Control-Allow-Credentials from object storage.
      credentials: "omit",
    });

  let resp = await doFetch();
  if (resp.status === 401 && !path.startsWith("/api/v1/auth/")) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      headers["Authorization"] = `Bearer ${refreshed}`;
      resp = await doFetch();
    }
  }

  if (!resp.ok) {
    const problemErr = await parseProblemResponse(resp);
    if (problemErr.code === "COMPANY_SUSPENDED") {
      options.onCompanySuspended?.(problemErr);
    } else if (
      problemErr.code === "BRAND_LINK_SUSPENDED" ||
      problemErr.code === "BRAND_LINK_REJECTED"
    ) {
      options.onBrandLinkBlocked?.(problemErr);
    }
    throw problemErr;
  }

  const blob = await resp.blob();
  if (typeof URL.createObjectURL === "function") {
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(objectUrl);
  }
}
