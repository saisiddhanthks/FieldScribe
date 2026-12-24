import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, Scatter, ErrorBar } from 'recharts'
import { FileDown, Braces, Mic, ShieldCheck, ShieldAlert, Truck, Hospital, PenLine, QrCode, Pill, Stethoscope, Activity, Clock, FileText, Gavel, Flag, RefreshCw, History, XCircle } from 'lucide-react'
import { ClockPanel, Readiness } from '../components/Clinical'
import { useAuth } from '../components/Auth'
import clsx from 'clsx'
import { api, download, fmtDT, fmtDay, fmtTime, fmtShort, ROUTE_LABEL, TRIAGE_COLOR, VITAL_COLOR, VITAL_LABEL } from '../lib/api'
import { Destinations, PatientIdentity, MedicoLegal, Refusal, AccessLog } from '../components/Field'
import { chartTheme, Empty, FlagLine, Hash, JsonView, Modal, Numeric, Panel, Spinner, Status, Triage, useFetch, useToast } from '../components/ui'
import { EcgTrace } from '../components/Ecg'
import { HistoryChips } from './Capture'

const STEPS = [
  ['call_received', 'Call received'], ['at_scene', 'At scene'], ['patient_contact', 'Patient contact'],
  ['left_scene', 'Left scene'], ['at_hospital', 'At hospital'], ['handover', 'Handover'],
] as const

const mins = (a?: string, b?: string) => {
  if (!a || !b) return null
  const [h1, m1] = a.split(':').map(Number), [h2, m2] = b.split(':').map(Number)
  let d = h2 * 60 + m2 - (h1 * 60 + m1); if (d < 0) d += 1440
  return d
}

