'use strict';
const CACHE = 'scan-static-' + (new URL(self.location.href).searchParams.get('v') || 'v1');
const SCOPE_STATIC = '/scan/static/';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

const APP_PHOTO = '/__mtgassistant/';

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.startsWith(APP_PHOTO)) return;
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (!url.pathname.startsWith(SCOPE_STATIC)) return;
  const versioned = url.pathname.startsWith(SCOPE_STATIC + 'vendor/') || url.searchParams.has('v');
  if (!versioned) return;
  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const hit = await cache.match(event.request);
      if (hit) return hit;
      const resp = await fetch(event.request);
      if (resp.ok) cache.put(event.request, resp.clone());
      return resp;
    }),
  );
});
