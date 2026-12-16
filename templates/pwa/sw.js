/* Plantation Management System - service worker (version {{ version }}).
   Keeps the app's own files (styles, scripts, icons, fonts) on the phone so pages open quickly.
   Pages and data always come from the server, so nobody sees old figures; without a
   connection a friendly "you are offline" page is shown.
   It also shows PMS notifications (core/push.py) and opens the right page when one is clicked. */
const VERSION = "pms-{{ version }}";
const OFFLINE_URL = "/app/offline/";
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((c) => c.addAll([OFFLINE_URL])).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith("/static/")) {  // app files: cache first
    event.respondWith(caches.open(VERSION).then((cache) => cache.match(req).then((hit) => hit || fetch(req).then((resp) => {
      if (resp.ok) cache.put(req, resp.clone());
      return resp;
    }))));
    return;
  }
  if (req.mode === "navigate") {  // pages: always from the server, offline page if there is no connection
    event.respondWith(fetch(req).catch(() => caches.match(OFFLINE_URL)));
  }
});

// PMS notifications (sent by the server, also when PMS is closed)
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = { title: "PMS", body: event.data ? event.data.text() : "" }; }
  event.waitUntil(self.registration.showNotification(d.title || "PMS", {
    body: d.body || "",
    icon: "/static/icons/icon-192.png",
    badge: "/static/icons/icon-96.png",
    tag: d.tag || undefined,
    renotify: !!d.tag,
    data: { url: d.url || "/", season_url: d.season_url || "" },
    actions: (d.actions || []).slice(0, 2),
  }));
});
self.addEventListener("notificationclick", (event) => {
  const note = event.notification, data = note.data || {};
  note.close();
  if (event.action === "season" && data.season_url) {  // "Season over": no more of these until the next entry
    event.waitUntil(fetch(data.season_url, { method: "POST", credentials: "same-origin" }).catch(() => {}));
    return;
  }
  const url = new URL(data.url || "/", self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    const open = list.find((c) => c.url === url && "focus" in c);
    return open ? open.focus() : self.clients.openWindow(url);
  }));
});
