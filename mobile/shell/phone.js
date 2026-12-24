/* Runs before the FieldScribe screens. Requests to /api go to the engine inside the app instead of a server. */
(() => {
  const real = window.fetch.bind(window)
  const native = window.FSNative
  const worker = new Worker(new URL('./worker.js', document.currentScript.src), { type: 'module' })
  const waiting = new Map()
  let id = 0, up
  const ready = new Promise(ok => (up = ok))
  const isApi = u => { try { const x = new URL(u, location.href); return x.origin === location.origin && x.pathname.startsWith('/api/') ? x.pathname + x.search : null } catch { return null } }

  window.fetch = async (input, init = {}) => {
    const req = input instanceof Request ? input : null
    const url = isApi(req ? req.url : input)
    if (!url) return real(input, init)
    await ready
    const probe = new Response(init.body ?? null)
    const body = init.body != null ? new Uint8Array(await probe.arrayBuffer()) : null
    const headers = Object.fromEntries(new Headers(init.headers || {}))
    if (!headers['content-type'] && probe.headers.get('content-type')) headers['content-type'] = probe.headers.get('content-type')
    const n = ++id
    const r = await new Promise(ok => { waiting.set(n, ok); worker.postMessage({ id: n, method: (init.method || 'GET').toUpperCase(), url, headers, body }) })
    return new Response([204, 304].includes(r.status) ? null : r.data, { status: r.status, headers: r.headers })
  }

  // ---- files (PDF, exports): the phone's own viewer or share sheet
  const b64 = async blob => new Promise(ok => { const f = new FileReader(); f.onload = () => ok(f.result.split(',')[1]); f.readAsDataURL(blob) })
  const offer = async (blob, name) => {
    if (native) return native.openFile(name, blob.type || 'application/octet-stream', await b64(blob))
    const file = new File([blob], name, { type: blob.type })
    const box = document.createElement('div')
    box.className = 'fsp-sheet'
    box.innerHTML = '<div role="dialog" aria-modal="true"><b></b><button data-a="open">Open</button><button data-a="share">Share or save</button><button data-a="x">Close</button></div>'
    box.querySelector('b').textContent = name
    const url = URL.createObjectURL(blob)
    const can = navigator.canShare && navigator.canShare({ files: [file] })
    if (!can) box.querySelector('[data-a=share]').textContent = 'Download'
    box.onclick = async e => {
      const a = e.target.dataset.a
      if (a === 'open') window.open(url, '_blank')
      if (a === 'share') { if (can) await navigator.share({ files: [file] }).catch(() => {}); else { const l = document.createElement('a'); l.href = url; l.download = name; l.click() } }
      if (a || e.target === box) box.remove()
    }
    document.body.append(box)
  }
  document.addEventListener('click', async e => {
    const a = e.target.closest?.('a[href]')
    if (!a) return
    const url = isApi(a.href)
    if (url) {
      e.preventDefault(); e.stopPropagation()
      const r = await window.fetch(url)
      if (!r.ok) return alertBar('This file could not be made. Try again.')
      const m = /filename="?([^";]+)/.exec(r.headers.get('content-disposition') || '')
      return offer(await r.blob(), m ? m[1] : url.includes('pdf') ? 'handover.pdf' : 'fieldscribe.json')
    }
    if (native && a.download && a.href.startsWith('blob:')) { e.preventDefault(); offer(await (await real(a.href)).blob(), a.download) }
  }, true)

  // ---- start-up screen
  const css = document.createElement('style')
  css.textContent = `
    .fsp-boot{position:fixed;inset:0;z-index:9999;background:#000;color:#f2f4f5;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;gap:14px;padding:32px;font:16px/1.5 Barlow,system-ui,sans-serif;transition:opacity .25s}
    .fsp-boot h1{font:600 38px/1 'Barlow Condensed',Barlow,system-ui,sans-serif;margin:0}.fsp-boot p{margin:0;color:#8a979f;max-width:34ch}
    .fsp-bar{width:min(320px,80vw);height:6px;background:#182027;border-radius:3px;overflow:hidden}.fsp-bar i{display:block;height:100%;width:4%;background:#3ee07f;transition:width .3s}
    .fsp-sheet{position:fixed;inset:0;z-index:9998;background:#000a;display:flex;align-items:flex-end}
    .fsp-sheet>div{width:100%;background:#0b0f12;border-top:1px solid #25303a;padding:20px 16px calc(20px + env(safe-area-inset-bottom));display:grid;gap:10px;color:#f2f4f5;font:16px Barlow,system-ui}
    .fsp-sheet button{min-height:48px;border-radius:8px;border:1px solid #25303a;background:#182027;color:#f2f4f5;font:inherit}
    .fsp-note{position:fixed;left:12px;right:12px;bottom:calc(12px + env(safe-area-inset-bottom));z-index:9997;background:#0b0f12;border:1px solid #25303a;border-radius:8px;padding:12px 14px;color:#f2f4f5;font:14px/1.45 Barlow,system-ui}
    body{padding-top:env(safe-area-inset-top)}`
  document.head.append(css)
  const boot = document.createElement('div')
  boot.className = 'fsp-boot'
  boot.innerHTML = '<h1>FieldScribe</h1><div class="fsp-bar" role="progressbar" aria-label="Starting"><i></i></div><p>Starting. Everything runs on this phone.</p>'
  document.documentElement.append(boot)
  const bar = boot.querySelector('i'), msg = boot.querySelector('p')
  const alertBar = (t, ms = 6000) => { const d = document.createElement('div'); d.className = 'fsp-note'; d.setAttribute('role', 'status'); d.textContent = t; document.body.append(d); if (ms) setTimeout(() => d.remove(), ms); return d }
  let note = null
  const slow = setTimeout(() => { msg.textContent = 'The first start takes longer, while the app unpacks. Later starts are quicker.' }, 9000)
  worker.onmessage = ({ data: m }) => {
    if (m.t === 'res') { waiting.get(m.id)?.(m); waiting.delete(m.id) }
    if (m.t === 'progress') {
      if (m.step !== 'speech') bar.style.width = Math.max(4, m.part * 100) + '%'
      else if (note) note.textContent = `Preparing speech recognition: ${Math.round(m.part * 100)}%. You can already use the rest.`
    }
    if (m.t === 'ready') { clearTimeout(slow); bar.style.width = '100%'; up(); boot.style.opacity = 0; setTimeout(() => boot.remove(), 260); note = alertBar('Preparing speech recognition. The first time, this can take a few minutes. You can already use the rest.', 0); window.__fsReady = true }
    if (m.t === 'speech') { note?.remove(); note = null; window.__fsSpeech = true }
    if (m.t === 'warn') { note?.remove(); note = null; alertBar(m.m, 12000) }
    if (m.t === 'fail') { clearTimeout(slow); msg.textContent = 'FieldScribe could not start. Close the app and open it again. If this keeps happening, update Android System WebView or iOS. Details: ' + m.m }
  }
  worker.onerror = e => { msg.textContent = 'FieldScribe could not start on this phone: ' + (e.message || 'the system browser is too old. Update Android System WebView or iOS.') }
  navigator.storage?.persist?.()
  if (!native && 'serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(() => {})
})()
