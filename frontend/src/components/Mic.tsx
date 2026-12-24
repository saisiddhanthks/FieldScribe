import { useCallback, useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Settings2, RefreshCw, CheckCircle2, AlertTriangle, Loader2, UserCheck, Users } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../lib/api'
import { PcmRecorder, explainMicError, micChoice, micPermission, setMicChoice, type MicProblem, type RecResult } from '../lib/audio'

/** Start/stop recording with a live waveform, and plain-language problems when the microphone fails. */
export function useRecorder() {
  const rec = useRef<PcmRecorder | null>(null)
  const [on, setOn] = useState(false)
  const [secs, setSecs] = useState(0)
  const [level, setLevel] = useState(0)
  const [problem, setProblem] = useState<MicProblem | null>(null)
  const [silent, setSilent] = useState(false)
  const [label, setLabel] = useState('')
  const raf = useRef(0)
  const canvas = useRef<HTMLCanvasElement | null>(null)

  const heard = useRef(0)
  const loop = () => {
    const r = rec.current
    if (!r?.recording) return
    const lv = r.level()
    setLevel(lv)
    // say so while they are still speaking, not after a minute of recorded silence
    if (lv > 0.0008) heard.current = Date.now()
    const quiet = Date.now() - heard.current > 3500
    setSilent(quiet)
    setSecs(Math.floor((Date.now() - r.started) / 1000))
    const c = canvas.current
    if (c && r.analyser) {
      const g = c.getContext('2d')!, w = c.width = c.clientWidth * 2, h = c.height = 140
      const buf = new Uint8Array(r.analyser.fftSize)
      r.analyser.getByteTimeDomainData(buf)
      g.fillStyle = '#000'; g.fillRect(0, 0, w, h)
      g.strokeStyle = '#35d0f0'; g.lineWidth = 3; g.shadowColor = '#35d0f0'; g.shadowBlur = 8; g.beginPath()
      for (let i = 0; i < buf.length; i++) { const x = (i / buf.length) * w, y = (buf[i] / 255) * h; i ? g.lineTo(x, y) : g.moveTo(x, y) }
      g.stroke()
    }
    raf.current = requestAnimationFrame(loop)
  }
  const start = useCallback(async () => {
    setProblem(null)
    const r = new PcmRecorder()
    try {
      await r.start()
    } catch (e) {
      setProblem(explainMicError(e))
      return false
    }
    rec.current = r
    heard.current = Date.now()
    setLabel(r.label); setSilent(false)
    setOn(true); setSecs(0)
    raf.current = requestAnimationFrame(loop)
    return true
  }, [])
  const stop = useCallback(async (): Promise<RecResult | null> => {
    cancelAnimationFrame(raf.current)
    const r = rec.current
    rec.current = null
    setOn(false); setLevel(0); setSilent(false)
    const c = canvas.current
    c?.getContext('2d')?.clearRect(0, 0, c.width, c.height)
    if (!r) return null
    return r.stop()
  }, [])
  useEffect(() => () => { cancelAnimationFrame(raf.current); rec.current?.cancel() }, [])
  return { on, secs, level, silent, label, problem, setProblem, start, stop, canvas }
}

export function MicProblemCard({ problem, onRetry }: { problem: MicProblem; onRetry?: () => void }) {
  const [opened, setOpened] = useState<boolean | null>(null)
  const local = ['127.0.0.1', 'localhost'].includes(location.hostname)
  return (
    <div className="rounded-md border border-alarm/50 bg-alarm/[.07] p-3 text-[14px]" role="alert">
      <div className="flex items-center gap-2 font-medium text-alarm"><MicOff size={16} />{problem.title}</div>
      <p className="text-dim mt-1">{problem.fix}</p>
      <div className="flex flex-wrap gap-2 mt-2">
        {problem.windows && local && (
          <button className="btn-sec h-8" onClick={async () => { try { const r: any = await api.openMicSettings(); setOpened(!!r.opened) } catch { setOpened(false) } }}>
            <Settings2 size={14} />Open Windows microphone settings
          </button>
        )}
        {onRetry && <button className="btn-ghost h-8" onClick={onRetry}><RefreshCw size={14} />Try again</button>}
      </div>
      {opened === false && <p className="text-[12px] text-faint mt-1">Couldn’t open it from here. Press Windows key, type “microphone privacy”, and open it.</p>}
    </div>
  )
}

