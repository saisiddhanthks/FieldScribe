import { useState } from 'react'
import { Wifi, WifiOff, UploadCloud, GitMerge, Cpu, KeyRound, Database, RotateCcw, Loader2, Lock, Server, Laptop } from 'lucide-react'
import clsx from 'clsx'
import { api, fmtDT, fmtShort } from '../lib/api'
import { Empty, Numeric, Panel, Spinner, useFetch, useToast } from '../components/ui'

export default function Device() {
  const toast = useToast()
  const { data: s, reload } = useFetch(api.sync, [], 4000)
  const { data: sys, reload: rs } = useFetch(api.system, [])
  const { data: incs } = useFetch(api.incidents, [])
  const [busy, setBusy] = useState('')
  const bump = () => { reload(); rs(); window.dispatchEvent(new Event('fs:refresh')) }
  const act = async (k: string, fn: () => Promise<any>, ok: (r: any) => string) => {
    setBusy(k)
    try { const r = await fn(); toast('ok', ok(r)) } catch (e: any) { toast('err', e.message) } finally { setBusy(''); bump() }
  }
  const live = (incs || []).find((i: any) => i.status !== 'handed_over')
  return (
    <div className="max-w-[1600px] mx-auto space-y-4">
      <div>
        <h1 className="font-num text-[34px] font-semibold leading-none">Sync & device</h1>
        <p className="text-dim mt-1.5">The ambulance keeps working in dead zones. Every signature goes into a queue here and sends by itself as soon as the hospital hub can be reached.</p>
      </div>
      {!s ? <Spinner /> : <>
        <SyncPath s={s} />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Numeric label="Waiting to send" value={s.queued} color={s.queued ? '#ffa733' : '#3ee07f'} hint={s.queued ? `${(s.queued_bytes / 1024).toFixed(1)} KB, signed and safe here` : 'Nothing waiting'} />
          <Numeric label="Received by the hub" value={s.synced} color="#35d0f0" hint="each one confirmed by a receipt" />
          <Numeric label="Last sent" size="md" value={s.last_sync ? fmtShort(s.last_sync) : 'Never'} color="#f2f4f5" hint={s.automatic ? 'Sends by itself every few seconds' : 'Automatic sending is off'} />
          <Numeric label="Clashes settled" value={s.conflicts} color={s.conflicts ? '#c08bff' : '#55626b'} hint="hospital's choice kept, crew's kept in the ledger" />
        </div>
      </>}
      <div className="grid grid-cols-12 gap-4">
        <Panel className="col-span-12 lg:col-span-5" title="Dead-zone drill" sub="Walk judges through an offline run">
          <ol className="space-y-3 text-[14px]">
            <Step n={1} t="Cut the signal" d="Switch the device offline. Capture and signing keep working.">
              <button className={clsx(s?.online ? 'btn-sec' : 'btn-pri')} onClick={() => act('net', () => api.setOnline(!s?.online), r => r.online ? `Online · ${r.sync?.synced_now ?? 0} sent` : 'Offline · records queue here')}>
                {s?.online ? <WifiOff size={15} /> : <Wifi size={15} />}{s?.online ? 'Go offline' : 'Restore signal'}
              </button>
            </Step>
            <Step n={2} t="Hospital redirects the ambulance" d="The hospital changes the destination while the ambulance has no signal.">
              <button className="btn-sec" disabled={!live || busy === 'hub'} onClick={() => act('hub', () => api.hubEdit(live.id), r => `Hospital chose ${r.destination} for ${live.vehicle}`)}><GitMerge size={15} />Redirect to another hospital</button>
            </Step>
            <Step n={3} t="Signal returns" d="Queued records send by themselves within seconds and the new destination arrives. This button does it at once.">
              <button className="btn-pri" disabled={!s?.online || busy === 'sync'} onClick={() => act('sync', async () => { const r: any = await api.runSync(); if (!r.ok) throw new Error(r.error); return r }, r => `${r.synced_now} sent to ${r.where.name}`)}>
                {busy === 'sync' ? <Loader2 size={15} className="animate-spin" /> : <UploadCloud size={15} />}Sync now
              </button>
            </Step>
          </ol>
        </Panel>
        <Panel className="col-span-12 lg:col-span-7" title="Outbox" sub="Most recent 60 items">
          {!s?.items?.length ? <Empty title="Outbox empty" /> : (
            <div className="overflow-auto max-h-[420px] -mx-4">
              <table className="tbl w-full">
                <thead className="sticky top-0 bg-panel"><tr><th>#</th><th>Kind</th><th>Incident</th><th>Size</th><th>Created</th><th>Status</th></tr></thead>
                <tbody>{s.items.map((i: any) => (
                  <tr key={i.id}>
                    <td className="num text-[15px] text-dim">{i.id}</td><td>{i.kind}</td><td className="text-dim">{i.incident_id}</td>
                    <td className="num text-[15px] text-dim">{i.bytes} B</td><td className="text-dim">{fmtDT(i.created_at)}</td>
                    <td title={i.note || ''}>
                      <span className={clsx('chip', i.status === 'queued' ? 'bg-warn/15 text-warn' : i.status === 'conflict' ? 'bg-co2/15 text-co2' : 'bg-hr/10 text-hr')}>{i.status}</span>
                      {i.note && <div className="text-[11px] text-faint mt-0.5 max-w-[240px]">{i.note}</div>}
                    </td>
                  </tr>))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
      {sys && (
        <div className="grid grid-cols-12 gap-4">
          <Panel className="col-span-12 md:col-span-6" title={<span className="flex items-center gap-2"><Lock size={16} />Device database</span>}
            sub="Lives on this laptop or tablet; works with no network">
            <dl className="text-[14px] space-y-1.5">
              <Row k="Engine" v={<span className={sys.database.encrypted ? 'text-hr' : 'text-warn'}>{sys.database.engine}</span>} />
              <Row k="File" v={`${sys.database.file} · ${sys.database.size_kb} KB`} />
            </dl>
            {!sys.database.encrypted && <p className="text-[12px] text-warn mt-2">Not encrypted. Run <span className="font-mono">pip install sqlcipher3-wheels</span> and restart; the existing file is converted automatically.</p>}
            {sys.database.encrypted && <p className="text-[12px] text-faint mt-2">AES-256 at rest. A copied database file is unreadable without the device key in backend/.env.</p>}
          </Panel>
          <Panel className="col-span-12 md:col-span-6" title={<span className="flex items-center gap-2"><Server size={16} />Hospital hub</span>}
            sub="Where records go">
            <dl className="text-[14px] space-y-1.5">
              <Row k="Engine" v={<span className={sys.hub.real ? 'text-hr' : 'text-warn'}>{sys.hub.name}</span>} />
              {sys.hub.url && <Row k="Server" v={<span className="font-mono text-[12px]">{sys.hub.url}</span>} />}
              <Row k="Status" v={sys.hub.ok ? <span className="text-hr">Connected</span> : <span className="text-alarm">{sys.hub.error || 'Unreachable'}</span>} />
              {sys.hub.ok && <Row k="Holds" v={`${sys.hub.incidents} incidents · ${sys.hub.items} items`} />}
            </dl>
            {!sys.hub.real && <p className="text-[13px] text-dim mt-2">To send to a real hospital computer: run <span className="font-mono">python hub_server.py</span> there, paste the two lines it prints into <span className="font-mono">backend/.env</span> here, and restart FieldScribe. Everything already recorded is sent across.</p>}
          </Panel>
          <Panel className="col-span-12 md:col-span-4" title={<span className="flex items-center gap-2"><Cpu size={16} />Speech engine</span>}>
            <dl className="text-[14px] space-y-1.5">
              <Row k="Engine" v={sys.asr.engine || 'Not installed'} /><Row k="Model" v={`whisper-${sys.asr.model} · ${sys.asr.compute_type} · ${sys.asr.device}`} />
              <Row k="Status" v={sys.asr.available ? (sys.asr.loaded ? 'Loaded in memory' : 'Ready, loads on first use') : 'pip install faster-whisper'} />
            </dl>
            {sys.asr.available && !sys.asr.loaded && <button className="btn-sec mt-3" disabled={busy === 'warm'} onClick={() => act('warm', api.asrWarmup, r => `Model loaded in ${r.seconds}s`)}>{busy === 'warm' ? <Loader2 size={15} className="animate-spin" /> : <Cpu size={15} />}Load model now</button>}
          </Panel>
          <Panel className="col-span-12 md:col-span-4" title={<span className="flex items-center gap-2"><KeyRound size={16} />Device signing key</span>}>
            <dl className="text-[14px] space-y-1.5"><Row k="Algorithm" v={sys.device_key.algorithm} /><Row k="Key id" v={sys.device_key.key_id} /></dl>
            <div className="font-mono text-[11px] text-dim break-all mt-2 bg-black border border-line rounded p-2">{sys.device_key.public_key}</div>
            <p className="text-[12px] text-faint mt-2">The private key never leaves this device. The ED verifies blocks with this public key.</p>
          </Panel>
          <Panel className="col-span-12 md:col-span-4" title={<span className="flex items-center gap-2"><Database size={16} />Local store</span>}>
            <div className="grid grid-cols-3 gap-2">{Object.entries(sys.counts).map(([k, v]: any) => <div key={k} className="rounded border border-line bg-black px-2 py-1.5"><div className="num text-[22px] font-semibold leading-none">{v}</div><div className="text-[12px] text-dim">{k}</div></div>)}</div>
            <p className="text-[12px] text-faint mt-2">{sys.privacy}</p>
            <button className="btn-ghost mt-2 text-warn" disabled={busy === 'seed'} onClick={() => { if (confirm('Delete all local data and reload the demo incidents?')) act('seed', api.reseed, () => 'Demo data reloaded') }}><RotateCcw size={15} />Reset demo data</button>
          </Panel>
        </div>
      )}
    </div>
  )
}

function Step({ n, t, d, children }: any) {
  return (
    <li className="flex gap-3">
      <span className="num text-[22px] font-semibold text-faint w-5">{n}</span>
      <div className="flex-1"><div className="font-medium">{t}</div><div className="text-dim text-[13px] mb-2">{d}</div>{children}</div>
    </li>
  )
}
function Row({ k, v }: { k: string; v: any }) {
  return <div className="grid grid-cols-[90px_1fr]"><dt className="text-dim">{k}</dt><dd>{v}</dd></div>
}

/** The answer to "where does it sync?", as a picture. */
function SyncPath({ s }: { s: any }) {
  const ok = s.state === 'synced' || s.state === 'waiting'
  const c = ok ? '#3ee07f' : '#ffa733'
  const word: Record<string, string> = { synced: 'Everything is sent', waiting: `Sending ${s.queued} item${s.queued === 1 ? '' : 's'}`, offline: 'No signal: queued on this laptop', unreachable: 'Cannot reach the hub: will keep trying' }
  return (
    <section className="panel p-4 grid md:grid-cols-[1fr_minmax(160px,220px)_1fr] gap-4 items-center" aria-label="Where records go">
      <div className="flex items-center gap-3"><Laptop size={28} className="text-spo2 shrink-0" /><div><div className="font-medium">This ambulance laptop</div><div className="text-[13px] text-dim">Signs and encrypts every record. Works with no signal.</div></div></div>
      <div className="text-center"><div className="h-0.5 rounded-full" style={{ background: ok ? c : `repeating-linear-gradient(90deg, ${c} 0 8px, transparent 8px 16px)` }} /><div className="text-[13.5px] mt-1.5" style={{ color: c }}>{word[s.state]}</div></div>
      <div className="flex items-center gap-3"><Server size={28} className={clsx('shrink-0', s.where.real ? 'text-hr' : 'text-warn')} /><div className="min-w-0"><div className="font-medium">{s.where.name}</div><div className="text-[13px] text-dim">{s.where.text}</div></div></div>
      {s.error && <p className="md:col-span-3 text-[13.5px] text-warn" role="alert">{s.error}</p>}
    </section>
  )
}
