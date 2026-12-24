// The app's engine: Python backend and speech models, off the main thread so the screens stay smooth.
import { loadPyodide } from './py/pyodide.mjs'
import * as ort from './ort/ort.wasm.min.mjs'

const PACKAGES = ["httpx", "numpy", "pydantic", "fastapi", "cryptography", "pillow", "typing-inspection", "annotated-doc"]
const MODEL_PARTS = ["medasr.0.bin", "medasr.1.bin", "medasr.2.bin", "medasr.3.bin"]
const MODEL_SHA = {"medasr.0.bin": "22c663f1fdabeab7092fd82865d4d4eb8811d364f49390d303efd116d30c185e", "medasr.1.bin": "85b4219bca0e7dae9df90658459ef7c00da19c4d60c55b37b0c97d0439a4d1ce", "medasr.2.bin": "0f755b2461ca1399c93c0cf5200411ae4cdf06e13573a99e686684fbf77678b5", "medasr.3.bin": "aa2d5f3088833d883dd46236f6f13e369b886f9e84c8aabc7e2dcde49c8b6deb"}
let py, call, saveTimer = 0, medasr = null, gtcrn = null
const say = (step, part) => postMessage({ t: 'progress', step, part })
const get = async u => { const r = await fetch(u); if (!r.ok) throw new Error(`${u}: ${r.status}`); return new Uint8Array(await r.arrayBuffer()) }
const sync = load => new Promise((ok, no) => py.FS.syncfs(load, e => e ? no(e) : ok()))
let chain = Promise.resolve(), queue = Promise.resolve()
const save = () => (chain = chain.then(() => sync(false)).catch(e => postMessage({ t: 'warn', m: 'Could not save to this phone: ' + e })))

ort.env.wasm.numThreads = 1
ort.env.wasm.wasmPaths = new URL('./ort/', import.meta.url).href
ort.env.logLevel = 'error'

// A speech model part: inside the app if it was packaged, otherwise downloaded once, checked, and kept on the phone.
const REMOTE = 'https://raw.githubusercontent.com/saisiddhanthks/FieldScribe/gh-pages/models/'
const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('')
async function part(p) {
  const local = await fetch(new URL('./models/' + p, import.meta.url)).catch(() => null)
  if (local?.ok) return new Uint8Array(await local.arrayBuffer())
  const store = await caches.open('fieldscribe-models')
  const kept = await store.match(REMOTE + p)
  if (kept) return new Uint8Array(await kept.arrayBuffer())
  const r = await fetch(REMOTE + p).catch(() => null)
  if (!r?.ok) throw new Error('Connect to the internet once so the speech model can download (150 MB). Typing works meanwhile.')
  const b = await r.arrayBuffer()
  if (hex(await crypto.subtle.digest('SHA-256', b)) !== MODEL_SHA[p]) throw new Error('the download was damaged. Open the app again to retry.')
  await store.put(REMOTE + p, new Response(b.slice(0)))
  return new Uint8Array(b)
}

async function session(parts, note, load = get) {
  const bufs = []
  let done = 0
  for (const p of parts) { bufs.push(await load(p)); say(note, ++done / parts.length) }
  let all = bufs[0]
  if (bufs.length > 1) {
    all = new Uint8Array(bufs.reduce((a, b) => a + b.length, 0))
    let o = 0
    while (bufs.length) { const b = bufs.shift(); all.set(b, o); o += b.length }
  }
  return ort.InferenceSession.create(all, { executionProviders: ['wasm'], graphOptimizationLevel: 'all' })
}
const speech = () => medasr ||= session(MODEL_PARTS, 'speech', part).then(s => { postMessage({ t: 'speech' }); return s }).catch(e => { medasr = null; throw e })
const filter = () => gtcrn ||= session([new URL('./models/gtcrn_simple.onnx', import.meta.url)], 'filter').catch(e => { gtcrn = null; throw e })