/** Pick the microphone. Laptops often list a dead virtual or Bluetooth input as the default. */
export function MicPicker({ disabled }: { disabled?: boolean }) {
  const [devs, setDevs] = useState<MediaDeviceInfo[]>([])
  const [id, setId] = useState(micChoice())
  useEffect(() => {
    const load = () => navigator.mediaDevices?.enumerateDevices().then(d => setDevs(d.filter(x => x.kind === 'audioinput' && x.deviceId && x.label && !['default', 'communications'].includes(x.deviceId)))).catch(() => {})
    const sync = () => { setId(micChoice()); load() }
    load()
    navigator.mediaDevices?.addEventListener?.('devicechange', load); window.addEventListener('fs:mic', sync)
    return () => { navigator.mediaDevices?.removeEventListener?.('devicechange', load); window.removeEventListener('fs:mic', sync) }
  }, [disabled])
  if (devs.length < 2) return null
  return (
    <select className="input h-8 py-0 w-auto max-w-[260px] text-[13px]" value={devs.some(d => d.deviceId === id) ? id : ''} disabled={disabled} aria-label="Microphone"
      onChange={e => { setId(e.target.value); setMicChoice(e.target.value) }}>
      <option value="">Default microphone</option>{devs.map(d => <option key={d.deviceId} value={d.deviceId}>{d.label}</option>)}
    </select>
  )
}

