import { useState } from 'react'
import { Mic, Square, Check, RotateCcw, UserCheck, Trash2, Loader2, ShieldCheck, AudioLines, AlertTriangle } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../lib/api'
import { Panel, Spinner, useFetch, useToast } from './ui'
import { LevelDot, MicProblemCard, useRecorder } from './Mic'
import { useAuth } from './Auth'
import type { RecResult } from '../lib/audio'

/** Settings → Voice ID: enrol three phrases, test "is this me", see who is enrolled, delete. */
export function VoiceId() {
  const toast = useToast()
  const { user, can } = useAuth()
  const { data: st, reload } = useFetch(() => api.voiceStatus(), [])
  const [clips, setClips] = useState<(RecResult | null)[]>([null, null, null])
  const [idx, setIdx] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [problems, setProblems] = useState<string[]>([])
  const [check, setCheck] = useState<any>(null)
  const r = useRecorder()
  const phrases: string[] = st?.phrases || []

  const record = async (i: number) => {
    setProblems([])
    if (r.on) return
    if (await r.start()) setIdx(i)
  }
  const stop = async () => {
    const res = await r.stop()
    if (res && idx !== null) {
      if (res.peak < 0.01) toast('err', 'That phrase was silent. Check the microphone, then record it again.')
      setClips(c => c.map((x, k) => (k === idx ? res : x)))
    }
    setIdx(null)
  }
  const enrol = async () => {
    setBusy(true); setProblems([])
    try {
      const out: any = await api.voiceEnroll(clips.map(c => c!.wav))
      toast('ok', `Voice ID saved · ${out.quality.speech_seconds}s of speech, consistency ${(out.quality.consistency * 100).toFixed(0)}%`)
      setClips([null, null, null]); reload()
    } catch (e: any) {
      setProblems([e.message])
    } finally { setBusy(false) }
  }
  const testMe = async () => {
    setCheck(null)
    if (!(await r.start())) return
    setTimeout(async () => {
      const res = await r.stop()
      if (!res) return
      try { setCheck(await api.voiceVerify(res.wav)) } catch (e: any) { toast('err', e.message) }
    }, 3500)
  }
  const remove = async () => {
    if (!confirm('Delete your voice ID? Voice lock stops working for you until you enrol again.')) return
    try { await api.voiceDelete(); toast('ok', 'Voice ID deleted'); reload() } catch (e: any) { toast('err', e.message) }
  }
  if (!st) return <Spinner />
  if (!st.available) return <Panel title="Voice ID"><p className="text-alarm">The voice ID model file is missing from this installation.</p></Panel>
  const all = clips.every(Boolean)
  return (
    <div className="grid lg:grid-cols-[1fr_360px] gap-4">
      <Panel title={st.me ? 'Re-enrol your voice' : 'Enrol your voice'} sub="Three short phrases, read normally. Somewhere quiet, about 20 seconds in all.">
        <p className="text-[14px] text-dim mb-3">
          FieldScribe keeps a 256-number voiceprint, never the recording. With voice lock on, dictation keeps only stretches spoken by you
          (and the crew partner you pick); bystanders, relatives and the crowd are dropped before transcription. Voice confirm for signing
          only accepts your voice.
        </p>
        <ol className="space-y-2.5">
          {phrases.map((p, i) => (
            <li key={i} className={clsx('rounded-md border p-3', idx === i ? 'border-alarm/60 bg-alarm/[.05]' : clips[i] ? 'border-hr/40' : 'border-line')}>
              <div className="flex items-start gap-3">
                <span className="num text-[22px] font-semibold text-faint w-5">{i + 1}</span>
                <p className="flex-1 text-[15px] leading-relaxed">“{p}”</p>
                {idx === i ? (
                  <button className="btn-danger h-9" onClick={stop}><Square size={14} />Done <LevelDot level={r.level} /></button>
                ) : clips[i] ? (
                  <button className="btn-ghost h-9" onClick={() => record(i)} disabled={r.on}><RotateCcw size={14} />Again</button>
                ) : (
                  <button className="btn-sec h-9" onClick={() => record(i)} disabled={r.on}><Mic size={14} />Record</button>
                )}
              </div>
              {clips[i] && idx !== i && <div className="text-[12px] text-hr mt-1 pl-8 flex items-center gap-1"><Check size={13} />{clips[i]!.seconds.toFixed(1)} s recorded</div>}
              {idx === i && <canvas ref={r.canvas} className="w-full h-[40px] mt-2 rounded bg-black block" />}
            </li>
          ))}
        </ol>
        {r.problem && <div className="mt-3"><MicProblemCard problem={r.problem} /></div>}
        {problems.length > 0 && (
          <div className="mt-3 rounded-md border border-warn/50 bg-warn/[.07] p-3 text-[14px]" role="alert">
            <div className="flex items-center gap-2 text-warn font-medium"><AlertTriangle size={15} />Not saved</div>
            {problems.map(p => <p key={p} className="text-dim mt-1">{p}</p>)}
          </div>
        )}
        <button className="btn-pri h-10 mt-3" disabled={!all || busy || r.on} onClick={enrol}>
          {busy ? <Loader2 size={15} className="animate-spin" /> : <ShieldCheck size={15} />}Save my voice ID
        </button>
      </Panel>

      <div className="space-y-4">
        <Panel title="Status" sub={user?.name}>
          {st.me ? (
            <div className="text-[14px] space-y-1.5">
              <div className="flex items-center gap-2 text-hr"><UserCheck size={16} />Enrolled {new Date(st.me.updated_at).toLocaleDateString('en-GB')}</div>
              <div className="text-dim">{st.me.speech_seconds}s of speech · phrases {Math.round(st.me.consistency * 100)}% alike · match bar {st.me.threshold}</div>
              <div className="flex gap-2 pt-1">
                <button className="btn-sec h-8" onClick={testMe} disabled={r.on}>{r.on && idx === null ? <><Loader2 size={14} className="animate-spin" />Speak now…</> : <><AudioLines size={14} />Is this me?</>}</button>
                <button className="btn-ghost h-8 text-alarm" onClick={remove}><Trash2 size={14} />Delete</button>
              </div>
              {check && (
                <div className={clsx('rounded-md p-2.5 mt-1.5 text-[13px]', check.me?.match ? 'bg-hr/10 text-hr' : 'bg-warn/10 text-warn')}>
                  {check.me?.match ? `Recognised as you · score ${check.me.score}` : check.recognised_as ? `Sounded like ${check.recognised_as}` : `Not matched (score ${check.me?.score ?? '–'}, bar ${check.me?.threshold ?? '–'}). Re-enrol somewhere quiet.`}
                  <ul className="mt-1 text-dim">{check.scores.slice(0, 4).map((x: any) => <li key={x.name}>{x.name}: {x.score}</li>)}</ul>
                </div>
              )}
            </div>
          ) : <p className="text-[14px] text-dim">Not enrolled yet. Voice lock stays off for you until you are.</p>}
        </Panel>
        <Panel title="Enrolled crew on this device" sub={st.model}>
          {!st.roster.length ? <p className="text-[14px] text-dim">Nobody yet.</p> : (
            <ul className="text-[14px] divide-y divide-line">
              {st.roster.map((p: any) => (
                <li key={p.user_id} className="py-1.5 flex items-center gap-2">
                  <UserCheck size={14} className="text-hr" />{p.name}
                  <span className="ml-auto text-[12px] text-faint">{new Date(p.updated_at).toLocaleDateString('en-GB')}</span>
                  {can('admin') && p.user_id !== user?.id && (
                    <button className="btn-ghost h-7 px-1.5 text-alarm" title="Delete this voice ID" aria-label={`Delete voice ID of ${p.name}`}
                      onClick={async () => { if (confirm(`Delete ${p.name}'s voice ID?`)) { try { await api.voiceDelete(p.user_id); reload() } catch (e: any) { toast('err', e.message) } } }}><Trash2 size={13} /></button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <p className="text-[12px] text-faint mt-2">Voiceprints are stored in the encrypted device database. Enrolling or deleting is recorded in the audit ledger (fingerprint only).</p>
        </Panel>
      </div>
    </div>
  )
}
