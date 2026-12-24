"""
Voice isolation: keeps the person speaking into the device and takes the other voices out, before the speech is recognised.

A noise filter cannot do this, because a crowd is speech too. Model: VoxLock (Apache-2.0, 74 MB int8), which follows one voice given three
seconds of it. With voice ID on, those seconds are the part of the dictation that best matches the crew's voiceprint. Without it, they are
the loudest three seconds, which belong to whoever is closest to the microphone. No recording of anyone's voice is stored.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

SR, N, HOP, CHUNK = 16000, 512, 128, 100
DIR = Path(os.environ.get("FIELDSCRIBE_VOXLOCK", Path(__file__).resolve().parents[1] / "models" / "voxlock"))
SAMPLE = 3 * SR
GAIN = -0.5
KEEP = 0.1                       # a little of the original underneath, so that the recogniser never meets total silence between words
_s: tuple | None = None
_lock = threading.Lock()
_W2 = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N) / N)).astype(np.float32) ** 2


def available() -> bool:
    if not ((DIR / "chunk_int8.onnx").exists() and (DIR / "enroll.onnx").exists()):
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def loudest(wav: np.ndarray) -> np.ndarray:
    """The loudest three seconds; a shorter recording is repeated until it is long enough."""
    if len(wav) < SAMPLE:
        return np.tile(wav, int(np.ceil(SAMPLE / max(1, len(wav)))))[:SAMPLE]
    e = np.concatenate([[0.0], np.cumsum(np.asarray(wav, np.float64) ** 2)])
    st = np.arange(0, len(wav) - SAMPLE + 1, 160)
    k = int(st[int((e[st + SAMPLE] - e[st]).argmax())])
    return wav[k:k + SAMPLE]


def _load():
    global _s
    with _lock:
        if _s is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = int(os.environ.get("FIELDSCRIBE_ASR_THREADS", str(max(1, min(4, (os.cpu_count() or 2) - 1)))))
            o.log_severity_level = 3
            _s = tuple(ort.InferenceSession(str(DIR / f), o, providers=["CPUExecutionProvider"]) for f in ("enroll.onnx", "chunk_int8.onnx"))
    return _s


def isolate(wav: np.ndarray, sample: np.ndarray | None = None, keep: float = KEEP) -> np.ndarray:
    wav = np.asarray(wav, np.float32)
    if len(wav) < SR // 2:
        return wav
    enroll, chunk = _load()
    s = np.asarray(sample if sample is not None and len(sample) >= SR else wav, np.float32)
    mag, ctx = enroll.run(None, {"enroll": loudest(s)[None]})
    x = np.pad(wav, N // 2, mode="reflect")
    total = 1 + (len(x) - N) // HOP
    out = np.zeros(len(x) + N, np.float32)
    w = np.zeros(len(x) + N, np.float32)
    h = c = np.zeros((6, 32, 256), np.float32)
    at = np.arange(N)
    for k in range(0, total, CHUNK):
        n = min(CHUNK, total - k)
        f, h, c = chunk.run(None, {"wav": x[k * HOP:k * HOP + (n - 1) * HOP + N][None], "enroll_mag": mag, "context": ctx, "h": h, "c": c})
        idx = (k + np.arange(n))[:, None] * HOP + at
        np.add.at(out, idx, f.reshape(n, N))
        np.add.at(w, idx, np.broadcast_to(_W2, (n, N)))
    y = (out / np.where(w > 1e-11, w, 1.0))[N // 2:N // 2 + len(wav)] * GAIN
    if len(y) < len(wav):
        y = np.pad(y, (0, len(wav) - len(y)))
    return (y + keep * wav).astype(np.float32)
