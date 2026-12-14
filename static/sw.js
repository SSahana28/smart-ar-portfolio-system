const CACHE_NAME = "smart-ar-pwa-v2";
const STATIC_ASSETS = [
  "/static/css/style.css?v=20261214a",
  "/static/js/common.js?v=20261214a",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/models/polyhedron.obj",
  "/static/models/polyhedron.mtl",
  "/static/models/torus.obj",
  "/static/models/torus.mtl",
  "/static/models/cube.obj",
  "/static/models/cube.mtl",
  "/static/models/dna.obj",
  "/static/models/dna.mtl",
  "/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(STATIC_ASSETS))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never intercept API or media uploads/QR PNG endpoints; keep live auth & data fresh.
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/")) return;

  // Static CSS/JS/icons: cache-first with background refresh.
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      caches.match(req).then((cached) => {
        const net = fetch(req)
          .then((res) => {
            if (res && res.ok) {
              const copy = res.clone();
              caches.open(CACHE_NAME).then((c) => c.put(req, copy));
            }
            return res;
          })
          .catch(() => cached);
        return cached || net;
      })
    );
    return;
  }

  // Page navigation: network-first so session/auth state stays live, with friendly offline fallback.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(
        () =>
          new Response(
            '<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Offline — Smart AR</title><style>body{font-family:system-ui,sans-serif;background:#0b071e;color:#f8fafc;display:grid;place-items:center;min-height:100vh;margin:0;padding:20px;text-align:center}button{background:#f59e0b;color:#0b071e;border:none;padding:10px 18px;border-radius:10px;font-weight:700;cursor:pointer;margin-top:12px}</style></head><body><div><h2>You are offline</h2><p>Smart AR Portfolio needs an internet connection to sign in or load live cards.</p><button onclick="location.reload()">Try Again</button></div></body></html>',
            { headers: { "Content-Type": "text/html; charset=utf-8" } }
          )
      )
    );
  }
});
