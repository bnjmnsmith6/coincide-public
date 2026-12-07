/* Coincide service worker: offline app shell only.
 *
 * Caches: the HTML shell, our own CSS/JS, the manifest and icons.
 * Never caches: /api/ (trips, cards, matches, After dark), non-GET requests,
 * cross-origin requests (card photos, fonts), or any page URL containing a share token.
 */
const CACHE = "coincide-shell-v1";
const SHELL_URL = "/__shell";
const PRECACHE = [
  "/static/styles.css",
  "/static/app.js",
  "/manifest.webmanifest",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/apple-touch-icon.png",
];

function cacheable(url) {
  return (
    url.origin === self.location.origin &&
    !url.pathname.startsWith("/api/") &&
    (url.pathname.startsWith("/static/") ||
      url.pathname === "/manifest.webmanifest" ||
      url.pathname === "/apple-touch-icon.png")
  );
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      // All routes serve the same HTML, so one copy of "/" is the shell for every page.
      const shell = await fetch("/", { cache: "no-store" });
      if (shell.ok) await cache.put(SHELL_URL, shell);
      await Promise.all(
        PRECACHE.map(async (path) => {
          const res = await fetch(path, { cache: "no-store" });
          if (res.ok) await cache.put(path, res);
        })
      );
      await self.skipWaiting();
    })()
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)));
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // straight to the network, never stored

  if (request.mode === "navigate") {
    event.respondWith(
      (async () => {
        try {
          const res = await fetch(request);
          if (url.pathname === "/" && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(SHELL_URL, copy));
          }
          return res;
        } catch (_error) {
          const cached = await caches.match(SHELL_URL);
          return cached || Response.error();
        }
      })()
    );
    return;
  }

  if (cacheable(url)) {
    // Network first so a deploy is picked up immediately; cache is the offline fallback.
    event.respondWith(
      (async () => {
        try {
          const res = await fetch(request);
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(request, copy));
          }
          return res;
        } catch (_error) {
          const cached = await caches.match(request, { ignoreSearch: true });
          return cached || Response.error();
        }
      })()
    );
  }
});
