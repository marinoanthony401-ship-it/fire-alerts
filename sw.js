self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data.json(); } catch (_) { d = { title: "HFD alert", body: event.data && event.data.text() }; }
  event.waitUntil((async () => {
    await self.registration.showNotification(d.title || "HFD alert", {
      body: d.body || "",
      icon: "icon-192.png",
      badge: "icon-192.png",
      tag: d.title + (d.body || "").slice(0, 40),
      requireInteraction: !!d.urgent,
      vibrate: d.urgent ? [500, 200, 500, 200, 500] : [300],
      data: { url: d.url || null },
    });
    // Keep the last 20 alerts for the in-app list.
    const cache = await caches.open("alerts");
    const res = await cache.match("list");
    const list = res ? await res.json() : [];
    list.unshift({ title: d.title, body: d.body, url: d.url, at: new Date().toISOString(),
                   dispatched: d.dispatched || null, confirmed: d.confirmed || null, delayed: d.delayed || null });
    await cache.put("list", new Response(JSON.stringify(list.slice(0, 20))));
  })());
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data && event.notification.data.url;
  event.waitUntil(url ? clients.openWindow(url) : clients.openWindow("./"));
});
