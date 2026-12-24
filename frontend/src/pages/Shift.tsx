import { Link } from 'react-router-dom'
import { Mic, Bot, Siren, UserCheck, ShieldCheck, RefreshCw, ChevronRight, Ambulance, History, Clock } from 'lucide-react'
import clsx from 'clsx'
import { api, fmtShort } from '../lib/api'
import { useAuth } from '../components/Auth'
import { ClockPanel } from '../components/Clinical'
import { Empty, Panel, Spinner, Status, Triage, useFetch, useToast } from '../components/ui'

/** Crew home: only this EMT's patients (the server scopes them), what is due, voice ID and the sync queue. */
export default function Shift() {
  const { user } = useAuth()
  const toast = useToast()
  const { data: incs } = useFetch(api.incidents, [], 8000)
  const { data: clk } = useFetch(api.clockAll, [], 15000)
  const { data: vs } = useFetch(() => api.voiceStatus().catch(() => null), [])
  const { data: sync, reload: reloadSync } = useFetch(api.sync, [], 10000)
  const { data: chain } = useFetch(() => api.verify(), [], 20000)
  const active = (incs || []).filter((i: any) => i.status === 'on_scene' || i.status === 'transporting')
  const done = (incs || []).filter((i: any) => i.status === 'handed_over' || i.status === 'closed').slice(0, 5)
  const due = (clk?.timers || []).filter((t: any) => t.status !== 'running')
  const hr = new Date().getHours()
  const hello = hr < 12 ? 'Good morning' : hr < 17 ? 'Good afternoon' : 'Good evening'
  const syncNow = async () => {
    try { const r: any = await api.runSync(); toast(r.ok ? 'ok' : 'info', r.ok ? `Synced ${r.synced_now ?? 0} · ${r.queued ?? 0} still queued` : r.error) } catch (e: any) { toast('err', e.message) }
    reloadSync(); window.dispatchEvent(new Event('fs:refresh'))
  }
  return (
    <div className="max-w-[1400px] mx-auto space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-num text-[34px] font-semibold leading-none">{hello}, {user?.name.replace(/^EMT-\d+\s*/, '')}</h1>
          <p className="text-dim mt-1.5">Your patients and what is due. Other crews’ records stay private to them.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/capture" className="btn-pri"><Mic size={16} />Capture care</Link>
          <Link to="/copilot" className="btn-sec"><Bot size={16} />Copilot</Link>
          <Link to="/mci" className="btn-sec"><Siren size={16} />Mass casualty</Link>
        </div>
      </div>

      <div className="grid grid-cols-12 gap-4 items-start">
        <Panel className="col-span-12 lg:col-span-8" title="On my unit now" sub={`${active.length} active patient${active.length === 1 ? '' : 's'}`}>
          {!incs ? <div className="py-8 flex justify-center"><Spinner /></div> : !active.length ? (
            <Empty title="No active patient">Open a new incident from Capture, or tell Copilot about the call.</Empty>
          ) : (
            <div className="space-y-2.5">
              {active.map((i: any) => (
                <div key={i.id} className="rounded-md border border-line bg-black/40 p-3 flex flex-wrap items-center gap-3">
                  <Triage t={i.triage} sev={i.severity} />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium truncate">{i.complaint || 'Assessment pending'}</div>
                    <div className="text-[13px] text-dim truncate">{fmtShort(i.created_at)} · {i.place} · to {i.destination || 'destination not set'}
                      {i.patient?.age != null && ` · ${i.patient.age} y ${i.patient.sex || ''}`}</div>
                    {i.patient?.history && (i.patient.history.conditions?.length || i.patient.history.medications?.length) ? (
                      <div className="text-[12.5px] text-co2 mt-0.5 flex items-center gap-1 truncate"><History size={12} />
                        {[...(i.patient.history.conditions || []).map((c: any) => c.name), ...(i.patient.history.medications || []).map((m: any) => 'on ' + m.name)].join(', ')}</div>
                    ) : null}
                  </div>
                  <Status s={i.status} />
                  <div className="flex gap-1.5">
                    <Link to={`/capture?incident=${i.id}`} className="btn-sec h-8"><Mic size={14} />Capture</Link>
                    <Link to={`/incidents/${i.id}`} className="btn-ghost h-8">Open<ChevronRight size={14} /></Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>

        <div className="col-span-12 lg:col-span-4 space-y-4">
          <Panel title="Voice ID" sub="Dictation listens only to enrolled crew">
            {!vs ? <Spinner /> : vs.me ? (
              <div className="text-[14px]">
                <div className="flex items-center gap-2 text-hr"><UserCheck size={16} />Enrolled · voice lock ready</div>
                <p className="text-dim mt-1 text-[13px]">Bystanders and the crowd are dropped before transcription. {vs.roster.length > 1 && `${vs.roster.length - 1} other crew voice(s) on this device can be added as your partner.`}</p>
              </div>
            ) : (
              <div className="text-[14px]">
                <p className="text-dim">Not enrolled. In a crowd, every voice near the microphone would be transcribed.</p>
                <Link to="/settings#voice" className="btn-pri h-9 mt-2 inline-flex"><UserCheck size={15} />Enrol my voice (20 s)</Link>
              </div>
            )}
          </Panel>
          <Panel title="Due now" sub={due.length ? `${due.length} reminder${due.length > 1 ? 's' : ''}` : 'Nothing overdue'} actions={<Clock size={15} className="text-dim" />}>
            <ClockPanel timers={(clk?.timers || []).slice(0, 6)} compact />
          </Panel>
          <Panel title="Records" sub={sync?.where?.text}>
            <div className="flex items-center justify-between text-[14px]">
              <span className={clsx('flex items-center gap-1.5', chain?.valid === false ? 'text-alarm' : 'text-hr')}><ShieldCheck size={15} />{chain ? (chain.valid ? `Chain intact · ${chain.blocks} blocks` : `Break at #${chain.first_bad_seq}`) : '…'}</span>
              <span className="text-dim">{sync?.queued ? `${sync.queued} waiting` : sync?.last_sync ? `Sent ${fmtShort(sync.last_sync)}` : 'Nothing to send'}</span>
            </div>
            <button className="btn-sec h-8 mt-2.5" onClick={syncNow}><RefreshCw size={14} />Sync now</button>
          </Panel>
        </div>
      </div>

      <Panel title="Handed over" sub="Your recent patients">
        {!done.length ? <p className="text-[14px] text-dim">None yet.</p> : (
          <div className="divide-y divide-line">
            {done.map((i: any) => (
              <Link key={i.id} to={`/incidents/${i.id}`} className="flex items-center gap-3 py-2 hover:bg-raise/40 px-1 rounded">
                <Ambulance size={15} className="text-dim" /><Triage t={i.triage} sev={i.severity} />
                <span className="truncate flex-1">{i.complaint || 'Patient'} · <span className="text-dim">{i.destination}</span></span>
                <span className="text-[12px] text-faint">{fmtShort(i.handover_at)}</span>
              </Link>
            ))}
          </div>
        )}
      </Panel>
    </div>
  )
}