self.runMedasr = async (x, T) => {
  const s = await speech()
  const mask = new BigInt64Array(T).fill(1n)
  const r = await s.run({ x: new ort.Tensor('float32', x, [1, T, 128]), mask: new ort.Tensor('int64', mask, [1, T]) })
  const n = Number(r.logits_len.data[0])
  return r.logits.data.slice(0, n * 512)
}
self.runDenoise = async (spec, T) => {
  const s = await filter()
  const out = new Float32Array(spec.length)
  let a = new ort.Tensor('float32', new Float32Array(2 * 16 * 16 * 33), [2, 1, 16, 16, 33])
  let b = new ort.Tensor('float32', new Float32Array(2 * 3 * 16), [2, 3, 1, 1, 16])
  let c = new ort.Tensor('float32', new Float32Array(2 * 33 * 16), [2, 1, 33, 16])
  for (let i = 0; i < T; i++) {
    const r = await s.run({ mix: new ort.Tensor('float32', spec.slice(i * 514, (i + 1) * 514), [1, 257, 1, 2]), conv_cache: a, tra_cache: b, inter_cache: c })
    out.set(r.enh.data, i * 514)
    a = r.conv_cache_out; b = r.tra_cache_out; c = r.inter_cache_out
  }
  return out
}

async function boot() {
  say('engine', 0)
  py = await loadPyodide({ indexURL: new URL('./py/', import.meta.url).href })
  say('engine', 0.35)
  await py.loadPackage(PACKAGES, { messageCallback: () => {} })
  say('engine', 0.6)
  py.FS.mkdirTree('/app')
  py.unpackArchive(await get(new URL('./py/pure.zip', import.meta.url)), 'zip', { extractDir: '/app' })
  py.unpackArchive(await get(new URL('./py/app.zip', import.meta.url)), 'zip', { extractDir: '/app' })
  py.FS.mkdirTree('/data')
  py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data')
  await sync(true)
  say('app', 0.75)
  await py.runPythonAsync(py.FS.readFile('/app/boot.py', { encoding: 'utf8' }))
  await py.runPythonAsync('await start()')
  await sync(false)
  call = py.globals.get('call')
  postMessage({ t: 'ready' })
  const tick = py.globals.get('tick')
  setInterval(() => { queue = queue.then(() => tick()).catch(() => {}) }, 5000)
  speech().catch(e => postMessage({ t: 'warn', m: 'The speech model could not be loaded: ' + e.message }))
}

onmessage = ({ data: m }) => {
  // one request at a time: SQLite and the ledger keep their order, exactly as on the laptop
  queue = queue.then(async () => {
    let body, hs
    try {
      body = py.toPy(m.body || new Uint8Array(0)); hs = py.toPy(m.headers || {})
      const r = await call(m.method, m.url, hs, py.globals.get('bytes')(body))
      const [status, headers, data] = [r.get(0), JSON.parse(r.get(1)), r.get(2)]
      const buf = data.toJs ? data.toJs() : data
      data.destroy?.(); r.destroy()
      if (m.method !== 'GET' && status < 500) await save()          // on disk before the screen says "signed"
      else if (m.method === 'GET') { clearTimeout(saveTimer); saveTimer = setTimeout(save, 4000) }
      const copy = new Uint8Array(buf)
      postMessage({ t: 'res', id: m.id, status, headers, data: copy }, [copy.buffer])
    } catch (e) {
      const d = new TextEncoder().encode(JSON.stringify({ detail: 'Something went wrong in the app: ' + String(e).split('\n').slice(-2).join(' ').slice(0, 300) }))
      postMessage({ t: 'res', id: m.id, status: 500, headers: { 'content-type': 'application/json' }, data: d })
    } finally { body?.destroy?.(); hs?.destroy?.() }
  })
}
boot().catch(e => postMessage({ t: 'fail', m: String(e).slice(-900) }))
