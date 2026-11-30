/* Echo's service worker. It keeps the page's own static files so the app opens when the network is down, and nothing else.
   - It never handles /api/ or anything that is not a GET of this site: every call to the API goes straight to the network, so no private answer is ever stored here.
   - Files are fetched from the network first and kept as a fallback, so a new version is used as soon as there is one.
   - The cache is named after the build (sw.js?v=...), so a new build starts a new cache and the old one is deleted.
   tests/integration/test_frontend.py checks that this list matches the files in frontend/. */
const BUILD = new URL(self.location).searchParams.get("v") || "dev";
const CACHE = `echo-static-${BUILD}`;
const ASSETS = [
  "./",
  "index.html",
  "manifest.webmanifest",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "css/app.css",
  "css/rooms.css",
  "css/screens.css",
  "js/admin.js",
  "js/announce.js",
  "js/api.js",
  "js/attention.js",
  "js/board.js",
  "js/call.js",
  "js/chat.js",
  "js/dialog.js",
  "js/drawer.js",
  "js/external.js",
  "js/face-settings.js",
  "js/face.js",
  "js/forms.js",
  "js/groups.js",
  "js/help.js",
  "js/home.js",
  "js/main.js",
  "js/meeting.js",
  "js/notifications.js",
  "js/onboard.js",
  "js/org.js",
  "js/people.js",
  "js/product.js",
  "js/profile.js",
  "js/room.js",
  "js/rtc.js",
  "js/session.js",
  "js/settings.js",
  "js/shell.js",
  "js/state.js",
  "js/support.js",
  "js/tasks.js",
  "js/thinking.js",
  "js/thread.js",
  "js/updates.js",
  "js/usage.js",
  "js/util.js",
  "js/voice.js"
];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(names => Promise.all(names.filter(n => n.startsWith("echo-static-") && n !== CACHE).map(n => caches.delete(n)))).then(() => self.clients.claim()));
});

/* A push says only that something of a kind is waiting (the server decides that: notification_service.push_payload). Nothing else is shown, and tapping it opens Echo, where the
   person signs in to read it. A push that carries anything beyond these four plain fields is ignored. */
self.addEventListener("push", event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) { data = {}; }
  const title = typeof data.title === "string" ? data.title.slice(0, 60) : "Echo";
  const body = typeof data.body === "string" ? data.body.slice(0, 120) : "Open Echo to read it.";
  event.waitUntil(self.registration.showNotification(title, { body, tag: typeof data.tag === "string" ? data.tag.slice(0, 40) : "echo", data: { url: "./#notifications" } }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({ type: "window" }).then(all => (all.length ? all[0].focus() : self.clients.openWindow("./#notifications"))));
});

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;      // the browser handles it, untouched
  event.respondWith(fetch(event.request).then(reply => {
    if (reply.ok && reply.type === "basic") { const copy = reply.clone(); caches.open(CACHE).then(cache => cache.put(event.request, copy)); }
    return reply;
  }).catch(() => caches.match(event.request).then(hit => hit || (event.request.mode === "navigate" ? caches.match("index.html") : Response.error()))));
});
