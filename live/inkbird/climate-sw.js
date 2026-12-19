// Only the public dashboard shell. Never store APIs, downloads, imports or authentication flows.
const version = "inkbird-shell-20261219-3";
const files = ["/", "/lab.css", "/lab.js"];
self.addEventListener("install", (e) =>
  e.waitUntil(
    (async () => {
      const cache = await caches.open(version);
      await cache.addAll(
        files.map(
          (path) => new Request(path, { cache: "reload", credentials: "omit" }),
        ),
      );
      await self.skipWaiting();
    })(),
  ),
);
self.addEventListener("activate", (e) =>
  e.waitUntil(
    (async () => {
      for (const k of await caches.keys())
        if (k.startsWith("inkbird-shell-") && k !== version)
          await caches.delete(k);
      await self.clients.claim();
    })(),
  ),
);
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (
    e.request.method !== "GET" ||
    u.origin !== location.origin ||
    u.search ||
    !files.includes(u.pathname)
  )
    return;
  e.respondWith(
    (async () => {
      let response;
      try {
        response = await fetch(e.request);
        if (response.status < 500) return response;
      } catch {}
      const cached = await (await caches.open(version)).match(u.pathname);
      return cached || response || Response.error();
    })(),
  );
});
