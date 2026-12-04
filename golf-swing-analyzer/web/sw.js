// Offline cache for the app shell (IR-1: works at a driving range with no internet).
const CACHE = 'golfsense-v9';
const FILES = ['./', 'index.html', 'style.css', 'feedback.js', 'raw_export.js', 'swing3d.js', 'app.js', 'manifest.webmanifest', 'icon.svg',
  'demo_history.json', 'demo_traces.json', 'experiment.html', 'experiment.js'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// network first (fresh when online), cache when offline
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {});
        return r;
      })
      .catch(() => caches.match(e.request)),
  );
});
