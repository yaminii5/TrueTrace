/**
 * Runtime frontend configuration.
 * In local Vite dev, empty base URL uses same-origin `/api/...` proxied to 127.0.0.1:8000.
 * In production split-origin (`app.` -> `api.`), set `VITE_API_BASE_URL=https://api.productensure.com`.
 */
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
