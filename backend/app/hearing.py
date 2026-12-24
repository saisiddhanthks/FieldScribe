"""
From a recording to text, in the order it happens:

  noise filter / voice isolation  ->  recogniser  ->  the version the recogniser is surest of  ->  tokeniser (nlp/voicetext.py)

No single filter wins everywhere. In our tests the noise filter helped with sirens and engines and hurt in a crowd, and voice isolation did
the opposite. So in a noisy scene the recording is recognised as it is and through each filter, and the most certain reading is kept. The
screen shows which one was used. In a quiet room only the recording itself is used, which is fastest.
"""
from __future__ import annotations

import time

import numpy as np

from . import denoise, isolate, medasr

QUIET_DB = 24.0
FILTER_BONUS = 0.0


def certainty(logits: np.ndarray) -> float:
    """Mean probability of the best piece over the frames where something was said, less a penalty for hearing very little."""
    lp = medasr._log_softmax(np.asarray(logits, np.float32))
    said = lp.argmax(-1) != 0
    if said.sum() < 3:
        return 0.0
    p = np.exp(lp.max(-1))
    near = said.copy()
    near[1:] |= said[:-1]
    near[:-1] |= said[1:]
    return float(p[near].mean())


def versions(wav: np.ndarray, noise: str = "auto", sample: np.ndarray | None = None) -> tuple[list[tuple[str, np.ndarray]], float]:
    db = denoise.noise_db(wav)
    out = [("as recorded", wav)]
    if noise == "off" or (noise == "auto" and db >= QUIET_DB) or len(wav) < 8000:
        return out, db
    if denoise.available():
        out.append(("noise filter", denoise.blend(wav, denoise.enhance(wav))))
    if isolate.available():
        out.append(("voice isolation", isolate.isolate(wav, sample)))
    return out, db


def listen(wav: np.ndarray, noise: str = "auto", sample: np.ndarray | None = None) -> dict:
    """16 kHz mono float32 -> {text, noise: {scene_db, used, tried}, confidence, unsure}"""
    t0 = time.perf_counter()
    wav = np.asarray(wav, np.float32)
    vs, db = versions(wav, noise, sample)
    tried = []
    for name, w in vs:
        parts = [medasr.run(c) for c in medasr.chunks(w)]
        c = [certainty(p) for p in parts]
        n = [max(1, int((p.argmax(-1) != 0).sum())) for p in parts]
        tried.append((name, parts, float(np.average(c, weights=n)) if parts else 0.0))
    best = max(tried, key=lambda x: x[2] + (0 if x[0] == "as recorded" else FILTER_BONUS))
    dec = [medasr.decode(p) for p in best[1]]
    unsure = [u for d in dec for u in d.get("unsure", [])]
    return {"text": " ".join(d["text"] for d in dec if d["text"]), "greedy": " ".join(d["greedy"] for d in dec if d["greedy"]),
            "confidence": round(best[2], 3), "unsure": unsure,
            "noise": {"scene_db": round(db, 1), "quiet": len(vs) == 1, "used": best[0], "tried": {n: round(c, 3) for n, _, c in tried}},
            "ms": round((time.perf_counter() - t0) * 1000)}
