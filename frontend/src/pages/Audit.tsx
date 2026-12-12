import { useEffect, useMemo, useState } from 'react'
import { motion } from 'framer-motion'
import { ShieldCheck, ShieldAlert, RotateCcw, Skull, RefreshCw, Link2, Check, X, Minus, Laptop, Lock, Loader2, Eraser, Scissors, UserX, Hash as HashIcon } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../lib/api'
import { JsonView, Panel, Spinner, useFetch, useToast } from '../components/ui'
import { useAuth } from '../components/Auth'

const EVENT_COLOR: Record<string, string> = {
  INCIDENT_OPENED: '#ffa733', RECORD_SIGNED: '#3ee07f', INCIDENT_UPDATED: '#35d0f0', HANDOVER_ACK: '#c08bff',
  ENTRY_AMENDED: '#f3cf3a', ENTRY_VOIDED: '#ff8f6b', HISTORY_NOTED: '#c08bff', VOICE_ENROLLED: '#8a979f',
}
const ATTACK_ICON: Record<string, any> = { edit: Skull, rehash: HashIcon, signer: UserX, delete: Eraser, truncate: Scissors }
const CHECKS: [string, string, string][] = [
  ['order', 'Sequence', 'Block numbers run on with no gap: a deleted block leaves a hole'],
  ['payload', 'Payload hash', 'SHA-256 of the stored clinical payload equals the hash written when it was signed'],
  ['header', 'Block hash', 'SHA-256 of the header (number, time, incident, event, payload hash, previous hash, signer)'],
  ['link', 'Link', 'This block stores the hash of the block before it, so history cannot be re-ordered or re-written'],
  ['signature', 'Ed25519 signature', 'Signed with this device’s private key: re-hashing an edited block cannot forge it'],
]
const BROWSER_NAME: Record<string, string> = { order: 'sequence gap', payload: 'payload hash', header: 'block hash', link: 'link', signature: 'signature' }
const label = (t: string) => t.toLowerCase().replace(/_/g, ' ')

// ---------------------------------------------------------------- independent re-check in the browser (WebCrypto)

const enc = new TextEncoder()
const hex = (b: ArrayBuffer) => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('')
const sha = async (s: string) => hex(await crypto.subtle.digest('SHA-256', enc.encode(s)))
const J = (v: any) => JSON.stringify(v ?? null)
function headerJson(b: any) {
  const base = `{"event_type":${J(b.event_type)},"incident_id":${J(b.incident_id)},"payload_hash":${J(b.payload_hash)},"prev_hash":${J(b.prev_hash)},"seq":${b.seq}`
  return b.hv && b.hv >= 2 ? `${base},"signer":${J(b.signer)},"ts":${J(b.ts)},"v":${b.hv}}` : `${base},"ts":${J(b.ts)}}`
}
const b64 = (s: string) => Uint8Array.from(atob(s), c => c.charCodeAt(0))
const fromHex = (h: string) => new Uint8Array((h.match(/../g) || []).map(x => parseInt(x, 16)))

async function browserVerify(blocks: any[], pub: string) {
  const asc = [...blocks].sort((a, b) => a.seq - b.seq)
  let key: CryptoKey | null = null
  try { key = await crypto.subtle.importKey('raw', b64(pub), { name: 'Ed25519' } as any, false, ['verify']) } catch { key = null }
  const bad: Record<number, string[]> = {}
  let prev = '0'.repeat(64), prevSeq = asc.length ? asc[0].seq - 1 : 0, payloads = 0, sigs = 0
  for (const b of asc) {
    const issues: string[] = []
    if (b.seq !== prevSeq + 1) issues.push('sequence gap')
    if (b.payload_raw != null) { payloads++; if ((await sha(b.payload_raw)) !== b.payload_hash) issues.push('payload hash') }
    if ((await sha(headerJson(b))) !== b.hash) issues.push('block hash')
    if (b.prev_hash !== prev) issues.push('link')
    if (key) {
      sigs++
      try { if (!(await crypto.subtle.verify({ name: 'Ed25519' } as any, key, b64(b.signature), fromHex(b.hash)))) issues.push('signature') }
      catch { issues.push('signature') }
    }
    if (issues.length) bad[b.seq] = issues
    prev = b.hash; prevSeq = b.seq
  }
  return { blocks: asc.length, payloads, sigs, sigSupported: !!key, bad, valid: !Object.keys(bad).length }
}

// ----------------------------------------------------------------------------------------------------- page

