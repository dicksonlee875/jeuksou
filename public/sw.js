/* Jeuksou offline support. build.py copies this file to public/sw.js and fills in the version,
   so every new page gets a fresh cache. Requests to /api/ are never cached. */
const VERSION = "2026-12-01-ef16cf6e";
const CACHE = "jeuksou-" + VERSION;
const PAGE = "./";
const SHELL = [PAGE, "manifest.webmanifest", "fonts/manrope-latin.woff2", "fonts/ibm-plex-mono-600-latin.woff2",
  "icons/icon-32.png", "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png"];
const HOME = new URL(PAGE, location).pathname;

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE)
    .then(c => c.addAll(SHELL.map(u => new Request(u, { cache: "reload" }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith("jeuksou-") && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  // The page: show the saved copy at once, and fetch a new one for the next open.
  if (req.mode === "navigate") {
    if (url.pathname !== HOME && url.pathname !== HOME + "index.html") return;
    e.respondWith(caches.open(CACHE).then(async c => {
      const saved = await c.match(PAGE);
      const fresh = fetch(PAGE, { cache: "no-cache" }).then(r => { if (r.ok) c.put(PAGE, r.clone()); return r; });
      if (!saved) return fresh;
      e.waitUntil(fresh.catch(() => {}));
      return saved;
    }));
    return;
  }
  // Fonts, icons and the app name: saved copy first.
  if (/\/(fonts|icons)\/|\/manifest\.webmanifest$/.test(url.pathname)) {
    e.respondWith(caches.match(req).then(saved => saved || fetch(req)));
  }
});
