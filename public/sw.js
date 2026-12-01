/* Jeuksou offline support. build.py copies this file to public/sw.js and fills in the version,
   so every new page gets a fresh cache. Requests to /api/ are never cached. */
const VERSION = "2026-12-01-30a3f68e";
const CACHE = "jeuksou-" + VERSION;
const PAGE = "./";
const SHELL = [PAGE, "manifest.webmanifest", "fonts/manrope-latin.woff2", "fonts/ibm-plex-mono-600-latin.woff2",
  "icons/icon-32.png", "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png"];
const HOME = new URL(PAGE, location).pathname;
const WAIT = 3000;     // milliseconds to wait for a new page before showing the saved one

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
  // The page: the newest one from the network. The saved copy steps in when the phone is offline,
  // the site is down, or the network takes longer than WAIT.
  if (req.mode === "navigate") {
    if (url.pathname !== HOME && url.pathname !== HOME + "index.html") return;
    e.respondWith(caches.open(CACHE).then(async c => {
      const saved = await c.match(PAGE);
      const fresh = fetch(PAGE, { cache: "no-cache" }).then(r => { if (r.ok) c.put(PAGE, r.clone()); return r; });
      if (!saved) return fresh;
      e.waitUntil(fresh.catch(() => {}));           // a slow answer is still saved for the next open
      const slow = new Promise(done => setTimeout(done, WAIT, saved));
      return Promise.race([fresh.then(r => r.ok ? r : saved, () => saved), slow]);
    }));
    return;
  }
  // Fonts, icons and the app name: saved copy first.
  if (/\/(fonts|icons)\/|\/manifest\.webmanifest$/.test(url.pathname)) {
    e.respondWith(caches.match(req).then(saved => saved || fetch(req)));
  }
});
