"""
Noise filter for dictation: takes the siren, engine, wind and crowd down before the speech is recognised.

Model: GTCRN (Rong et al. 2024, MIT licence), 48 thousand parameters, 0.5 MB, runs many times faster than real time on one core.
It works on a spectrogram, 16 ms at a time. The recogniser was trained on natural recordings, and a fully cleaned signal has gaps it
has never heard, so part of the original is mixed back in. How much, and from which noise level, was chosen by measurement (see README).
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

SR, N, HOP = 16000, 512, 256
MODEL = Path(__file__).resolve().parent / "assets" / "gtcrn_simple.onnx"
_WIN = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N) / N)).astype(np.float32)
_sess = None
_lock = threading.Lock()
KEEP = 0.3                      # share of the original signal kept
CLEAN_DB = 25.0                 # quieter scenes than this are left alone


def available() -> bool:
    if not MODEL.exists():
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def noise_db(wav: np.ndarray) -> float:
    """How far speech stands above the scene (dB): loud frames against the quietest tenth. Above ~25 dB is a quiet room."""
    n = 320
    k = len(wav) // n
    if k < 10:
        return 60.0
    e = 10 * np.log10(np.mean(np.asarray(wav[:k * n], np.float64).reshape(k, n) ** 2, axis=1) + 1e-9)
    return float(np.clip(np.percentile(e, 90) - np.percentile(e, 10), 0, 60))


def stft(wav: np.ndarray) -> np.ndarray:
    x = np.pad(np.asarray(wav, np.float32), (HOP, HOP + (-len(wav)) % HOP), mode="reflect" if len(wav) > N else "constant")
    n = 1 + (len(x) - N) // HOP
    s = np.fft.rfft(x[np.arange(N)[None] + HOP * np.arange(n)[:, None]] * _WIN, axis=1)
    return np.stack([s.real, s.imag], -1).astype(np.float32)             # (T, 257, 2)


def istft(spec: np.ndarray, length: int) -> np.ndarray:
    f = np.fft.irfft(spec[..., 0] + 1j * spec[..., 1], N, axis=1).astype(np.float32) * _WIN
    out = np.zeros(HOP * (len(f) - 1) + N, np.float32)
    out[:HOP * (len(f) // 2 * 2 + 1) + N] += 0
    for k in (0, 1):                                                     # 50% overlap: even and odd frames never touch each other
        seg = f[k::2].reshape(-1)
        out[k * HOP:k * HOP + len(seg)] += seg
    return out[HOP:HOP + length]


def blend(wav: np.ndarray, clean: np.ndarray, keep: float = KEEP) -> np.ndarray:
    n = min(len(wav), len(clean))
    return (keep * wav[:n] + (1 - keep) * clean[:n]).astype(np.float32)


def _load():
    global _sess
    with _lock:
        if _sess is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = 1
            o.log_severity_level = 3
            _sess = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
    return _sess


def enhance(wav: np.ndarray) -> np.ndarray:
    s, spec = _load(), stft(wav)
    c = [np.zeros((2, 1, 16, 16, 33), np.float32), np.zeros((2, 3, 1, 1, 16), np.float32), np.zeros((2, 1, 33, 16), np.float32)]
    out = np.empty_like(spec)
    for i in range(len(spec)):
        y, *c = s.run(None, {"mix": spec[i][None, :, None, :], "conv_cache": c[0], "tra_cache": c[1], "inter_cache": c[2]})
        out[i] = y[0, :, 0]
    return istft(out, len(wav))


def filter_noise(wav: np.ndarray, mode: str = "auto") -> tuple[np.ndarray, dict]:
    """mode: auto (only when the scene is noisy) | on | off."""
    db = noise_db(wav)
    info = {"applied": False, "scene_db": round(db, 1), "mode": mode, "model": "GTCRN 48k"}
    if mode == "off" or not available() or (mode == "auto" and db >= CLEAN_DB) or len(wav) < 4000:
        return wav, info
    clean = enhance(wav)
    info["applied"] = True
    info["removed_db"] = round(float(10 * np.log10((np.mean(wav ** 2) + 1e-12) / (np.mean(clean ** 2) + 1e-12))), 1)
    return blend(wav, clean), info
