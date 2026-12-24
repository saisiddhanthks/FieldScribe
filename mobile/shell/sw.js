// Keeps the whole app on the phone, so it opens with no signal. BUILD changes with every release.
const BUILD = '__BUILD__'
const SHELL = __FILES__
self.addEventListener('install', e => e.waitUntil((async () => {
  const c = await caches.open(BUILD)
  for (const f of SHELL) if (!(await c.match(f))) { const r = await fetch(f, { cache: 'no-cache' }); if (!r.ok) throw new Error(f); await c.put(f, r) }
  self.skipWaiting()
})()))
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== BUILD && k.startsWith('fieldscribe-phone-')) await caches.delete(k)
  await self.clients.claim()
})()))
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url)
  if (e.request.method !== 'GET' || u.origin !== location.origin) return
  e.respondWith((async () => {
    const c = await caches.open(BUILD)
    const hit = await c.match(e.request, { ignoreSearch: true }) || (e.request.mode === 'navigate' ? await c.match('./index.html') : null)
    return hit || fetch(e.request)
  })())
})
