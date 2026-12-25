// NTS staff app – service worker (served as /sw.js by main.py). Pages always come fresh from the server
// (money and stages change all the time), nothing is cached for them. It only shows a friendly
// "No internet" page when a page cannot load, and lets phones install the app on the home screen.
const CACHE = "nts-offline-v1";
const OFFLINE = "/static/offline.html";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll([OFFLINE, "/static/img/app/icon-192.png"])));
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;          // HTMX, images, CSS: the browser as usual
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
