import { useEffect, useMemo, useState } from 'react'
import { motion } from 'framer-motion'
import { ShieldCheck, ShieldAlert, RotateCcw, Skull, RefreshCw, Link2, Check, X, Minus, Laptop, Lock, Loader2, Eraser, Scissors, UserX, Hash as HashIcon } from 'lucide-react'
import clsx from 'clsx'
import { api, fmtDT } from '../lib/api'
import { JsonView, Panel, Spinner, useFetch, useToast } from '../components/ui'
import { useAuth } from '../components/Auth'
import { Link } from 'react-router-dom'

const EVENT_COLOR: Record<string, string> = {
  INCIDENT_OPENED: '#ffa733', RECORD_SIGNED: '#3ee07f', INCIDENT_UPDATED: '#35d0f0', HANDOVER_ACK: '#c08bff',
  HUB_EDIT_APPLIED: '#35d0f0', MCI_TRIAGED: '#ff8f6b', ENTRY_AMENDED: '#f3cf3a', ENTRY_VOIDED: '#ff8f6b', HISTORY_NOTED: '#c08bff', VOICE_ENROLLED: '#8a979f',
}
const ATTACK_ICON: Record<string, any> = { edit: Skull, rehash: HashIcon, record: Laptop, signer: UserX, delete: Eraser, truncate: Scissors }
const CHECKS: [string, string, string][] = [
  ['order', 'Sequence', 'Block numbers run on with no gap: a deleted block leaves a hole'],
  ['payload', 'Payload hash', 'SHA-256 of the stored clinical payload equals the hash written when it was signed'],
  ['header', 'Block hash', 'SHA-256 of the header (number, time, incident, event, payload hash, previous hash, signer)'],
  ['link', 'Link', 'This block stores the hash of the block before it, so history cannot be re-ordered or re-written'],
  ['record', 'Patient record', 'What the patient record shows is exactly what was signed here'],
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
  const { data: blocks, reload } = useFetch(() => api.ledgerAll(2000), [], 30000)
  const { data: v, reload: rv } = useFetch(() => api.verify(true), [], 30000)
  const { data: atk } = useFetch(() => api.attacks(), [])
  const [sel, setSel] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [last, setLast] = useState<any>(null)
  const [bv, setBv] = useState<any>(null)
  const [others, setOthers] = useState(false)
  const bad = useMemo(() => new Map<number, string[]>((v?.problems || []).map((p: any) => [p.seq, p.issues])), [v])
  const checks = useMemo(() => new Map<number, any>((v?.checks || []).map((c: any) => [c.seq, c])), [v])
  useEffect(() => { if (blocks) setSel((s: any) => blocks.find((b: any) => b.seq === s?.seq) || (last ? blocks.find((b: any) => b.seq === last.seq) : null) || blocks[0]) }, [blocks])
  const refresh = async () => { await Promise.all([reload(), rv()]); setBv(null); window.dispatchEvent(new Event('fs:refresh')) }
  const tamper = async (mode: string, entry?: string, dose?: number) => {
    setBusy(mode)
    try {
      const r: any = await api.tamper(mode, entry, dose)
      setLast({ ...r.tamper, caught: r.verify.problems.find((p: any) => p.seq === r.tamper.seq)?.issues || r.verify.problems[0]?.issues })
      setSel({ seq: r.tamper.seq })            // show the block that was attacked, not whatever was open before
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
  const hidden = (blocks || []).filter((b: any) => b.redacted).length
  const asc = useMemo(() => [...(blocks || [])].filter((b: any) => others || !b.redacted).reverse(), [blocks, others])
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
                <div className="text-[13px] text-faint mt-0.5">Device key {v.key_id} · checked {fmtDT(v.verified_at, true)}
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
              <DoseDrill disabled={!!busy || v?.valid === false} busy={busy} rev={blocks} onRun={tamper} />
              <div className="text-[13px] text-dim mt-4 mb-1.5">Other attacks</div>
              <div className="grid sm:grid-cols-3 gap-2">
                {(atk?.attacks || []).filter((a: any) => !['edit', 'record', 'rehash'].includes(a.mode)).map((a: any) => {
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
              {last && v?.valid === false && (
                <div className="mt-3 rounded-md border border-alarm/50 bg-alarm/[.07] p-3 text-[14px]" role="status">
                  <div><b>Attack:</b> {last.change} (block #{last.seq}).</div>
                  {last.before != null && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 my-2 num text-[24px] font-semibold">
                      <span className="text-hr">{last.before} {last.unit}</span><span className="text-[13px] font-sans font-normal text-dim">signed</span>
                      <span className="text-faint">→</span>
                      <span className="text-alarm">{last.after} {last.unit}</span><span className="text-[13px] font-sans font-normal text-dim">now shown on the <Link className="text-spo2 underline" to={`/incidents/${last.incident_id}`}>incident page</Link></span>
                    </div>
                  )}
                  <div className="text-alarm"><b>Caught:</b> {(last.caught || []).join('; ')}</div>
                </div>
              )}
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
        {hidden > 0 && <button className="text-[13px] text-spo2 mb-1" onClick={() => setOthers(o => !o)}>{others ? 'Show only my patients' : `Show all ${blocks!.length} blocks (other patients appear as hashes only)`}</button>}
        {!blocks ? <Spinner /> : (
          <div className="overflow-x-auto pb-2">
            <div className="flex items-center gap-0 min-w-max py-2">
              {shown.map((b: any, i: number) => {
                const isBad = bad.has(b.seq)
                const afterBad = firstBad != null && b.seq > firstBad && !isBad
                const c = isBad ? '#ff4b4b' : EVENT_COLOR[b.event_type] || '#8a979f'
                const gap = i > 0 && b.seq !== shown[i - 1].seq + 1 && (others || !hidden) && v?.valid === false
                return (
                  <div key={b.seq} className="flex items-center">
                    {i > 0 && (gap
                      ? <div className="w-10 flex items-center justify-center text-alarm text-[11px] font-mono" title="Missing blocks">✂ gap</div>
                      : <div className="w-6 h-px" style={{ background: isBad && bad.get(b.seq)?.some(x => x.includes('link')) ? '#ff4b4b' : '#242e36' }} />)}
                    <button onClick={() => setSel(b)} title={`#${b.seq} · ${fmtDT(b.ts, true)} · ${b.done}${isBad ? ' · ' + bad.get(b.seq)!.join('; ') : ''}`}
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

      {!!blocks && (
        <Panel title="What was done, and when" sub="One line per block, read from the signed contents">
          <ol className="max-h-[360px] overflow-auto divide-y divide-line">
            {[...asc].reverse().map((b: any) => (
              <li key={b.seq}><button onClick={() => setSel(b)} className={clsx('w-full text-left grid grid-cols-[52px_1fr] md:grid-cols-[52px_170px_1fr_180px] gap-x-3 py-2 px-1 items-baseline text-[14px] hover:bg-raise/50', sel?.seq === b.seq && 'bg-raise', bad.has(b.seq) && 'text-alarm')}>
                <span className="num text-[17px] font-semibold">#{b.seq}</span><span className="text-[13px] text-dim">{fmtDT(b.ts, true)}</span>
                <span className="col-start-2 md:col-start-auto">{b.done}</span><span className="hidden md:block text-[13px] text-dim truncate">{b.signer}</span>
              </button></li>
            ))}
          </ol>
        </Panel>
      )}

      {sel?.hash && (
        <div className="grid grid-cols-12 gap-4">
          <Panel className="col-span-12 lg:col-span-5" title={`Block #${sel.seq}`} sub={`${label(sel.event_type)} · ${fmtDT(sel.ts, true)}`}>
            <div className="rounded-md bg-raise/60 px-3 py-2.5 mb-3"><div className="text-[12.5px] text-dim">What was done</div><div className="text-[15px]">{sel.done}</div></div>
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
                      {bv && k !== 'record' && (k !== 'signature' || bv.sigSupported) && (k !== 'payload' || !sel.redacted) && (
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

/** Pick a real signed dose, type a false one, and watch it get caught. */
function DoseDrill({ disabled, busy, rev, onRun }: { disabled: boolean; busy: string | null; rev: any; onRun: (mode: string, entry: string, dose: number) => void }) {
  const [doses, setDoses] = useState<any[] | null>(null)
  const [id, setId] = useState('')
  const [dose, setDose] = useState('')
  const [how, setHow] = useState('record')
  useEffect(() => { api.signedDoses().then(setDoses).catch(() => setDoses([])) }, [rev])
  const pick = doses?.find(d => d.entry_id === id) || doses?.[0]
  useEffect(() => { if (pick) setDose(String(pick.dose * 10)) }, [pick?.entry_id])
  if (!doses) return <Spinner />
  if (!pick) return <p className="text-[14px] text-dim">No signed dose yet. Sign a record that includes a drug dose, then come back.</p>
  const n = Number(dose), ok = dose.trim() !== '' && n > 0 && n !== pick.dose
  return (
    <form className="space-y-2.5" onSubmit={e => { e.preventDefault(); if (ok && !disabled) onRun(how, pick.entry_id, n) }}>
      <div className="font-medium text-[15px]">Tamper with a dose</div>
      <div className="grid sm:grid-cols-[1fr_150px] gap-2">
        <label className="text-[13px] text-dim">Signed dose
          <select className="input mt-1" value={pick.entry_id} onChange={e => setId(e.target.value)}>
            {doses.map(d => <option key={d.entry_id} value={d.entry_id}>#{d.seq} · {d.name} {d.dose} {d.unit} · {fmtDT(d.ts)}</option>)}
          </select>
        </label>
        <label className="text-[13px] text-dim">Change it to ({pick.unit})
          <input className="input mt-1 num" inputMode="decimal" value={dose} onChange={e => setDose(e.target.value.replace(/[^\d.]/g, ''))} />
        </label>
      </div>
      <fieldset className="space-y-1 text-[14px]">
        <legend className="text-[13px] text-dim mb-1">How the attacker does it</legend>
        {[['record', 'Change only the patient record that staff read'], ['edit', 'Change the record and the ledger'], ['rehash', 'Change both and recompute the hashes to hide it']].map(([k, t]) => (
          <label key={k} className="flex items-center gap-2 cursor-pointer"><input type="radio" name="how" className="accent-[#ff4b4b] w-4 h-4" checked={how === k} onChange={() => setHow(k)} />{t}</label>
        ))}
      </fieldset>
      <button className="btn-danger" disabled={disabled || !ok}>{busy && ['record', 'edit', 'rehash'].includes(busy) ? <Loader2 size={15} className="animate-spin" /> : <Skull size={15} />}Change {pick.name} {pick.dose} to {dose || '…'} {pick.unit}</button>
      {n === pick.dose && <p className="text-[13px] text-warn">That is the signed dose. Enter a different number.</p>}
    </form>
  )
}
