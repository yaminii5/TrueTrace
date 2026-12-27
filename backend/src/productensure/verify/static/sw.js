const STATIC_CACHE = "pe-verify-shell-v4";
const SHELL_ASSETS = [
  "/app/",
  "/report",
  "/privacy",
  "/static/verify/verify.css",
  "/static/verify/zxing-qr.min.js",
  "/static/verify/pwa-scanner.js",
  "/static/verify/report.js",
  "/static/verify/verify-beacon.js",
  "/static/verify/icon.svg",
  "/static/verify/icon-192.png",
  "/static/verify/icon-512.png",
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
    url.pathname.startsWith("/p/") ||
    url.pathname.startsWith("/api/")
  ) {
    return;
  }

  const isHtmlShell =
    event.request.mode === "navigate" ||
    url.pathname === "/app/" ||
    url.pathname === "/report" ||
    url.pathname === "/privacy";

  if (isHtmlShell) {
    event.respondWith(
      fetch(event.request)
        .then((resp) => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(STATIC_CACHE).then((cache) => cache.put(event.request, copy));
          }
          return resp;
        })
        .catch(() => caches.match(event.request)),
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      const net = fetch(event.request)
        .then((resp) => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(STATIC_CACHE).then((cache) => cache.put(event.request, copy));
          }
          return resp;
        })
        .catch(() => cached);
      return cached || net;
    }),
  );
});
