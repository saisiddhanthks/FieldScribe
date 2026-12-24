"""
Voice ID: dictation that listens only to the enrolled crew, like "Hey Siri" recognising its owner.

Each EMT enrols once (three short phrases, about 15 s). FieldScribe keeps a 256-number voiceprint, never the
audio. During dictation the recording is cut into 1.6 s windows; each window is compared with the voiceprints of
the crew on this incident, and only stretches spoken by them go to speech recognition. Bystanders, relatives,
the radio and the crowd at a roadside scene are dropped before Whisper ever hears them, and the screen shows
which parts were kept and who said them.

Model: the GE2E speaker encoder (3-layer LSTM, 40 mel bands, 256-d embedding; Wan et al. 2018), weights from
Resemblyzer (Apache-2.0, see assets/voiceid_ge2e.LICENSE). It runs here in plain numpy: no PyTorch, 2.6 MB of
float16 weights, about 0.05 s of CPU per second of audio on a laptop.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

SR = 16000
WIN, HOP = 400, 160            # 25 ms window, 10 ms hop
N_MELS = 40
PARTIAL = 160                  # frames per partial utterance (1.6 s)
MODEL_FILE = Path(__file__).resolve().parent / "assets" / "voiceid_ge2e.npz"

# Similarity defaults. Calibrated in tests/test_voiceid.py: same speaker scores 0.80-0.95 on clean audio,
# other speakers mostly 0.45-0.70. A per-person threshold is set at enrolment from how consistent their own
# phrases were, then clamped to this range.
THRESH_MIN, THRESH_MAX, THRESH_DEFAULT = 0.66, 0.82, 0.74
STRICTNESS = {"relaxed": -0.05, "normal": 0.0, "strict": 0.05}
MIN_ENROL_SPEECH_S = 6.0

_W: dict | None = None
_lock = threading.Lock()


# ----------------------------------------------------------------------------- model

def available() -> bool:
    return MODEL_FILE.exists()


def _weights() -> dict:
    global _W
    if _W is None:
        with _lock:
            if _W is None:
                z = np.load(MODEL_FILE)
                _W = {k.replace("__", "."): z[k].astype(np.float32) for k in z.files}
                for l in range(3):  # pre-transpose and fuse biases once
                    _W[f"wi{l}"] = np.ascontiguousarray(_W[f"lstm.weight_ih_l{l}"].T)
                    _W[f"wh{l}"] = np.ascontiguousarray(_W[f"lstm.weight_hh_l{l}"].T)
                    _W[f"b{l}"] = _W[f"lstm.bias_ih_l{l}"] + _W[f"lstm.bias_hh_l{l}"]
                _W["lw"] = np.ascontiguousarray(_W["linear.weight"].T)
                _W["lb"] = _W["linear.bias"]
    return _W


def _sigmoid(x):
    return 0.5 * (1.0 + np.tanh(0.5 * x))   # numerically safe logistic


def _encode(mels: np.ndarray) -> np.ndarray:
    """mels (B, T, 40) -> L2-normalised embeddings (B, 256). PyTorch LSTM gate order: input, forget, cell, output."""
    W = _weights()
    x = mels.astype(np.float32)
    B, T, _ = x.shape
    H = 256
    for l in range(3):
        xp = x @ W[f"wi{l}"] + W[f"b{l}"]          # (B, T, 4H), all input projections at once
        h = np.zeros((B, H), np.float32)
        c = np.zeros((B, H), np.float32)
        out = np.empty((B, T, H), np.float32)
        wh = W[f"wh{l}"]
        for t in range(T):
            g = xp[:, t] + h @ wh
            i, f, gg, o = _sigmoid(g[:, :H]), _sigmoid(g[:, H:2 * H]), np.tanh(g[:, 2 * H:3 * H]), _sigmoid(g[:, 3 * H:])
            c = f * c + i * gg
            h = o * np.tanh(c)
            out[:, t] = h
        x = out
    e = np.maximum(h @ W["lw"] + W["lb"], 0.0)
    return e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)


# ----------------------------------------------------------------------------- features

def _hz_to_mel(f):
    f = np.asarray(f, dtype=np.float64)
    m = f / (200.0 / 3)
    log_reg = f >= 1000.0
    return np.where(log_reg, 15.0 + np.log(np.maximum(f, 1e-9) / 1000.0) / (np.log(6.4) / 27.0), m)


def _mel_to_hz(m):
    m = np.asarray(m, dtype=np.float64)
    f = (200.0 / 3) * m
    log_reg = m >= 15.0
    return np.where(log_reg, 1000.0 * np.exp((np.log(6.4) / 27.0) * (m - 15.0)), f)


def _mel_fb() -> np.ndarray:
    """Slaney-style mel filterbank, area-normalised (same as librosa.filters.mel defaults)."""
    n_freq = WIN // 2 + 1
    fft_f = np.linspace(0, SR / 2, n_freq)
    mel_f = _mel_to_hz(np.linspace(_hz_to_mel(0.0), _hz_to_mel(SR / 2), N_MELS + 2))
    fdiff = np.diff(mel_f)
    ramps = mel_f[:, None] - fft_f[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    w = np.maximum(0, np.minimum(lower, upper))
    w *= (2.0 / (mel_f[2:N_MELS + 2] - mel_f[:N_MELS]))[:, None]
    return w.astype(np.float32)


_FB = _mel_fb()
_HANN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WIN) / WIN)).astype(np.float32)   # periodic Hann


def mel_frames(wav: np.ndarray) -> np.ndarray:
    """Power mel spectrogram (T, 40), centred frames, as the encoder was trained on (not log-mel)."""
    y = np.pad(wav.astype(np.float32), (WIN // 2, WIN // 2))
    n = 1 + (len(y) - WIN) // HOP
    if n <= 0:
        return np.zeros((0, N_MELS), np.float32)
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    spec = np.abs(np.fft.rfft(y[idx] * _HANN, axis=1)) ** 2
    return (spec.astype(np.float32) @ _FB.T).astype(np.float32)


def normalize_volume(wav: np.ndarray, target_dbfs: float = -30.0) -> np.ndarray:
    rms = float(np.sqrt(np.mean(wav.astype(np.float64) ** 2))) if wav.size else 0.0
    if rms <= 1e-6:
        return wav
    change = target_dbfs - 20 * np.log10(rms)
    return wav * (10 ** (change / 20)) if change > 0 else wav     # boost quiet audio only


def speech_mask(wav: np.ndarray, frame_ms: int = 30) -> np.ndarray:
    """Per-frame speech flag from energy above an adaptive noise floor (works without webrtcvad)."""
    n = SR * frame_ms // 1000
    k = len(wav) // n
    if k == 0:
        return np.zeros(0, bool)
    fr = wav[:k * n].reshape(k, n).astype(np.float64)
    db = 10 * np.log10(np.mean(fr ** 2, axis=1) + 1e-10)
    floor = np.percentile(db, 15)
    peak = np.percentile(db, 98)
    thr = max(floor + 9.0, peak - 38.0, -62.0)
    m = db > thr
    # smoothing (moving average of 8) + dilation by 6 frames, like Resemblyzer's VAD trimming
    w = 8
    avg = np.convolve(m.astype(float), np.ones(w) / w, mode="same") >= 0.5
    dil = np.convolve(avg.astype(float), np.ones(7), mode="same") > 0
    return dil


def trim_silence(wav: np.ndarray) -> np.ndarray:
    m = speech_mask(wav)
    if not m.any():
        return wav
    n = SR * 30 // 1000
    return wav[:len(m) * n][np.repeat(m, n)]


def decode(data: bytes, suffix: str = ".wav") -> np.ndarray:
    """16 kHz mono float32 from a WAV (what the app records) or any browser format (via PyAV)."""
    if data[:4] == b"RIFF":
        with wave.open(io.BytesIO(data)) as w:
            sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        if sw == 2:
            x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
        elif sw == 4:
            x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
        elif sw == 1:
            x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128.0
        else:
            raise ValueError(f"unsupported WAV sample width {sw}")
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
        return resample(x, sr)
    import os
    import tempfile
    from .asr import decode_audio
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(data)
        p = f.name
    try:
        return decode_audio(p)
    finally:
        try:
            os.unlink(p)
        except OSError:
            pass


def resample(x: np.ndarray, sr: int) -> np.ndarray:
    if sr == SR or x.size == 0:
        return x.astype(np.float32)
    # windowed-sinc low-pass then linear interpolation: plenty for speech going down to 16 kHz
    if sr > SR:
        cut = SR / sr * 0.5 * 0.92
        taps = 63
        t = np.arange(taps) - (taps - 1) / 2
        h = np.sinc(2 * cut * t) * np.hamming(taps)
        h /= h.sum()
        x = np.convolve(x, h, mode="same")
    n_out = int(round(len(x) * SR / sr))
    return np.interp(np.arange(n_out) * (sr / SR), np.arange(len(x)), x).astype(np.float32)


# ----------------------------------------------------------------------------- embeddings

def _partials(mel: np.ndarray, step: int) -> np.ndarray:
    """Overlapping 160-frame windows; a short clip is zero-padded to one window."""
    T = len(mel)
    if T < PARTIAL:
        mel = np.pad(mel, ((0, PARTIAL - T), (0, 0)))
        T = PARTIAL
    starts = list(range(0, T - PARTIAL + 1, step)) or [0]
    if T - (starts[-1] + PARTIAL) > step * 0.5:
        starts.append(T - PARTIAL)
    return np.stack([mel[s:s + PARTIAL] for s in starts]), np.array(starts)


def embed(wav: np.ndarray, preprocess: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Utterance embedding (256,) and the partial embeddings it averages (Resemblyzer: rate 1.3 partials/s)."""
    if preprocess:
        wav = trim_silence(normalize_volume(wav))
    mels, _ = _partials(mel_frames(wav), step=int(round(SR / 1.3 / HOP)))
    parts = _encode(mels)
    e = parts.mean(axis=0)
    return e / (np.linalg.norm(e) + 1e-9), parts


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-9))


