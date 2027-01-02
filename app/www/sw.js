// Evo app shell only. Chat, auth and API are never cached:
// a stale shell must never show stale answers or sessions.
const CACHE = 'evo-shell-v62';
const SHELL = ['/', '/manifest.webmanifest', '/favicon-32.png',
               '/evo-icon-192.png', '/evo-icon-512.png',
               '/apple-touch-icon.png'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL))
    .then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(
    keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin)
    return;
  if (e.request.mode === 'navigate') {
    // Network first so updates land immediately; shell only
    // as an offline fallback.
    e.respondWith(fetch(e.request).catch(() =>
      caches.match('/')));
    return;
  }
  if (SHELL.includes(url.pathname)) {
    e.respondWith(caches.match(e.request).then(hit =>
      hit || fetch(e.request)));
  }
});
