import { API_BASE_URL } from "../config";

/**
 * In-memory-only access token store (FRONTEND.md §B.5.1).
 * Access tokens are NEVER written to localStorage or sessionStorage.
 */
let accessTokenMemory: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function getAccessToken(): string | null {
  return accessTokenMemory;
}

export function setAccessToken(token: string | null): void {
  accessTokenMemory = token;
}

export function clearAccessToken(): void {
  accessTokenMemory = null;
}

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) {
    return refreshPromise;
  }
  refreshPromise = (async () => {
    try {
      const resp = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!resp.ok) {
        clearAccessToken();
        return null;
      }
      const data = (await resp.json()) as { access_token?: string };
      if (!data.access_token) {
        clearAccessToken();
        return null;
      }
      setAccessToken(data.access_token);
      return data.access_token;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}