# ----------------------------------------------------------------------------- enrolment

CONDITIONS = (20, 15, 10, 5)  # scene SNRs (dB) the voiceprint is also prepared for
NOISE_DROP = {20: 0.02, 15: 0.04, 10: 0.06, 5: 0.10}
TOO_NOISY_DB = 7.0            # below this speech-to-crowd ratio voices can't be told apart reliably


def _scene_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Speech-shaped, syllable-rate modulated noise: a stand-in for a crowd, traffic and sirens. Mixing it into the
    enrolment phrases gives voiceprints that match how the same voice sounds at a noisy roadside."""
    f = np.fft.rfftfreq(n, 1 / SR)
    shape = 1 / np.sqrt(np.maximum(f, 60.0)) * np.exp(-((np.maximum(f, 0) / 5000.0) ** 2))   # pink-ish, speech-like roll-off
    y = np.fft.irfft((rng.normal(size=len(f)) + 1j * rng.normal(size=len(f))) * shape, n)
    t = np.arange(n) / SR
    env = 1 + 0.5 * np.sin(2 * np.pi * 4.0 * t + rng.uniform(0, 6)) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t + rng.uniform(0, 6)))
    y = y * env
    return (y / (np.std(y) + 1e-9)).astype(np.float32)


def _with_noise(clip: np.ndarray, snr: float, rng: np.random.Generator) -> np.ndarray:
    sig = float(np.sqrt(np.mean(clip ** 2))) + 1e-9
    return clip + _scene_noise(len(clip), rng) * sig / (10 ** (snr / 20))


def build_voiceprint(clips: list[np.ndarray]) -> dict:
    """Voiceprint from several enrolment phrases, with a quality report and a per-person threshold."""
    clips = [c for c in clips if c.size]
    speech = [trim_silence(normalize_volume(c)) for c in clips]
    secs = [len(s) / SR for s in speech]
    total = sum(secs)
    problems = []
    if len(clips) < 3:
        problems.append("Record all three phrases")
    if total < MIN_ENROL_SPEECH_S:
        problems.append(f"Only {total:.1f} s of speech was heard. Speak each phrase fully, closer to the microphone")
    loud = [float(np.sqrt(np.mean(c ** 2))) for c in clips]
    if loud and min(loud) < 0.003:
        problems.append("One phrase was almost silent. Check the microphone is not muted")
    if problems:
        return {"ok": False, "problems": problems, "speech_seconds": round(total, 1)}
    embs, parts = [], []
    for s in speech:
        e, p = embed(s, preprocess=False)
        embs.append(e)
        parts.append(p)
    centroid = np.mean(embs, axis=0)
    centroid /= np.linalg.norm(centroid)
    # how alike the three phrases are, and how alike 1.6 s pieces are to the whole: this sets the bar
    pair = [cosine(embs[i], embs[j]) for i in range(len(embs)) for j in range(i + 1, len(embs))]
    allp = np.concatenate(parts)
    psims = allp @ centroid
    consistency = float(np.mean(pair)) if pair else 1.0
    if consistency < 0.70:
        return {"ok": False, "problems": ["The three phrases didn't sound like the same voice. Re-record somewhere quieter, "
                                          "with only you speaking"], "consistency": round(consistency, 3), "speech_seconds": round(total, 1)}
    thr = float(np.clip(np.percentile(psims, 10) - 0.08, THRESH_MIN, THRESH_MAX))
    # the same voice in noise: one voiceprint and threshold per scene noise level (multi-condition enrolment)
    rng = np.random.default_rng(1234)
    conds = []
    for snr in CONDITIONS:
        es, ps = [], []
        for c in clips:
            for _ in range(2):
                e, p = embed(_with_noise(c, snr, rng))
                es.append(e)
                ps.append(p)
        ce = np.mean(es, axis=0)
        ce /= np.linalg.norm(ce)
        cp = np.concatenate(ps) @ ce
        # bar for this noise level: what the person's own noisy phrases reach, but never stricter than the clean bar
        # minus the drop measured for that noise level on real speech in crowd babble
        selfcal = float(np.percentile(cp, 10) - 0.06)
        conds.append({"snr": snr, "embedding": ce.astype(np.float32),
                      "threshold": round(float(np.clip(min(selfcal, thr - NOISE_DROP[snr]), 0.50, THRESH_MAX)), 3)})
    return {"ok": True, "embedding": centroid.astype(np.float32), "threshold": round(thr, 3), "consistency": round(consistency, 3),
            "partial_mean": round(float(psims.mean()), 3), "speech_seconds": round(total, 1), "clips": len(clips), "conditions": conds}


def for_scene(vp: dict, snr_est: float) -> tuple[np.ndarray, float, int | None]:
    """The voiceprint and threshold prepared for this scene's noise level. snr_db() reads ~10 dB above the true
    speech-to-crowd ratio (measured on real speech mixed with babble at known levels)."""
    true_snr = snr_est - 10.0
    best = (35.0, vp["embedding"], vp.get("threshold", THRESH_DEFAULT), None)
    for c in vp.get("conditions") or []:
        if abs(true_snr - c["snr"]) < abs(true_snr - best[0]):
            best = (c["snr"], c["embedding"], c["threshold"], c["snr"])
    return best[1], best[2], best[3]


def pack_conditions(conds: list[dict]) -> str:
    return json.dumps([{"snr": c["snr"], "embedding": pack(c["embedding"]), "threshold": c["threshold"]} for c in conds or []])


def unpack_conditions(s: str | None) -> list[dict]:
    try:
        return [{"snr": c["snr"], "embedding": unpack(c["embedding"]), "threshold": c["threshold"]} for c in json.loads(s or "[]")]
    except Exception:
        return []


def pack(e: np.ndarray) -> str:
    return base64.b64encode(e.astype(np.float16).tobytes()).decode()


def unpack(s: str) -> np.ndarray:
    e = np.frombuffer(base64.b64decode(s), np.float16).astype(np.float32)
    return e / (np.linalg.norm(e) + 1e-9)


# ----------------------------------------------------------------------------- speaker-locked filtering

def snr_db(wav: np.ndarray) -> float:
    """Rough scene SNR: loud speech frames vs the quiet floor (babble, engine, wind)."""
    n = SR * 20 // 1000
    k = len(wav) // n
    if k < 4:
        return 45.0
    db = 10 * np.log10(np.mean(wav[:k * n].reshape(k, n).astype(np.float64) ** 2, axis=1) + 1e-10)
    return float(np.clip(np.percentile(db, 95) - np.percentile(db, 5), 0, 70))


def _cluster(emb: np.ndarray, tau: float) -> np.ndarray:
    """Average-linkage agglomerative clustering on cosine similarity; merge while the closest pair of
    clusters is at least `tau` alike. Windows of one voice stay ~0.8 alike even in crowd noise, different voices
    ~0.65, so voices separate even when the absolute match to a voiceprint drops."""
    n = len(emb)
    if n == 1:
        return np.zeros(1, int)
    S = emb @ emb.T
    np.fill_diagonal(S, -np.inf)
    size = np.ones(n)
    alive = np.ones(n, bool)
    lab = np.arange(n)
    while alive.sum() > 1:
        idx = np.argmax(S)
        i, j = divmod(int(idx), n)
        if S[i, j] < tau:
            break
        # Lance-Williams update for average linkage: merge j into i
        S[i, :] = (size[i] * S[i, :] + size[j] * S[j, :]) / (size[i] + size[j])
        S[:, i] = S[i, :]
        S[i, i] = -np.inf
        S[j, :] = -np.inf
        S[:, j] = -np.inf
        size[i] += size[j]
        alive[j] = False
        lab[lab == j] = i
    _, lab = np.unique(lab, return_inverse=True)
    return lab


def filter_speakers(wav: np.ndarray, prints: dict[str, dict], strictness: str = "normal", hop_s: float = 0.25) -> dict:
    """Keep only the stretches of `wav` spoken by one of `prints` ({name: {embedding, threshold}}).

    1. Speech detection, then 1.6 s windows every 0.25 s, embedded in one batch.
    2. The windows are clustered into voices (who-spoke-when), so the decision is made per voice using all of its
       windows, not per noisy window.
    3. A voice is accepted for an enrolled person when its match clears that person's threshold (lowered by how
       noisy the scene is) and it is clearly the closest voice in the recording. A crowd lowers every score; the
       crew member closest to the microphone still stands out from the other voices.
    4. Each 10 ms frame follows the windows centred nearest to it, so cut points fall between words.
    Returns {audio, segments:[{start,end,speaker,score,kept}], kept_s, dropped_s, speech_s, snr_db}."""
    t0 = time.perf_counter()
    off = STRICTNESS.get(strictness, 0.0)
    names = list(prints)
    if not names or wav.size == 0:
        return {"audio": wav, "segments": [], "kept_s": round(len(wav) / SR, 2), "dropped_s": 0.0, "speech_s": 0.0, "applied": False}
    x = normalize_volume(wav)
    snr = snr_db(x)
    scene = [for_scene(prints[n], snr) for n in names]               # noise-matched voiceprint per person
    E = np.stack([sc[0] for sc in scene])                            # (P, 256)
    thr = np.array([sc[1] + off for sc in scene])
    cond = scene[0][2]
    too_noisy = snr - 10.0 < TOO_NOISY_DB
    mel = mel_frames(x)
    T = len(mel)
    vm = speech_mask(x)
    sp = np.repeat(vm, 3)[:T]
    if len(sp) < T:
        sp = np.pad(sp, (0, T - len(sp)))
    empty = {"audio": np.zeros(0, np.float32), "segments": [], "kept_s": 0.0, "dropped_s": round(len(wav) / SR, 2), "speech_s": 0.0,
             "applied": True, "snr_db": round(snr, 1), "ms": round((time.perf_counter() - t0) * 1000)}
    if not sp.any():
        return empty
    step = max(1, int(round(hop_s * 100)))
    mels, starts = _partials(mel, step)
    win_sp = np.array([sp[s:s + PARTIAL].mean() for s in starts])
    use = win_sp >= 0.35
    if not use.any():
        use = win_sp >= win_sp.max()
    mels, starts = mels[use], starts[use]
    emb = _encode(mels)                                              # (W, 256)
    ws = emb @ E.T                                                   # (W, P) window-to-voiceprint match
    lab = _cluster(emb, tau=0.80)
    K = lab.max() + 1
    csize = np.bincount(lab, minlength=K)
    # a voice's score is the mean of its windows' scores (a centroid would score higher than any window and
    # would not be comparable with the per-person threshold, which is set from 1.6 s pieces at enrolment)
    cs = np.stack([ws[lab == k].mean(axis=0) for k in range(K)])     # (K, P)
    accept = np.full(K, -1)                                          # index of the enrolled person, or -1
    voices = []
    big = csize >= 3
    for k in range(K):
        p = int(cs[k].argmax())
        rivals = [cs[j, p] for j in range(K) if j != k and big[j]]
        margin = float(cs[k, p] - max(rivals)) if rivals else 0.0
        need = thr[p]
        ok = cs[k, p] >= need
        # a voice that clearly leads every other voice in the recording, and nearly clears the bar, is the crew
        # member closest to the microphone (in a crowd every score drops, the lead remains)
        if not ok and big[k] and margin >= 0.025 and cs[k, p] >= need - 0.035:
            ok = True
        if ok:
            accept[k] = p
        voices.append({"voice": k, "windows": int(csize[k]), "closest": names[p], "score": round(float(cs[k, p]), 3),
                       "need": round(float(need), 3), "margin": round(margin, 3), "accepted": bool(ok)})
    # frame decisions from the windows centred nearest each frame (triangular weights)
    vote = np.zeros(T)
    wsum = np.zeros(T)
    who = np.full((T, len(names)), 0.0)
    tri = 1.0 - np.abs(np.arange(PARTIAL) - (PARTIAL - 1) / 2) / (PARTIAL / 2) + 1e-3
    for s, k in zip(starts, lab):
        e = min(T, s + PARTIAL)
        w = tri[:e - s]
        wsum[s:e] += w
        if accept[k] >= 0:
            vote[s:e] += w
            who[s:e, accept[k]] += w
    keepf = (vote / np.maximum(wsum, 1e-9) >= 0.5) & sp & (wsum > 0)
    # one decision per stretch of speech between pauses, unless the stretch is long enough to hold a turn change
    segs = []
    i = 0
    while i < T:
        if not sp[i]:
            i += 1
            continue
        j = i
        while j < T and sp[j]:
            j += 1
        run = keepf[i:j]
        if j - i <= 150:                                             # <= 1.5 s: a single utterance, majority decides
            run[:] = run.mean() >= 0.5
        a = i
        while a < j:
            b = a
            while b < j and run[b - i] == run[a - i]:
                b += 1
            if b - a >= 15:
                kept = bool(run[a - i])
                region = slice(a, b)
                pi = int(who[region].sum(axis=0).argmax()) if kept else 0
                segs.append({"start": round(a / 100, 2), "end": round(b / 100, 2), "kept": kept,
                             "speaker": names[pi] if kept else None})
            a = b
        i = j
    merged = []
    for s in segs:
        if merged and merged[-1]["kept"] == s["kept"] and merged[-1]["speaker"] == s["speaker"] and s["start"] - merged[-1]["end"] < 0.4:
            merged[-1]["end"] = s["end"]
        else:
            merged.append(dict(s))
    fallback = None
    if too_noisy and not any(s["kept"] for s in merged) and merged:
        # a crowd this loud hides who is speaking: never silently lose the crew's dictation, keep it all and say so
        fallback = "too_noisy"
        for s in merged:
            s["kept"], s["speaker"] = True, None
    gap = np.zeros(int(0.25 * SR), np.float32)
    pieces = []
    for s in merged:
        if s["kept"]:
            a, b = int(s["start"] * SR), int(s["end"] * SR)
            pieces += [wav[max(0, a - 1200):min(len(wav), b + 1200)], gap]   # 75 ms padding so words aren't clipped
    audio = np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
    kept = sum(s["end"] - s["start"] for s in merged if s["kept"])
    dropped = sum(s["end"] - s["start"] for s in merged if not s["kept"])
    return {"audio": audio.astype(np.float32), "segments": merged, "voices": voices, "kept_s": round(kept, 2),
            "dropped_s": round(dropped, 2), "speech_s": round(kept + dropped, 2), "applied": True, "snr_db": round(snr, 1),
            "noise_profile": "clean" if cond is None else f"{cond} dB", "fallback": fallback,
            "windows": int(len(emb)), "ms": round((time.perf_counter() - t0) * 1000)}


def best_sample(wav: np.ndarray, prints: dict[str, dict], seconds: float = 3.0) -> np.ndarray | None:
    """The three seconds of this recording that sound most like an enrolled crew member: what voice isolation then follows."""
    n = int(seconds * SR)
    if not prints or len(wav) < n:
        return None
    x = normalize_volume(wav)
    mel = mel_frames(x)
    if len(mel) < PARTIAL:
        return None
    mels, starts = _partials(mel, 25)
    emb = _encode(mels)
    snr = snr_db(x)
    E = np.stack([for_scene(p, snr)[0] for p in prints.values()])
    sim = (emb @ E.T).max(axis=1)
    level = np.array([float(np.sqrt(np.mean(x[s * HOP:s * HOP + PARTIAL * HOP] ** 2))) for s in starts])
    sim = sim - 0.3 * (level < 0.35 * level.max())
    best, at = -9.0, 0
    for k in range(0, max(1, len(wav) - n + 1), 4000):
        inside = (starts * HOP >= k) & (starts * HOP + PARTIAL * HOP <= k + n)
        if inside.any() and sim[inside].mean() > best:
            best, at = float(sim[inside].mean()), k
    return wav[at:at + n]


def score_clip(wav: np.ndarray, prints: dict[str, dict]) -> list[dict]:
    e, _ = embed(wav)
    out = [{"name": n, "score": round(cosine(e, p["embedding"]), 3), "threshold": p.get("threshold", THRESH_DEFAULT)} for n, p in prints.items()]
    for o in out:
        o["match"] = o["score"] >= o["threshold"]
    return sorted(out, key=lambda o: -o["score"])


# ----------------------------------------------------------------------------- storage

def _db():
    from . import db
    db.get().execute("CREATE TABLE IF NOT EXISTS voiceprints (user_id TEXT PRIMARY KEY, name TEXT, embedding TEXT, threshold REAL, "
                     "consistency REAL, speech_seconds REAL, clips INTEGER, created_at TEXT, updated_at TEXT, conditions TEXT)")
    return db


def save(user: dict, vp: dict) -> dict:
    from . import audit
    db = _db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    packed = pack(vp["embedding"])
    with db.tx() as c:
        prev = c.execute("SELECT created_at FROM voiceprints WHERE user_id=?", (user["id"],)).fetchone()
        c.execute("INSERT INTO voiceprints(user_id,name,embedding,threshold,consistency,speech_seconds,clips,created_at,updated_at,conditions) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, embedding=excluded.embedding, "
                  "threshold=excluded.threshold, consistency=excluded.consistency, speech_seconds=excluded.speech_seconds, "
                  "clips=excluded.clips, updated_at=excluded.updated_at, conditions=excluded.conditions",
                  (user["id"], user["name"], packed, vp["threshold"], vp["consistency"], vp["speech_seconds"], vp["clips"],
                   prev["created_at"] if prev else now, now, pack_conditions(vp.get("conditions"))))
        # the ledger records that a voiceprint was enrolled and its fingerprint, never the voice itself
        audit.append("VOICE_ENROLLED", None, {"user_id": user["id"], "name": user["name"], "voiceprint_sha256": audit.sha256(packed.encode()),
                                              "speech_seconds": vp["speech_seconds"], "model": "GE2E-256"}, user["name"], con=c)
    return status_for(user["id"])


def delete(uid: str, by: str) -> bool:
    from . import audit
    db = _db()
    with db.tx() as c:
        n = c.execute("DELETE FROM voiceprints WHERE user_id=?", (uid,)).rowcount
        if n:
            audit.append("VOICE_DELETED", None, {"user_id": uid}, by, con=c)
    return bool(n)


def status_for(uid: str) -> dict | None:
    r = _db().q1("SELECT user_id,name,threshold,consistency,speech_seconds,clips,created_at,updated_at FROM voiceprints WHERE user_id=?", (uid,))
    return r


def roster() -> list[dict]:
    return _db().q("SELECT v.user_id, v.name, v.updated_at, u.role FROM voiceprints v LEFT JOIN users u ON u.id=v.user_id "
                   "WHERE COALESCE(u.active,1)=1 ORDER BY v.name")


def prints_for(uids: list[str]) -> dict[str, dict]:
    if not uids:
        return {}
    rows = _db().q(f"SELECT user_id,name,embedding,threshold,conditions FROM voiceprints WHERE user_id IN ({','.join('?' * len(uids))})", tuple(uids))
    return {r["name"]: {"user_id": r["user_id"], "embedding": unpack(r["embedding"]), "threshold": r["threshold"],
                        "conditions": unpack_conditions(r["conditions"])} for r in rows}


def info() -> dict:
    return {"available": available(), "model": "GE2E speaker encoder (LSTM 3x256, 40 mel) · numpy",
            "model_mb": round(MODEL_FILE.stat().st_size / 1e6, 1) if available() else None, "enrolled": len(roster()) if available() else 0}


__all__ = ["available", "embed", "build_voiceprint", "filter_speakers", "score_clip", "decode", "save", "delete", "status_for",
           "roster", "prints_for", "info", "json"]
