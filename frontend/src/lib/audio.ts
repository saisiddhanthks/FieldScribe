/**
 * Microphone capture for dictation, voice ID and voice confirm.
 *
 * Records raw PCM with an AudioWorklet (ScriptProcessor fallback), resamples to 16 kHz with the browser's own
 * resampler and sends a WAV file. No webm/opus decoding is needed on the laptop, and the exact samples Whisper
 * and the voice-ID model see are the ones recorded.
 *
 * Also explains, in plain words, why the microphone is not working (blocked in the app window, blocked by
 * Windows privacy settings, used by another app, no microphone, insecure page on a phone).
 */

/** True in the Android and iPhone app, where the backend runs inside the app itself. */
export const PHONE = !!(import.meta as any).env?.VITE_PHONE

export type MicProblem = { code: string; title: string; fix: string; windows?: boolean }

export function explainMicError(e: any): MicProblem {
  const name = e?.name || ''
  if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia)
    return {
      code: 'insecure', title: 'This page is not allowed to use a microphone',
      fix: location.protocol === 'http:' && !['localhost', '127.0.0.1'].includes(location.hostname)
        ? 'Phones and tablets need the secure address (https://…:8443). Open Settings → Preferences & app → Use it on phones.'
        : 'Use Microsoft Edge or Google Chrome.',
    }
  if (PHONE && (name === 'NotAllowedError' || name === 'SecurityError'))
    return { code: 'denied', title: 'FieldScribe may not use the microphone', fix: 'Open your phone’s Settings → Apps → FieldScribe (on iPhone: Settings → Safari) and allow the microphone, then try again.' }
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError')
    return {
      code: 'denied', title: 'Microphone permission is blocked', windows: true,
      fix: 'Restart FieldScribe from its desktop icon: it re-allows the microphone for its own window. If it is still blocked, '
        + 'Windows is blocking it: Settings → Privacy & security → Microphone → switch on “Microphone access”, “Let apps access your microphone” '
        + 'and “Let desktop apps access your microphone”.',
    }
  if (name === 'SilentMic')
    return { code: 'silent', title: 'The microphone is on but no sound is arriving', windows: true, fix: e.message }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError')
    return { code: 'none', title: 'No microphone found', fix: 'Plug in a headset or check the laptop microphone is enabled in Windows Sound settings.' }
  if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError')
    return {
      code: 'busy', title: 'The microphone is in use or blocked by Windows', windows: true,
      fix: 'Close other apps using it (Teams, Zoom, WhatsApp desktop). If nothing else uses it, Windows privacy settings may be blocking desktop apps: '
        + 'Settings → Privacy & security → Microphone.',
    }
  return { code: 'other', title: 'Microphone unavailable', fix: (e?.message || String(e)) + '. Try again, or restart FieldScribe.' }
}

