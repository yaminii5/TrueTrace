const STATIC_CACHE = "pe-verify-shell-v1";
const SHELL_ASSETS = [
  "/app/",
  "/static/verify/verify.css",
  "/static/verify/pwa-scanner.js",
  "/static/verify/icon.svg",
  "/static/verify/fonts/dm-sans-latin-400-normal.woff2",
  "/static/verify/fonts/dm-sans-latin-700-normal.woff2",
  "/static/verify/fonts/dm-mono-latin-400-normal.woff2",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => cache.addAll(SHELL_ASSETS)),
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== STATIC_CACHE).map((k) => caches.delete(k))),
    ),
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Strictly network-only for all verification & API endpoints
  if (
    event.request.method !== "GET" ||
    url.pathname.startsWith("/v/") ||
    url.pathname.startsWith("/api/")
  ) {
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request)),
  );
});