export default function IncidentDetail() {
  const { id = '' } = useParams()
  const toast = useToast()
  const { data: inc, reload } = useFetch(() => api.incident(id), [id], 10000)
  const { can } = useAuth()
  const [edit, setEdit] = useState<{ e: any; mode: 'amend' | 'void' } | null>(null)
  const [fhir, setFhir] = useState<any>(null)
  const [qr, setQr] = useState<any>(null)
  const [fhirMode, setFhirMode] = useState<'bundle' | 'lite'>('bundle')
  const vit = inc?.vitals || []
  const series = useMemo(() => {
    const byTime: Record<string, any> = {}
    vit.forEach((v: any, i: number) => {
      const t = v.at || `#${i}`
      byTime[t] = byTime[t] || { t: fmtTime(v.at), at: v.at }
      if (v.name === 'bp') { const [s, d] = String(v.value).split('/').map(Number); byTime[t].sbp = s; byTime[t].dbp = d; byTime[t].map = Math.round((s + 2 * d) / 3); byTime[t].bpErr = [(s - d) / 2, (s - d) / 2]; byTime[t].bpMid = (s + d) / 2 }
      else if (['hr', 'spo2', 'rr', 'gcs', 'glucose'].includes(v.name)) byTime[t][v.name] = Number(v.value)
    })
    return Object.values(byTime).sort((a: any, b: any) => String(a.at).localeCompare(String(b.at)))
  }, [vit])
  if (!inc) return <div className="flex justify-center py-24"><Spinner size={24} /></div>
  const latest = (n: string) => [...vit].reverse().find((v: any) => v.name === n)
  const wf = inc.workflow || {}
  const patch = async (b: any, msg: string) => {
    try { await api.patchIncident(id, { ...b, actor: inc.crew }); toast('ok', msg) } catch (e: any) { toast('err', e.message) }
    reload(); window.dispatchEvent(new Event('fs:refresh'))
  }
  const openFhir = async (m: 'bundle' | 'lite') => { setFhirMode(m); setFhir(m === 'bundle' ? await api.fhir(id) : await api.fhirLite(id)) }
  const hr = Number(latest('hr')?.value) || 0
  return (
    <div className="max-w-[1600px] mx-auto space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[13px] text-dim"><Link to="/incidents" className="hover:text-ink">Incidents</Link><span>/</span><span>{inc.dispatch_id}</span><span>· opened {fmtDT(inc.created_at)}</span></div>
          <h1 className="font-num text-[34px] font-semibold leading-tight">{inc.complaint || 'Assessment in progress'}</h1>
          <div className="flex flex-wrap items-center gap-2 mt-1 text-[14px] text-dim">
            <Status s={inc.status} />
            <span>{inc.patient?.age != null && `${inc.patient.age} y`} {inc.patient?.sex}</span>
            <span>· {inc.vehicle} · {inc.crew}</span>
            <span>· {inc.place} → {inc.destination || 'destination not set'}</span>
            {inc.mci_tag && <span className="chip bg-alarm/10 text-alarm border border-alarm/30">Mass casualty {inc.mci_tag}</span>}
            {inc.legal?.mlc?.is_mlc && <span className="chip bg-alarm/10 text-alarm border border-alarm/30">MLC</span>}
            {!inc.legal?.mlc && inc.mlc_suggest?.length > 0 && <span className="chip bg-warn/10 text-warn border border-warn/30">Possible MLC</span>}
            {inc.patient?.abha && <span className="chip bg-spo2/10 text-spo2 border border-spo2/30">ABHA linked</span>}
            {inc.legal?.refusal && <span className="chip bg-warn/10 text-warn border border-warn/30">Refused {inc.legal.refusal.what}</span>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to={`/capture?incident=${id}`} className="btn-sec"><Mic size={15} />Add dictation</Link>
          <button className="btn-sec" onClick={async () => { try { setQr(await api.qr(id)) } catch (e: any) { toast('err', e.message) } }}><QrCode size={15} />Handover QR</button>
          <a className="btn-sec" href={api.pdfUrl(id)}><FileDown size={15} />Handover PDF</a>
          <button className="btn-sec" onClick={() => openFhir('bundle')}><Braces size={15} />FHIR bundle</button>
          {inc.status === 'on_scene' && <button className="btn-pri" onClick={() => patch({ status: 'transporting' }, 'Marked as transported. Departure time saved.')}><Truck size={15} />Mark transported</button>}
          {inc.status === 'transporting' && <Link to="/handover" className="btn-pri"><Hospital size={15} />Hand over at ED</Link>}
        </div>
      </div>

      <Seriousness inc={inc} canSet={can('capture') && inc.status !== 'handed_over'} onSet={(t, why) => patch({ triage: t }, `Triage set to ${t.toLowerCase()}${why ? ' as suggested' : ''}`)} />

      <Panel title="108 workflow" sub={`${fmtDay(inc.created_at)} · response ${mins(wf.call_received, wf.at_scene) ?? '—'} min · on scene ${mins(wf.at_scene, wf.left_scene) ?? '—'} min · transport ${mins(wf.left_scene, wf.at_hospital) ?? '—'} min`}>
        <ol className="grid grid-cols-3 md:grid-cols-6 gap-2">
          {STEPS.map(([k, l], i) => {
            const v = wf[k]
            return (
              <li key={k} className={clsx('relative rounded-md border px-3 py-2', v ? 'border-hr/40 bg-hr/[.05]' : 'border-dashed border-line')}>
                <div className="text-[12px] text-dim">{i + 1}. {l}</div>
                <div className={clsx('num text-[24px] font-semibold leading-none mt-1', v ? 'text-ink' : 'text-faint')}>{v || '--:--'}</div>
              </li>
            )
          })}
        </ol>
      </Panel>

      <div className="grid grid-cols-12 gap-4 items-start">
        <div className="col-span-12 xl:col-span-8 space-y-4">
          <Panel title="Care timeline" sub="Everything signed for this patient, newest first" actions={<SyncLine s={inc.sync} />}>
            <Timeline items={inc.timeline || []} amend={can('amend')} onEdit={setEdit} />
          {inc.history?.length > 0 && (
            <div className="mt-4 border-t border-line pt-3">
              <div className="text-[13px] text-dim mb-2 flex items-center gap-1.5"><History size={14} />Correction history (originals are never deleted)</div>
              <ul className="space-y-1.5">
                {inc.history.map((h: any) => (
                  <li key={h.id} className="text-[13px]">
                    <span className="line-through text-faint">{h.name} {h.payload.dose != null ? `${h.payload.dose} ${h.payload.unit || ''}` : ''} {h.payload.route || ''} </span>
                    <span className={clsx('ml-2 chip', h.status === 'voided' ? 'bg-alarm/15 text-alarm' : 'bg-co2/15 text-co2')}>{h.status === 'voided' ? 'voided' : 'amended'}</span>
                    <span className="text-dim"> · "{h.change_reason}" · {h.changed_by} · {fmtDT(h.changed_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          </Panel>
  <Panel title="Vitals" sub="Serial observations from dictation">
          {!vit.length ? <Empty title="No vitals recorded" /> : (
            <>
              <div className="rounded-md border border-line overflow-hidden mb-3">
                {hr ? <><EcgTrace bpm={hr} height={58} /><EcgTrace bpm={hr} kind="pleth" color="#35d0f0" height={42} /></> : <EcgTrace kind="resp" color="#f3cf3a" height={48} />}
              </div>
              <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-3">
                {['hr', 'spo2', 'bp', 'rr', 'gcs', 'glucose'].filter(n => latest(n)).slice(0, 5).map(n => {
                  const v = latest(n)
                  return <Numeric key={n} label={VITAL_LABEL[n]} value={v.value} unit={v.unit} color={VITAL_COLOR[n]} size="md" hint={fmtShort(v.at)} />
                })}
              </div>
              {series.length > 1 && (
                <div className="h-[230px]">
                  <ResponsiveContainer>
                    <ComposedChart data={series} margin={{ left: -12, right: 10, top: 8 }}>
                      <CartesianGrid stroke={chartTheme.grid} vertical={false} />
                      <XAxis dataKey="t" stroke={chartTheme.axis} tick={{ fontSize: 12 }} />
                      <YAxis stroke={chartTheme.axis} tick={{ fontSize: 12 }} domain={[0, 'auto']} />
                      <Tooltip {...chartTheme.tooltip} />
                      <Scatter dataKey="bpMid" name="NIBP" fill="#f2f4f5" shape={() => null as any}><ErrorBar dataKey="bpErr" width={8} stroke="#f2f4f5" strokeWidth={2} /></Scatter>
                      <Line dataKey="hr" name="HR" stroke="#3ee07f" strokeWidth={2} dot={{ r: 3 }} connectNulls />
                      <Line dataKey="spo2" name="SpO₂" stroke="#35d0f0" strokeWidth={2} dot={{ r: 3 }} connectNulls />
                      <Line dataKey="rr" name="Resp" stroke="#f3cf3a" strokeWidth={2} dot={{ r: 3 }} connectNulls />
                      <Line dataKey="glucose" name="GRBS" stroke="#ffa733" strokeWidth={2} dot={{ r: 3 }} connectNulls />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              )}
            </>
          )}
        </Panel>
  <Panel title="Signed records" sub="Original words are kept alongside the structured data">
          <div className="space-y-3">
            {inc.records.map((r: any) => (
              <div key={r.id} className="rounded-md border border-line bg-black p-3">
                <div className="flex items-center justify-between text-[13px]">
                  <span className="flex items-center gap-2"><span className={clsx('chip', r.source === 'voice' ? 'bg-spo2/10 text-spo2' : 'bg-raise text-dim')}>{r.source}</span>{r.signer}</span>
                  <span className="text-faint">{fmtDT(r.created_at)} · block #{r.ledger_seq}{r.capture_ms ? ` · ${Math.round(r.capture_ms / 1000)}s` : ''}</span>
                </div>
                <p className="text-[14px] text-dim mt-2 leading-relaxed">{r.final_text}</p>
                {r.asr_text && r.asr_text !== r.final_text && <p className="text-[12px] text-faint mt-1.5">ASR heard: “{r.asr_text}”</p>}
              </div>
            ))}
          </div>
        </Panel>
        </div>
        <div className="col-span-12 xl:col-span-4 space-y-4">
  <Panel title="Patient" sub="Merged from every signed record">
          <dl className="grid grid-cols-[110px_1fr] gap-y-2 text-[14px]">
            <dt className="text-dim">Age / sex</dt><dd>{inc.patient?.age ?? '—'} {inc.patient?.sex || ''}{inc.patient?.weight_kg ? ` · ${inc.patient.weight_kg} kg` : ''}</dd>
            <dt className="text-dim">Allergies</dt><dd className={inc.patient?.allergies?.length ? 'text-alarm font-medium' : ''}>{inc.patient?.allergies?.join(', ') || inc.patient?.allergies_status || 'Not documented'}</dd>
            <dt className="text-dim">Complaints</dt><dd>{(inc.patient?.chief_complaints || []).join(', ') || '—'}</dd>
            <dt className="text-dim">Medico-legal</dt><dd>{inc.patient?.medico_legal ? 'Yes · police informed' : 'No'}</dd>
            <dt className="text-dim">Handover</dt><dd>{inc.handover_by ? `${inc.handover_by}, ${fmtDT(inc.handover_at)}` : 'Pending'}</dd>
            <dt className="text-dim">Integrity</dt>
            <dd className={inc.integrity?.scope_valid ? 'text-hr' : 'text-alarm'}>
              <span className="flex items-center gap-1.5">{inc.integrity?.scope_valid ? <ShieldCheck size={15} /> : <ShieldAlert size={15} />}{inc.integrity?.scope_valid ? `${inc.ledger.length} blocks verified` : 'Tampering detected'}</span>
            </dd>
          </dl>
          {inc.alerts?.filter((a: any) => a.level !== 'info').length > 0 && (
            <div className="mt-4 space-y-1.5 border-t border-line pt-3">
              <div className="text-[13px] text-dim mb-1">Flags reviewed at signing</div>
              {inc.alerts.filter((a: any) => a.level !== 'info').slice(0, 6).map((a: any, i: number) => <FlagLine key={i} f={a} />)}
            </div>
          )}
        </Panel>
          <Panel title="Handover readiness" sub="What the hospital still needs"><Readiness c={inc.completeness} compact /></Panel>
          <Panel title="Clinical clock" sub="Reminders from what has been logged"><ClockPanel timers={inc.clock} compact /></Panel>
        </div>
      </div>

      <MedicalHistory inc={inc} onChange={reload} />

      <div className="grid grid-cols-12 gap-4">
        <div className="col-span-12 xl:col-span-7"><Destinations inc={inc} onChange={reload} /></div>
        <div className="col-span-12 xl:col-span-5"><PatientIdentity inc={inc} onChange={reload} /></div>
        <div className="col-span-12 xl:col-span-6"><MedicoLegal inc={inc} onChange={reload} /></div>
        <div className="col-span-12 xl:col-span-6"><Refusal inc={inc} onChange={reload} /></div>
      </div>

      <Panel title="Ledger blocks for this incident" sub="What was done at each moment, sealed as it happened">
        <ol className="divide-y divide-line">
          {inc.ledger.map((b: any) => (
            <li key={b.seq} className="py-2 grid grid-cols-[56px_1fr] md:grid-cols-[56px_170px_1fr_150px] gap-x-3 gap-y-0.5 items-baseline text-[14px]">
              <span className="num text-[18px] font-semibold">#{b.seq}</span>
              <span className="text-dim text-[13px]">{fmtDT(b.ts, true)}</span>
              <span className="col-start-2 md:col-start-auto">{b.done} <span className="text-faint text-[12.5px]">· {b.signer}</span></span>
              <span className="hidden md:block text-right"><Hash h={b.hash} n={10} /></span>
            </li>
          ))}
        </ol>
      </Panel>

      <AccessLog id={id} />

      <Modal open={!!qr} onClose={() => setQr(null)} title="Handover QR">
        {qr && <div className="flex flex-col sm:flex-row gap-5 items-start">
          <div className="bg-white rounded-md p-2 w-[300px] max-w-full shrink-0 [&_svg]:w-full [&_svg]:h-auto" dangerouslySetInnerHTML={{ __html: qr.svg.replace(/^<\?xml[^>]*\?>/, '') }} />
          <div className="min-w-0"><p className="text-[14px] text-dim mb-2">Scan with any phone camera. It opens as text, with no network and no app. Anyone who scans it can read the record, so show it only to the receiving team.</p>
            <pre className="text-[12.5px] whitespace-pre-wrap font-mono text-ink/90">{qr.text}</pre></div>
        </div>}
      </Modal>
      <AmendModal edit={edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); reload(); window.dispatchEvent(new Event('fs:refresh')) }} />
      <Modal open={!!fhir} onClose={() => setFhir(null)} wide title={
        <span className="flex items-center gap-3">FHIR R4 export
          <span className="flex rounded-md border border-line2 p-0.5 text-[13px] font-normal">
            {(['bundle', 'lite'] as const).map(m => <button key={m} onClick={() => openFhir(m)} className={clsx('h-7 px-2.5 rounded', fhirMode === m ? 'bg-raise text-ink' : 'text-dim')}>{m === 'bundle' ? 'Full bundle' : 'FHIR-lite'}</button>)}
          </span>
        </span>}>
        {fhir && <>
          {fhirMode === 'bundle' && <div className="flex flex-wrap gap-1.5 mb-3">{Object.entries(fhir.entry.reduce((a: any, e: any) => ({ ...a, [e.resource.resourceType]: (a[e.resource.resourceType] || 0) + 1 }), {})).map(([k, v]: any) => <span key={k} className="chip bg-raise text-dim">{k} <span className="num text-ink">{v}</span></span>)}</div>}
          <JsonView data={fhir} />
          <div className="flex justify-end mt-3"><button className="btn-pri" onClick={() => download(`${inc.dispatch_id}_${fhirMode}.json`, fhir)}><FileDown size={15} />Download JSON</button></div>
        </>}
      </Modal>
    </div>
  )
}


const RANK: Record<string, number> = { RED: 3, YELLOW: 2, GREEN: 1 }

/** How serious, why, and what to do about it. The crew's tag always stands; the numbers only suggest. */
function Seriousness({ inc, canSet, onSet }: { inc: any; canSet: boolean; onSet: (t: string, suggested?: boolean) => void }) {
  const s = inc.severity || {}
  // if the numbers look worse than the tag, the banner shows the danger, never a calm colour over a patient in shock
  const alarm = s.worse && inc.status !== 'handed_over'
  const c = TRIAGE_COLOR[(alarm ? s.suggested : s.shown) || 'UNTRIAGED']
  const m = (alarm && s.suggested_meaning) || s.meaning
  return (
    <section className="rounded-[10px] border overflow-hidden" style={{ borderColor: c + '88' }} aria-label="Seriousness">
      <div className="grid md:grid-cols-[260px_1fr_auto]">
        <div className="px-5 py-4 text-black" style={{ background: c }}>
          <div className="text-[13px] font-semibold opacity-75">{alarm ? `Vitals suggest ${s.suggested} · crew tag is ${s.current}` : <>{s.shown || 'No triage yet'}{s.shown && !s.current ? ' · suggested from vitals' : s.current ? ' · set by crew' : ''}</>}</div>
          <div className="font-num text-[36px] font-semibold leading-none mt-1">{m?.title}{alarm ? '?' : ''}</div>
        </div>
        <div className="px-5 py-3.5 bg-panel text-[14px]">
          <div className="font-medium">{m?.action}</div>
          {s.reasons?.length > 0 && <ul className="mt-1.5 text-dim list-disc pl-4 marker:text-faint">{s.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>}
          {s.note && <p className="mt-1.5 text-warn">{s.note}</p>}
          <p className="mt-1.5 text-[12.5px] text-faint">
            {s.news2 && <>NEWS2 {s.news2.score}{Object.values(s.news2.parts).some(Boolean) ? ` (${Object.entries(s.news2.parts).filter(([, v]) => v).map(([k, v]) => `${k.toLowerCase()} ${v}`).join(', ')})` : ''}. </>}
            {s.not_recorded?.length > 0 && <>Not recorded yet: {s.not_recorded.join(', ')}.</>}
          </p>
        </div>
        {canSet && (
          <div className="px-4 py-3.5 bg-panel flex md:flex-col gap-1.5 items-stretch justify-center" role="group" aria-label="Set triage">
            {(['RED', 'YELLOW', 'GREEN'] as const).map(t => (
              <button key={t} onClick={() => onSet(t)} disabled={s.current === t} aria-pressed={s.current === t}
                className={clsx('h-8 px-3 rounded-md border text-[13px] font-medium text-left', s.current === t ? 'text-black' : 'hover:bg-raise')}
                style={{ borderColor: TRIAGE_COLOR[t] + '88', color: s.current === t ? '#000' : TRIAGE_COLOR[t], background: s.current === t ? TRIAGE_COLOR[t] : undefined }}>
                {t[0] + t.slice(1).toLowerCase()}
              </button>
            ))}
          </div>
        )}
      </div>
      {alarm && RANK[s.suggested] && (
        <div className="px-5 py-2.5 border-t border-alarm/40 bg-alarm/10 text-[14px] flex flex-wrap items-center gap-3" role="alert">
          <span><b className="text-alarm">Getting worse?</b> Recheck the patient. Change the tag if you agree.</span>
          {canSet && <button className="btn-danger h-8" onClick={() => onSet(s.suggested, true)}>Change to {s.suggested.toLowerCase()}</button>}
        </div>
      )}
    </section>
  )
}

function SyncLine({ s }: { s: any }) {
  if (!s) return null
  return s.queued
    ? <span className="text-[13px] text-warn flex items-center gap-1.5"><RefreshCw size={13} className="animate-spin" />{s.queued} waiting to send</span>
    : <span className="text-[13px] text-dim flex items-center gap-1.5"><ShieldCheck size={14} className="text-hr" />{s.last_synced_at ? `Sent ${fmtShort(s.last_synced_at)}` : 'Nothing to send'}</span>
}

const TL: Record<string, [any, string]> = {
  medication: [Pill, '#3ee07f'], procedure: [Stethoscope, '#35d0f0'], vitals: [Activity, '#f3cf3a'], history: [History, '#c08bff'], triage: [Flag, '#ff8f6b'],
  handover: [Hospital, '#3ee07f'], hospital: [Hospital, '#35d0f0'], legal: [Gavel, '#ffa733'], correction: [PenLine, '#c08bff'], note: [FileText, '#8a979f'],
}

function Timeline({ items, amend, onEdit }: { items: any[]; amend: boolean; onEdit: (x: any) => void }) {
  if (!items.length) return <Empty title="Nothing recorded yet" />
  const rows = [...items].reverse()
  return (
    <ol className="max-h-[620px] overflow-auto pr-1">
      {rows.map((x, i) => {
        const [I, c] = TL[x.kind] || [Clock, '#8a979f']
        const day = fmtDay(x.at), held = x.entry?.status === 'withheld'
        return (
          <li key={i}>
            {(i === 0 || fmtDay(rows[i - 1].at) !== day) && <div className="text-[13px] text-dim font-medium pt-2 pb-1.5 sticky top-0 bg-panel">{day}</div>}
            <div className="grid grid-cols-[54px_20px_1fr] gap-x-2.5 py-1.5 items-start">
              <span className="num text-[18px] font-semibold leading-tight text-right" style={{ color: held ? '#ff4b4b' : c }}>{fmtTime(x.at)}</span>
              <I size={16} className="mt-0.5" style={{ color: held ? '#ff4b4b' : c }} />
              <div className="min-w-0 text-[14.5px] leading-snug">
                <span className={x.entry ? 'font-medium' : ''}>{x.text}</span>
                {x.entry?.edited ? <span className="chip bg-co2/15 text-co2 ml-2" title={x.entry.change_reason}>{x.entry.amends ? 'Amended' : 'Edited'}</span> : null}
                {x.assumed_time && <span className="text-[12px] text-faint ml-2">time not dictated, signing time used</span>}
                {x.entry && amend && <EntryActions e={x.entry} onEdit={onEdit} />}
                {(x.by || x.block) && <div className="text-[12px] text-faint">{[x.by, x.block && `block #${x.block}`].filter(Boolean).join(' · ')}</div>}
              </div>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function EntryActions({ e, onEdit }: { e: any; onEdit: (x: any) => void }) {
  return (
    <span className="inline-flex gap-1 ml-1">
      <button className="text-[12px] text-dim hover:text-ink flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-raise" onClick={() => onEdit({ e, mode: 'amend' })}><PenLine size={12} />Amend</button>
      <button className="text-[12px] text-dim hover:text-alarm flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-raise" onClick={() => onEdit({ e, mode: 'void' })}><XCircle size={12} />Void</button>
    </span>
  )
}

const REASONS = ['Wrong dose dictated', 'Wrong time', 'Wrong route', 'Misheard drug name', 'Entered on wrong patient', 'Not actually given']

function AmendModal({ edit, onClose, onDone }: { edit: { e: any; mode: 'amend' | 'void' } | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const [f, setF] = useState<any>({})
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (edit) { setF({ ...edit.e.payload }); setReason('') } }, [edit])
  if (!edit) return null
  const { e, mode } = edit
  const isMed = e.kind === 'medication'
  const set = (k: string, v: any) => setF((x: any) => ({ ...x, [k]: v }))
  const save = async () => {
    setBusy(true)
    try {
      if (mode === 'void') await api.voidEntry(e.id, reason)
      else {
        const changed = Object.fromEntries(Object.entries(f).filter(([k, v]) => ['drug', 'dose', 'unit', 'route', 'time', 'rate', 'procedure', 'device', 'site'].includes(k) && v !== e.payload[k]))
        await api.amend(e.id, changed, reason)
      }
      toast('ok', mode === 'void' ? 'Entry voided and signed into the audit chain' : 'Amendment signed into the audit chain; original kept')
      onDone()
    } catch (err: any) { toast('err', err.message) } finally { setBusy(false) }
  }
  return (
    <Modal open onClose={onClose} title={mode === 'void' ? `Void entry: ${e.name}` : `Amend entry: ${e.name}`}>
      {mode === 'amend' && (
        <div className="grid grid-cols-2 gap-3 mb-4">
          {isMed ? <>
            <label className="text-[13px] text-dim">Drug<input className="input mt-1" value={f.drug || ''} onChange={x => set('drug', x.target.value)} /></label>
            <label className="text-[13px] text-dim">Dose<input className="input mt-1 num" inputMode="decimal" value={f.dose ?? ''} onChange={x => set('dose', x.target.value === '' ? null : Number(x.target.value))} /></label>
            <label className="text-[13px] text-dim">Unit<input className="input mt-1" value={f.unit || ''} onChange={x => set('unit', x.target.value)} /></label>
            <label className="text-[13px] text-dim">Route
              <select className="input mt-1" value={f.route || ''} onChange={x => set('route', x.target.value)}>{Object.keys(ROUTE_LABEL).map(r => <option key={r} value={r}>{r} · {ROUTE_LABEL[r]}</option>)}</select>
            </label>
          </> : <label className="text-[13px] text-dim col-span-2">Procedure<input className="input mt-1" value={f.procedure || ''} onChange={x => set('procedure', x.target.value)} /></label>}
          <label className="text-[13px] text-dim">Time<input className="input mt-1 num" type="time" value={f.time || ''} onChange={x => set('time', x.target.value)} /></label>
        </div>
      )}
      {mode === 'void' && <p className="text-[14px] text-dim mb-3">The entry stays in the record and the audit chain, marked as entered in error. It is removed from handover, FHIR and the clinical clock.</p>}
      <label className="text-[13px] text-dim block">Reason (required)
        <input className="input mt-1" value={reason} onChange={x => setReason(x.target.value)} placeholder="Why is this being corrected?" />
      </label>
      <div className="flex flex-wrap gap-1.5 mt-2">{REASONS.map(r => <button key={r} className="chip h-7 px-2 bg-raise border border-line2 text-dim hover:text-ink" onClick={() => setReason(r)}>{r}</button>)}</div>
      <div className="flex justify-end gap-2 mt-4">
        <button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className={mode === 'void' ? 'btn-danger' : 'btn-pri'} disabled={!reason.trim() || busy} onClick={save}>{mode === 'void' ? 'Void and sign' : 'Sign amendment'}</button>
      </div>
    </Modal>
  )
}


/** Past history, regular medicines and medicines taken before arrival. Filled from every dictation and Copilot
 *  message; anything said outside a record can be noted here. Every change is a signed ledger block. */
function MedicalHistory({ inc, onChange }: { inc: any; onChange: () => void }) {
  const { can } = useAuth()
  const toast = useToast()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [rm, setRm] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const h = inc.patient?.history
  const items: string[] = h ? [...(h.conditions || []), ...(h.medications || []), ...(h.pre_arrival || []), ...(h.procedures || []), ...(h.negatives || [])].map((x: any) => x.name).concat(h.social || []) : []
  const add = async () => {
    setBusy(true)
    try { const r: any = await api.addHistory(inc.id, text); toast('ok', `Noted in block #${r.block}: ${r.summary}`); setText(''); onChange() }
    catch (e: any) { toast('err', e.message) } finally { setBusy(false) }
  }
  const remove = async () => {
    if (!rm) return
    setBusy(true)
    try { const r: any = await api.addHistory(inc.id, '', [rm], reason); toast('ok', `Removed ${rm} · block #${r.block}`); setRm(null); setReason(''); onChange() }
    catch (e: any) { toast('err', e.message) } finally { setBusy(false) }
  }
  return (
    <Panel title="Medical history" sub="Known conditions, regular medicines, medicines taken before arrival, past procedures. Checked against every drug given.">
      <HistoryChips h={h} empty="Nothing recorded yet. Ask: past illnesses, regular medicines, anything taken today, allergies." />
      {can('capture') && (
        <div className="mt-3 flex flex-col sm:flex-row gap-2">
          <input className="input flex-1" value={text} onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && text.trim()) add() }}
            placeholder="e.g. known diabetic on metformin 500 bd, h/o asthma, took ecosprin 300 mg at home, not hypertensive" aria-label="Add medical history" />
          <button className="btn-sec shrink-0" disabled={busy || !text.trim()} onClick={add}><History size={15} />Note history</button>
          {items.length > 0 && <button className="btn-ghost shrink-0" onClick={() => setRm(items[0])}><XCircle size={15} />Correct…</button>}
        </div>
      )}
      <Modal open={!!rm} onClose={() => setRm(null)} title="Remove a history item">
        <div className="space-y-3">
          <select className="input" value={rm || ''} onChange={e => setRm(e.target.value)}>{items.map(i => <option key={i}>{i}</option>)}</select>
          <input className="input" value={reason} onChange={e => setReason(e.target.value)} placeholder="Why (e.g. relative corrected it, mis-heard)" />
          <p className="text-[12px] text-faint">The removal and its reason are signed into the audit ledger; the original statement stays in the record.</p>
          <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={() => setRm(null)}>Cancel</button>
            <button className="btn-danger" disabled={busy || !reason.trim()} onClick={remove}>Remove</button></div>
        </div>
      </Modal>
    </Panel>
  )
}