export async function micPermission(): Promise<'granted' | 'denied' | 'prompt' | 'unknown'> {
  try {
    const p = await (navigator as any).permissions?.query({ name: 'microphone' })
    return (p?.state as any) || 'unknown'
  } catch { return 'unknown' }
}

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  process(inputs) { const ch = inputs[0] && inputs[0][0]; if (ch) this.port.postMessage(ch.slice(0)); return true }
}
registerProcessor('fs-tap', Tap)`

export type RecResult = { wav: Blob; seconds: number; peak: number; rms: number; sampleRate: number }

export class PcmRecorder {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private chunks: Float32Array[] = []
  private node: AudioNode | null = null
  private src: MediaStreamAudioSourceNode | null = null
  analyser: AnalyserNode | null = null
  started = 0

  label = ''

  async start(opts: { noiseSuppression?: boolean; deviceId?: string } = {}) {
    if (!navigator.mediaDevices?.getUserMedia) throw Object.assign(new Error('no getUserMedia'), { name: 'Insecure' })
    const base = { echoCancellation: true, noiseSuppression: opts.noiseSuppression ?? true, autoGainControl: true, channelCount: 1 }
    const want = opts.deviceId ?? micChoice()
    // Try the chosen microphone, then Windows' default, then plain audio, then every other microphone in turn: a headset that was
    // unplugged, or a driver that rejects the noise settings, must not stop the crew dictating.
    const tries: MediaTrackConstraints[] = [...(want ? [{ ...base, deviceId: { exact: want } }] : []), base, {}]
    let err: any = null
    const attempt = async (audio: MediaTrackConstraints) => {
      try { this.stream = await navigator.mediaDevices.getUserMedia({ audio: Object.keys(audio).length ? audio : true }); return true }
      catch (e: any) { err = err && err.name === 'NotAllowedError' ? err : e; return false }
    }
    let ok = false
    for (const t of tries) { ok = await attempt(t); if (ok || err?.name === 'NotAllowedError' || err?.name === 'SecurityError') break }
    if (!ok && !['NotAllowedError', 'SecurityError'].includes(err?.name)) {
      const all = await navigator.mediaDevices.enumerateDevices().catch(() => [])
      for (const d of all.filter(d => d.kind === 'audioinput' && d.deviceId && !['default', 'communications', want].includes(d.deviceId)))
        if (await attempt({ deviceId: { exact: d.deviceId } })) { ok = true; break }
    }
    if (!ok || !this.stream) throw err || new Error('microphone unavailable')
    this.label = this.stream.getAudioTracks()[0]?.label || ''
    const AC: typeof AudioContext = (window as any).AudioContext || (window as any).webkitAudioContext
    this.ctx = new AC()
    if (this.ctx.state === 'suspended') await this.ctx.resume()
    this.src = this.ctx.createMediaStreamSource(this.stream)
    this.analyser = this.ctx.createAnalyser(); this.analyser.fftSize = 2048
    this.src.connect(this.analyser)
    this.chunks = []
    const push = (x: Float32Array) => { this.chunks.push(x) }
    try {
      if (!this.ctx.audioWorklet) throw new Error('no worklet')
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
      await this.ctx.audioWorklet.addModule(url)
      URL.revokeObjectURL(url)
      const n = new AudioWorkletNode(this.ctx, 'fs-tap')
      n.port.onmessage = (e: MessageEvent) => push(e.data as Float32Array)
      this.src.connect(n)
      const sink = this.ctx.createGain(); sink.gain.value = 0      // keep the graph running without playing the mic back
      n.connect(sink).connect(this.ctx.destination)
      this.node = n
    } catch {
      const sp = this.ctx.createScriptProcessor(4096, 1, 1)
      sp.onaudioprocess = e => push(new Float32Array(e.inputBuffer.getChannelData(0)))
      this.src.connect(sp); sp.connect(this.ctx.destination)
      this.node = sp
    }
    this.started = Date.now()
  }

  get recording() { return !!this.stream }

  level(): number {
    if (!this.analyser) return 0
    const b = new Float32Array(this.analyser.fftSize)
    this.analyser.getFloatTimeDomainData(b)
    let s = 0
    for (let i = 0; i < b.length; i++) s += b[i] * b[i]
    return Math.sqrt(s / b.length)
  }

  async stop(): Promise<RecResult> {
    const ctx = this.ctx!
    const rate = ctx.sampleRate
    try { this.node?.disconnect(); this.src?.disconnect() } catch { /* noop */ }
    this.stream?.getTracks().forEach(t => t.stop())
    this.stream = null
    const n = this.chunks.reduce((a, c) => a + c.length, 0)
    const pcm = new Float32Array(n)
    let o = 0
    for (const c of this.chunks) { pcm.set(c, o); o += c.length }
    this.chunks = []
    try { await ctx.close() } catch { /* noop */ }
    this.ctx = null
    const x16 = await resample16k(pcm, rate)
    let peak = 0, ss = 0
    for (let i = 0; i < x16.length; i++) { const v = Math.abs(x16[i]); if (v > peak) peak = v; ss += v * v }
    return { wav: encodeWav(x16, 16000), seconds: x16.length / 16000, peak, rms: Math.sqrt(ss / Math.max(1, x16.length)), sampleRate: rate }
  }

  cancel() {
    try { this.node?.disconnect(); this.src?.disconnect() } catch { /* noop */ }
    this.stream?.getTracks().forEach(t => t.stop())
    this.stream = null
    this.ctx?.close().catch(() => {})
    this.ctx = null
    this.chunks = []
  }
}

async function resample16k(x: Float32Array, rate: number): Promise<Float32Array> {
  if (rate === 16000 || x.length === 0) return x
  const len = Math.max(1, Math.round(x.length * 16000 / rate))
  try {
    const OAC: typeof OfflineAudioContext = (window as any).OfflineAudioContext || (window as any).webkitOfflineAudioContext
    const off = new OAC(1, len, 16000)
    const buf = off.createBuffer(1, x.length, rate)
    buf.copyToChannel(x as any, 0)
    const s = off.createBufferSource(); s.buffer = buf; s.connect(off.destination); s.start()
    const out = await off.startRendering()
    return out.getChannelData(0).slice(0)
  } catch {
    // linear fallback
    const out = new Float32Array(len)
    for (let i = 0; i < len; i++) {
      const p = i * rate / 16000, k = Math.floor(p), f = p - k
      out[i] = (x[k] || 0) * (1 - f) + (x[k + 1] || 0) * f
    }
    return out
  }
}

export function encodeWav(x: Float32Array, rate: number): Blob {
  const b = new ArrayBuffer(44 + x.length * 2)
  const v = new DataView(b)
  const w = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)) }
  w(0, 'RIFF'); v.setUint32(4, 36 + x.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ')
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true)
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, 'data'); v.setUint32(40, x.length * 2, true)
  for (let i = 0; i < x.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x[i])) * 0x7fff, true)
  return new Blob([b], { type: 'audio/wav' })
}

/** Record for a fixed time (voice confirm) or until `until` resolves. */
export async function recordFor(seconds: number): Promise<RecResult> {
  const r = new PcmRecorder()
  await r.start()
  await new Promise(res => setTimeout(res, seconds * 1000))
  return r.stop()
}

// ---------------------------------------------------------------- which microphone (per device)

const MC = 'fs_mic'
export const micChoice = () => { try { return localStorage.getItem(MC) || '' } catch { return '' } }
export const setMicChoice = (id: string) => { try { id ? localStorage.setItem(MC, id) : localStorage.removeItem(MC) } catch { /* storage blocked */ } window.dispatchEvent(new Event('fs:mic')) }

// ---------------------------------------------------------------- voice lock preference (per device)

const VL = 'fs_voicelock'
export type VoiceLock = { on: boolean; partners: string[]; strictness: 'relaxed' | 'normal' | 'strict' }
export function voiceLock(): VoiceLock {
  try { return { on: true, partners: [], strictness: 'normal', ...JSON.parse(localStorage.getItem(VL) || '{}') } } catch { return { on: true, partners: [], strictness: 'normal' } }
}
export function setVoiceLock(v: Partial<VoiceLock>) {
  try { localStorage.setItem(VL, JSON.stringify({ ...voiceLock(), ...v })) } catch { /* noop */ }
  window.dispatchEvent(new Event('fs:voicelock'))
}

// ---------------------------------------------------------------- noise filter preference (per device)

const NF = 'fs_noise'
export const noiseMode = (): 'auto' | 'on' | 'off' => { try { return (localStorage.getItem(NF) as any) || 'auto' } catch { return 'auto' } }
export const setNoiseMode = (v: string) => { try { localStorage.setItem(NF, v) } catch { /* storage blocked */ } }
