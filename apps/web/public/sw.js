const CACHE = "fieldproof-v2";
self.addEventListener("install", (e) =>
  e.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await cache.addAll(["/", "/icon.svg", "/manifest.json"]);
      const html = await (await cache.match("/")).text();
      const files = [
        ...new Set(
          Array.from(
            html.matchAll(/(?:href|src)="(\/_next\/static\/[^"]+)"/g),
            (m) => m[1],
          ),
        ),
      ];
      await cache.addAll(files);
      await self.skipWaiting();
    })(),
  ),
);
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (
    url.origin !== location.origin ||
    url.pathname.startsWith("/api") ||
    e.request.method !== "GET" ||
    url.searchParams.has("register")
  )
    return;
  e.respondWith(
    (async () => {
      const cache = await caches.open(CACHE);
      try {
        const response = await fetch(e.request);
        if (response.ok) await cache.put(e.request, response.clone());
        return response;
      } catch {
        return (await cache.match(e.request)) || Response.error();
      }
    })(),
  );
});