export default function Audit() {
  const toast = useToast()
  const { can } = useAuth()
  const admin = can('admin')
  const { data: blocks, reload } = useFetch(() => api.ledgerAll(2000), [])
  const { data: v, reload: rv } = useFetch(() => api.verify(true), [])
  const { data: atk } = useFetch(() => api.attacks(), [])
  const [sel, setSel] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [last, setLast] = useState<any>(null)
  const [bv, setBv] = useState<any>(null)
  const bad = useMemo(() => new Map<number, string[]>((v?.problems || []).map((p: any) => [p.seq, p.issues])), [v])
  const checks = useMemo(() => new Map<number, any>((v?.checks || []).map((c: any) => [c.seq, c])), [v])
  useEffect(() => { if (blocks) setSel((s: any) => blocks.find((b: any) => b.seq === s?.seq) || (last ? blocks.find((b: any) => b.seq === last.seq) : null) || blocks[0]) }, [blocks])
  const refresh = async () => { await Promise.all([reload(), rv()]); setBv(null); window.dispatchEvent(new Event('fs:refresh')) }
  const tamper = async (mode: string) => {
    setBusy(mode)
    try {
      const r: any = await api.tamper(mode)
      setLast(r.tamper)
      toast('err', `Attack: ${r.tamper.change}. ${r.verify.valid ? 'Not detected?!' : `Caught at block #${r.verify.first_bad_seq}.`}`)
      await refresh()
    } catch (e: any) { toast('err', e.message) } finally { setBusy(null) }
  }
  const restore = async () => {
    setBusy('restore')
    try { const r: any = await api.restore(); setLast(null); toast('ok', `Original blocks restored (${r.restore.restored}). Chain verifies again.`); await refresh() }
    catch (e: any) { toast('err', e.message) } finally { setBusy(null) }
  }
  const recheck = async () => {
    if (!blocks || !atk) return
    setBusy('browser')
    try { setBv(await browserVerify(blocks, atk.public_key)) } catch (e: any) { toast('err', 'Browser check failed: ' + e.message) } finally { setBusy(null) }
  }
  const asc = useMemo(() => [...(blocks || [])].reverse(), [blocks])
  const firstBad = v?.first_bad_seq
  const shown = asc.length > 160 ? asc.slice(-160) : asc

  return (
    <div className="max-w-[1600px] mx-auto space-y-4">
      <div>
        <h1 className="font-num text-[34px] font-semibold leading-none">Audit ledger</h1>
        <p className="text-dim mt-1.5">Every open, signature, amendment and handover is a signed block chained to the one before. Change one byte of history and verification names the block and the check that failed.</p>
      </div>

      <div className="grid grid-cols-12 gap-4">
        <div className={clsx('col-span-12 lg:col-span-5 rounded-[10px] border p-5', v?.valid === false ? 'border-alarm/60 bg-alarm/[.06]' : 'border-hr/40 bg-hr/[.04]')}>
          {!v ? <Spinner /> : <>
            <div className="flex items-center gap-5">
              <motion.div key={String(v.valid) + v.blocks} initial={{ scale: .7, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}>
                {v.valid ? <ShieldCheck size={64} className="text-hr" strokeWidth={1.5} /> : <ShieldAlert size={64} className="text-alarm" strokeWidth={1.5} />}
              </motion.div>
              <div className="min-w-0">
                <div className={clsx('font-num text-[34px] font-semibold leading-none', v.valid ? 'text-hr' : 'text-alarm')}>{v.valid ? 'Chain verified' : `Tampering at block #${firstBad}`}</div>
                <div className="text-dim mt-1.5 text-[14px]">{v.blocks} blocks replayed · {v.algorithm}</div>
                <div className="text-[13px] text-faint mt-0.5">Device key {v.key_id} · checked {new Date(v.verified_at).toLocaleTimeString('en-GB')}
                  {v.checkpoint && ` · signed head #${v.checkpoint.seq}`}</div>
              </div>
            </div>
            {!v.valid && (
              <ul className="mt-3 space-y-1">
                {v.problems.map((p: any, i: number) => (
                  <li key={i} className="text-[13.5px] text-alarm"><b>#{p.seq}</b> {label(p.event_type)}: {p.issues.join('; ')}</li>
                ))}
              </ul>
            )}
            <div className="mt-3 pt-3 border-t border-line/70">
              <button className="btn-sec h-8" onClick={recheck} disabled={!!busy || !blocks}>{busy === 'browser' ? <Loader2 size={14} className="animate-spin" /> : <Laptop size={14} />}Re-check in this browser</button>
              {bv && (
                <div className={clsx('text-[13px] mt-2', bv.valid ? 'text-hr' : 'text-alarm')}>
                  {bv.valid ? 'Independently confirmed' : `Browser found problems at #${Object.keys(bv.bad).join(', #')}`}: {bv.blocks} blocks, {bv.payloads} payloads re-hashed,
                  {bv.sigSupported ? ` ${bv.sigs} Ed25519 signatures checked with WebCrypto` : ' signatures not supported by this browser (server checked them)'}. Nothing here trusts the server’s verdict.
                </div>
              )}
            </div>
          </>}
        </div>

        <Panel className="col-span-12 lg:col-span-7" title="Tamper drill" sub={admin ? 'Attack the database directly, bypassing the app, the way an insider might. Each one is caught differently.' : 'Supervisors run the drill; everyone can watch and verify'}>
          {admin ? (
            <>
              <div className="grid sm:grid-cols-2 gap-2">
                {(atk?.attacks || []).map((a: any) => {
                  const I = ATTACK_ICON[a.mode] || Skull
                  return (
                    <button key={a.mode} className="btn-danger justify-start h-auto py-2 text-left" disabled={!!busy || v?.valid === false} onClick={() => tamper(a.mode)}>
                      {busy === a.mode ? <Loader2 size={15} className="animate-spin shrink-0" /> : <I size={15} className="shrink-0" />}<span className="text-[13.5px]">{a.label}</span>
                    </button>
                  )
                })}
              </div>
              <div className="flex flex-wrap gap-2 mt-3">
                <button className="btn-sec" disabled={!!busy || v?.valid !== false} onClick={restore}>{busy === 'restore' ? <Loader2 size={15} className="animate-spin" /> : <RotateCcw size={15} />}Restore original</button>
                <button className="btn-ghost" onClick={refresh} disabled={!!busy}><RefreshCw size={15} />Re-verify</button>
              </div>
              {last && <p className="text-[13px] text-dim mt-2.5">Last attack: <b className="text-ink">{last.change}</b> (block #{last.seq}). Select the red block below to see which check failed.</p>}
              {v?.valid === false && !last && <p className="text-[13px] text-warn mt-2.5">The chain is already broken. Restore it before running another attack.</p>}
            </>
          ) : (
            <div className="text-[14px] text-dim flex items-start gap-2.5"><Lock size={16} className="mt-0.5 shrink-0" />
              <p>Only a supervisor can run attacks on this device. You can still replay the chain and re-check every hash and signature yourself with “Re-check in this browser”.
                Blocks of other crews’ or hospitals’ patients show only their hashes, so the chain stays verifiable without exposing their records.</p>
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Chain" sub={`Oldest on the left${asc.length > shown.length ? ` (newest ${shown.length} of ${asc.length} shown)` : ''}. Each block stores the hash of the one before it.`}>
        {!blocks ? <Spinner /> : (
          <div className="overflow-x-auto pb-2">
            <div className="flex items-center gap-0 min-w-max py-2">
              {shown.map((b: any, i: number) => {
                const isBad = bad.has(b.seq)
                const afterBad = firstBad != null && b.seq > firstBad && !isBad
                const c = isBad ? '#ff4b4b' : EVENT_COLOR[b.event_type] || '#8a979f'
                const gap = i > 0 && b.seq !== shown[i - 1].seq + 1
                return (
                  <div key={b.seq} className="flex items-center">
                    {i > 0 && (gap
                      ? <div className="w-10 flex items-center justify-center text-alarm text-[11px] font-mono" title="Missing blocks">✂ gap</div>
                      : <div className="w-6 h-px" style={{ background: isBad && bad.get(b.seq)?.some(x => x.includes('link')) ? '#ff4b4b' : '#242e36' }} />)}
                    <button onClick={() => setSel(b)} title={`#${b.seq} ${b.event_type}${isBad ? ' · ' + bad.get(b.seq)!.join('; ') : ''}`}
                      className={clsx('w-[86px] rounded-md border p-2 text-left transition-colors', sel?.seq === b.seq ? 'bg-raise' : 'bg-black', afterBad && 'opacity-60')}
                      style={{ borderColor: isBad ? '#ff4b4b' : sel?.seq === b.seq ? c : '#182027' }}>
                      <div className="flex items-center justify-between"><span className="num text-[18px] font-semibold" style={{ color: c }}>#{b.seq}</span>
                        {isBad ? <ShieldAlert size={13} className="text-alarm" /> : b.redacted ? <Lock size={11} className="text-faint" /> : null}</div>
                      <div className="font-mono text-[10px] text-faint truncate">{b.hash.slice(0, 8)}</div>
                      <div className="h-1 rounded-full mt-1.5" style={{ background: c, opacity: .7 }} />
                    </button>
                  </div>
                )
              })}
              {v?.truncated && (
                <div className="flex items-center"><div className="w-6 h-px bg-alarm" />
                  <div className="w-[120px] rounded-md border border-dashed border-alarm p-2 text-[12px] text-alarm">#{v.truncated.last_seq + 1}–#{v.truncated.expected_seq} cut off (signed head)</div>
                </div>
              )}
            </div>
          </div>
        )}
        <div className="flex flex-wrap gap-3 text-[12px] text-dim mt-1">
          {Object.entries(EVENT_COLOR).map(([k, c]) => <span key={k} className="flex items-center gap-1.5"><span className="w-2.5 h-1 rounded-full" style={{ background: c }} />{label(k)}</span>)}
        </div>
      </Panel>

      {sel && (
        <div className="grid grid-cols-12 gap-4">
          <Panel className="col-span-12 lg:col-span-5" title={`Block #${sel.seq}`} sub={`${label(sel.event_type)} · ${new Date(sel.ts).toLocaleString('en-GB')}`}>
            <dl className="space-y-2.5 text-[13px]">
              {[['Incident', sel.incident_id || '—'], ['Signer', sel.signer], ['Key id', sel.key_id], ['Header', sel.hv >= 2 ? 'v2 (signer sealed)' : 'v1']].map(([k, val]) => (
                <div key={k} className="grid grid-cols-[110px_1fr]"><dt className="text-dim">{k}</dt><dd>{val}</dd></div>
              ))}
              {[['Payload hash', sel.payload_hash], ['Previous hash', sel.prev_hash], ['Block hash', sel.hash]].map(([k, val]) => (
                <div key={k} className="grid grid-cols-[110px_1fr]"><dt className="text-dim">{k}</dt><dd className="font-mono text-[11px] break-all text-ink/80">{val}</dd></div>
              ))}
            </dl>
            <div className="mt-3 space-y-1.5">
              {CHECKS.map(([k, name, why]) => {
                const c = checks.get(sel.seq)
                const ok = c ? c[k] : undefined
                const bvBad = bv?.bad?.[sel.seq]
                return (
                  <div key={k} className={clsx('rounded-md px-3 py-1.5 text-[13px] flex items-start gap-2', ok === false ? 'bg-alarm/10' : 'bg-raise/50')}>
                    {ok === false ? <X size={15} className="text-alarm mt-0.5 shrink-0" /> : ok ? <Check size={15} className="text-hr mt-0.5 shrink-0" /> : <Minus size={15} className="text-faint mt-0.5 shrink-0" />}
                    <div><span className={ok === false ? 'text-alarm font-medium' : 'text-ink'}>{name}</span>
                      {k === 'payload' && sel.redacted && <span className="text-faint"> · payload not visible to you (hash still checked)</span>}
                      {bv && (k !== 'signature' || bv.sigSupported) && (k !== 'payload' || !sel.redacted) && (
                        <span className={clsx('ml-1.5 text-[12px]', bvBad?.includes(BROWSER_NAME[k]) ? 'text-alarm' : 'text-faint')}>· browser: {bvBad?.includes(BROWSER_NAME[k]) ? 'fails' : 'passes'}</span>)}
                      <div className="text-[12px] text-dim">{why}</div></div>
                  </div>
                )
              })}
            </div>
            <div className={clsx('mt-3 rounded-md px-3 py-2 text-[13px] flex items-center gap-2', bad.has(sel.seq) ? 'bg-alarm/10 text-alarm' : 'bg-hr/10 text-hr')}>
              {bad.has(sel.seq) ? <ShieldAlert size={15} /> : <Link2 size={15} />}
              {bad.has(sel.seq) ? bad.get(sel.seq)!.join('; ') : 'Hash, link and Ed25519 signature verified'}
            </div>
          </Panel>
          <Panel className="col-span-12 lg:col-span-7" title="Signed payload" sub="Canonical JSON (sorted keys) that the payload hash commits to">
            {sel.redacted ? <p className="text-[14px] text-dim flex items-center gap-2"><Lock size={15} />{sel.payload.reason}. The hashes and signature on the left still prove it has not changed.</p>
              : <JsonView data={sel.payload} max="420px" />}
          </Panel>
        </div>
      )}
    </div>
  )
}

