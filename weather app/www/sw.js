const APP_CACHE = 'weatherpro-shell-v2';
const DATA_CACHE = 'weatherpro-offline-data-v2';

const SHELL_ASSETS = [
  '/',
  '/index.html',
  '/flight.html',
  '/manifest.json',
  '/style.css'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(APP_CACHE)
      .then(cache => cache.addAll(SHELL_ASSETS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(
        keys
          .filter(k => k !== APP_CACHE && k !== DATA_CACHE)
          .map(k => caches.delete(k))
      )
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('message', event => {
  const payload = event.data;
  if (!payload || !payload.type) return;

  if (payload.type === 'CACHE_OFFLINE_SNAPSHOT' && payload.key) {
    event.waitUntil(
      caches.open(DATA_CACHE).then(cache => {
        const req = new Request(`/__offline/${encodeURIComponent(payload.key)}`);
        const res = new Response(JSON.stringify(payload.data), {
          headers: { 'Content-Type': 'application/json' }
        });
        return cache.put(req, res);
      })
    );
  }
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) {
    event.respondWith(
      fetch(event.request).catch(() => caches.match(event.request))
    );
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then(response => {
        if (response && response.status === 200) {
          const clone = response.clone();
          const targetCache = url.pathname.startsWith('/api/') ? DATA_CACHE : APP_CACHE;
          caches.open(targetCache).then(cache => cache.put(event.request, clone));
        }
        return response;
      })
      .catch(async () => {
        const cached = await caches.match(event.request);
        if (cached) return cached;
        if (event.request.mode === 'navigate') {
          return caches.match('/index.html');
        }
        return new Response('Offline', { status: 503, statusText: 'Offline' });
      })
  );
});