/** Settings → Microphone: permission, Windows privacy switches, and a live level test. */
export function MicCheck() {
  const r = useRecorder()
  const [perm, setPerm] = useState<string>('unknown')
  const [win, setWin] = useState<any>(null)
  const [devs, setDevs] = useState<MediaDeviceInfo[]>([])
  const [result, setResult] = useState<RecResult | null>(null)
  const refresh = async () => {
    setPerm(await micPermission())
    try { setWin(await api.deviceMic()) } catch { setWin(null) }
    try { setDevs((await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audioinput')) } catch { setDevs([]) }
  }
  useEffect(() => { refresh() }, [])
  const test = async () => {
    setResult(null)
    if (!(await r.start())) return refresh()
    setTimeout(async () => { const x = await r.stop(); setResult(x); refresh() }, 3000)
  }
  const Row = ({ ok, warn, label, detail }: { ok: boolean; warn?: boolean; label: string; detail: string }) => (
    <li className="flex items-start gap-2.5 py-1.5">
      {ok ? <CheckCircle2 size={16} className="text-hr mt-0.5" /> : warn ? <AlertTriangle size={16} className="text-warn mt-0.5" /> : <MicOff size={16} className="text-alarm mt-0.5" />}
      <div><div className="text-[14px]">{label}</div><div className="text-[13px] text-dim">{detail}</div></div>
    </li>
  )
  return (
    <div className="space-y-3">
      <ul>
        <Row ok={perm === 'granted'} warn={perm === 'prompt' || perm === 'unknown'} label="Permission in this window"
          detail={perm === 'granted' ? 'Allowed' : perm === 'denied' ? 'Blocked. Restart FieldScribe from the desktop icon (it re-allows its own window).' : 'Will ask the first time you dictate'} />
        {win?.os === 'windows' && <Row ok={!win.windows_blocked} label="Windows privacy" detail={win.windows_blocked ? win.fix : 'Desktop apps may use the microphone'} />}
        <Row ok={devs.length > 0} label="Microphones" detail={devs.length ? devs.map(d => d.label || 'Microphone').join(' · ') : 'None listed yet (names appear after permission is given)'} />
      </ul>
      <div className="rounded-md border border-line bg-black overflow-hidden relative">
        <canvas ref={r.canvas} className="w-full h-[56px] block" />
        {!r.on && <div className="absolute inset-0 flex items-center justify-center text-[13px] text-faint">{result ? `Heard ${result.seconds.toFixed(1)} s · peak ${(result.peak * 100).toFixed(0)}%` : 'Press Test and say a few words'}</div>}
      </div>
      {result && result.peak < 0.02 && <p className="text-[13px] text-warn">Almost silent. Check the microphone isn’t muted and is the default input in Windows Sound settings.</p>}
      {result && result.peak >= 0.02 && <p className="text-[13px] text-hr">The microphone works. Dictation is ready.</p>}
      {r.problem && <MicProblemCard problem={r.problem} onRetry={test} />}
      <div className="flex flex-wrap items-center gap-2"><MicPicker disabled={r.on} />
      <button className="btn-pri" onClick={test} disabled={r.on}>{r.on ? <><Loader2 size={15} className="animate-spin" />Listening… {3 - r.secs}s</> : <><Mic size={15} />Test microphone</>}</button></div>
    </div>
  )
}

/** Who-spoke-when strip after a voice-locked dictation: kept (crew) vs dropped (bystanders, crowd). */
export function VoiceLockStrip({ lock }: { lock: any }) {
  if (!lock) return null
  const segs: any[] = lock.segments || []
  const total = Math.max(0.1, ...segs.map(s => s.end))
  const names: string[] = lock.speakers || []
  const color = (s: any) => !s.kept ? '#3a454d' : ['#3ee07f', '#35d0f0', '#c08bff', '#f3cf3a'][Math.max(0, names.indexOf(s.speaker)) % 4]
  return (
    <div className="rounded-md border border-line bg-black/40 p-2.5 mt-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
        <span className="flex items-center gap-1.5 text-ink"><UserCheck size={14} className="text-hr" />Voice lock</span>
        <span className="text-dim">kept <b className="text-ink num">{lock.kept_s}s</b> from {names.join(', ') || 'crew'}</span>
        <span className="text-dim">dropped <b className="text-ink num">{lock.dropped_s}s</b> of other voices</span>
        {lock.noise_profile && <span className="text-faint">scene noise: {lock.noise_profile}</span>}
        <span className="text-faint ml-auto">{lock.ms} ms</span>
      </div>
      <div className="relative h-3 mt-2 rounded bg-raise overflow-hidden" aria-label="Who spoke when">
        {segs.map((s, i) => (
          <div key={i} title={`${s.start}-${s.end}s · ${s.kept ? s.speaker || 'kept' : 'dropped: not an enrolled crew voice'}`}
            className="absolute top-0 h-full" style={{ left: `${(s.start / total) * 100}%`, width: `${Math.max(0.6, ((s.end - s.start) / total) * 100)}%`, background: color(s) }} />
        ))}
      </div>
      {lock.fallback === 'too_noisy' && (
        <p className="text-[13px] text-warn mt-1.5 flex items-center gap-1.5"><AlertTriangle size={14} />Too noisy to tell voices apart, so nothing was dropped. Check the transcript before signing.</p>
      )}
      {!lock.fallback && lock.kept_s === 0 && lock.speech_s > 0 && (
        <p className="text-[13px] text-warn mt-1.5 flex items-center gap-1.5"><Users size={14} />No enrolled crew voice heard. Speak closer to the microphone, or switch voice lock off.</p>
      )}
    </div>
  )
}

export function LevelDot({ level }: { level: number }) {
  const v = Math.min(1, level * 8)
  return <span className={clsx('inline-block w-2.5 h-2.5 rounded-full transition-transform')} style={{ background: '#ff4b4b', transform: `scale(${0.8 + v * 0.9})` }} />
}
