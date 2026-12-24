"""
Clinical speech recognition that is light enough for a phone.

Model: MedASR (Google Health AI Developer Foundations), a 105M-parameter Conformer trained on medical dictation, int8 ONNX, 154 MB.
It is a CTC model: one pass over the audio gives, for every 40 ms, the probability of each of 512 word pieces. That output is
turned into text here, by a beam search that knows the crew's drug list, so "on dansetron" and "ondansetron" compete with the
formulary's help instead of the first guess winning.

Only numpy is needed around the model, so exactly the same code runs on the laptop (onnxruntime) and inside the phone app
(onnxruntime-web, which passes the logits to decode()).
"""
from __future__ import annotations

import math
import os
import re
import threading
from pathlib import Path

import numpy as np

SR = 16000
N_MELS = 128
FRAME_S = 0.04                      # one CTC frame: 10 ms hop x 4 subsampling
LEAD_S, TAIL_S = 0.6, 0.6           # silence added around the speech; without it the model swallows the first sound
MAX_CHUNK_S = 28.0
DIR = Path(os.environ.get("FIELDSCRIBE_MEDASR", Path(__file__).resolve().parents[1] / "models" / "medasr"))
_sess = None
_lock = threading.Lock()


def available() -> bool:
    if not (DIR / "model.int8.onnx").exists():
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


# ----------------------------------------------------------------------------- features (Kaldi log-mel, 128 bins, 125-7500 Hz)

def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, np.float64) / 700.0)


def _bank() -> np.ndarray:
    lo, hi = _mel(125.0), _mel(7500.0)
    d = (hi - lo) / (N_MELS + 1)
    fm = _mel(np.arange(256) * SR / 512.0)
    left = lo + np.arange(N_MELS)[:, None] * d
    up, dn = (fm - left) / d, (left + 2 * d - fm) / d
    return np.maximum(0.0, np.minimum(up, dn)).astype(np.float32)


_FB = _bank()
_WIN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)).astype(np.float32)


def features(wav: np.ndarray) -> np.ndarray:
    wav = np.asarray(wav, np.float32)
    n = 1 + (len(wav) - 400) // 160
    if n < 8:
        return np.zeros((0, N_MELS), np.float32)
    idx = np.arange(400)[None, :] + 160 * np.arange(n)[:, None]
    p = np.abs(np.fft.rfft(wav[idx] * _WIN, 512, axis=1)[:, :256]) ** 2
    return np.log(np.maximum(p.astype(np.float32) @ _FB.T, np.finfo(np.float32).eps)).astype(np.float32)


def pad(wav: np.ndarray) -> np.ndarray:
    """Level the loudness and add quiet room tone before and after (not digital zero, which the model has never heard)."""
    wav = np.asarray(wav, np.float32)
    rms = float(np.sqrt(np.mean(wav ** 2))) if wav.size else 0.0
    if rms > 1e-6:
        wav = wav * min(0.08 / rms, 0.98 / (float(np.abs(wav).max()) + 1e-9))
    rng = np.random.default_rng(0)
    tone = lambda s: rng.normal(0, 1e-4, int(s * SR)).astype(np.float32)
    return np.concatenate([tone(LEAD_S), wav, tone(TAIL_S)])


def chunks(wav: np.ndarray, limit_s: float = MAX_CHUNK_S) -> list[np.ndarray]:
    """Long dictations are cut at the quietest moment, never in the middle of a word."""
    out, lim = [], int(limit_s * SR)
    while len(wav) > lim:
        a = lim - 8 * SR
        e = np.convolve(wav[a:lim] ** 2, np.ones(3200, np.float32) / 3200, "valid")
        cut = a + int(e.argmin()) + 1600
        out.append(wav[:cut])
        wav = wav[cut:]
    out.append(wav)
    return [c for c in out if len(c) > 1600]


# ----------------------------------------------------------------------------- vocabulary

_VOCAB: list[str] | None = None


def vocab() -> list[str]:
    global _VOCAB
    if _VOCAB is None:
        v = [""] * 512
        for ln in (Path(__file__).resolve().parent / "assets" / "medasr_tokens.txt").read_text("utf-8").splitlines():
            t, i = ln.rsplit(" ", 1)
            v[int(i)] = "" if t in ("<blk>", "<s>", "</s>", "<unk>") else t.replace("\u2581", " ")
        _VOCAB = v
    return _VOCAB


class Trie:
    """Letters of every formulary phrase. Each letter that follows a phrase earns a bonus; leaving a phrase half-way pays it back."""

    def __init__(self, phrases, per_char: float, whole: float):
        self.per, self.whole = per_char, whole
        self.next: list[dict] = [{}]
        self.end = [False]
        for p in phrases:
            n = 0
            for ch in p.lower():
                if ch not in self.next[n]:
                    self.next[n][ch] = len(self.next)
                    self.next.append({})
                    self.end.append(False)
                n = self.next[n][ch]
            self.end[n] = True

    def step(self, state: tuple, piece: str) -> tuple[tuple, float]:
        """state = (node or -1, bonus held so far). -1: inside a word that is not on the list."""
        node, held = state
        gain = 0.0
        for ch in piece.lower():
            edge = not ch.isalnum()
            if node > 0:
                nx = self.next[node].get(ch)
                if nx is not None:
                    node, held, gain = nx, held + self.per, gain + self.per
                    continue
                if edge and self.end[node]:
                    gain += self.whole
                else:
                    gain -= held
                node, held = (0 if edge else -1), 0.0
                continue
            if edge:
                node = 0
            elif node == 0:
                nx = self.next[0].get(ch)
                if nx is None:
                    node = -1
                else:
                    node, held, gain = nx, self.per, gain + self.per
        return (node, held), gain

    def finish(self, state: tuple) -> float:
        node, held = state
        return 0.0 if node <= 0 else (self.whole if self.end[node] else -held)


_TRIE: Trie | None = None
PER_CHAR = float(os.environ.get("FIELDSCRIBE_DRUG_BOOST", "0.8"))
WHOLE = 1.5
SPOKEN = ["intramuscular", "intranasal", "intravenous", "subcutaneous", "sublingual", "nebulised", "nebulized", "orally", "chewed", "ampoule",
          "millilitres", "micrograms", "milligrams", "litres per minute", "pulse", "blood pressure", "respiratory rate", "temperature",
          "blood sugar", "gcs", "grbs", "spo2", "non rebreather", "cervical collar", "suction", "splint", "cannula", "ecg", "defibrillation"]


def trie() -> Trie:
    global _TRIE
    if _TRIE is None:
        from .nlp import lexicon as L
        words = set(SPOKEN)
        for name, d in L.DRUGS.items():
            for a in [name, *d["aliases"]]:
                a = a.lower().strip()
                if len(a) >= 4 and re.fullmatch(r"[a-z][a-z '\-]+", a) and a not in getattr(L, "AMBIGUOUS", ()):
                    words.add(a)
        _TRIE = Trie(sorted(words), PER_CHAR, WHOLE)
    return _TRIE


# ----------------------------------------------------------------------------- decoding

def _log_softmax(x: np.ndarray) -> np.ndarray:
    x = x.astype(np.float32)
    x = x - x.max(axis=-1, keepdims=True)
    return x - np.log(np.exp(x).sum(axis=-1, keepdims=True))


def greedy(logits: np.ndarray) -> str:
    ids = logits.argmax(-1)
    v = vocab()
    return "".join(v[int(i)] for k, i in enumerate(ids) if i and (k == 0 or i != ids[k - 1])).strip()


def beam(logits: np.ndarray, width: int = 10, topk: int = 8, floor: float = -9.0, tr: Trie | None = None) -> list[tuple[str, float]]:
    """CTC prefix beam search with the formulary trie. Returns [(text, log score)], best first."""
    lp = _log_softmax(logits)
    v = vocab()
    tr = tr or trie()
    NEG = -1e30
    add = lambda a, b: a if b <= NEG else b if a <= NEG else (a + math.log1p(math.exp(b - a)) if a > b else b + math.log1p(math.exp(a - b)))
    # prefix (tuple of ids) -> [p(blank end), p(token end), trie state, bonus]
    beams = {(): [0.0, NEG, (0, 0.0), 0.0]}
    for t in range(len(lp)):
        row = lp[t]
        if row[0] > -0.0005 and all(b[1] < b[0] - 12 for b in beams.values()):
            for b in beams.values():                                       # certain silence: nothing can change
                b[0], b[1] = add(b[0], b[1]) + float(row[0]), NEG
            continue
        cand = np.argpartition(-row, topk)[:topk]
        lim = max(floor, float(row.max()) - 7.0)
        cand = [int(c) for c in cand if row[c] > lim or c == 0]
        if 0 not in cand:
            cand.append(0)
        new: dict = {}
        for pre, (pb, pn, st, bo) in beams.items():
            total = add(pb, pn)
            for c in cand:
                p = float(row[c])
                if c == 0 or v[c] == "":
                    e = new.setdefault(pre, [NEG, NEG, st, bo])
                    e[0] = add(e[0], total + p)
                    continue
                if pre and pre[-1] == c:
                    e = new.setdefault(pre, [NEG, NEG, st, bo])
                    e[1] = add(e[1], pn + p)                               # same piece held longer
                    src = pb                                               # a repeat needs a blank between
                    if src <= NEG:
                        continue
                else:
                    src = total
                k = pre + (c,)
                e = new.get(k)
                if e is None:
                    s2, g = tr.step(st, v[c])
                    e = new[k] = [NEG, NEG, s2, bo + g]
                e[1] = add(e[1], src + p)
        beams = dict(sorted(new.items(), key=lambda kv: -(add(kv[1][0], kv[1][1]) + kv[1][3] - 0.5 * kv[1][2][1]))[:width])
    out = [("".join(v[c] for c in pre).strip(), add(b[0], b[1]) + b[3] + tr.finish(b[2])) for pre, b in beams.items()]
    return sorted(out, key=lambda x: -x[1])


PUNCT = {"period": ".", "comma": ",", "colon": ":", "paragraph": ".", "semicolon": ";"}


def tidy(text: str) -> str:
    """Dictation-model conventions back to plain text: {period} -> '.', section headings and doubled punctuation removed."""
    text = re.sub(r"[\[\{]\s*(period|comma|colon|paragraph|semicolon)\s*[\]\}]", lambda m: PUNCT[m.group(1).lower()], text, flags=re.I)
    text = re.sub(r"[\[\]\{\}\"*_]", " ", text)
    text = re.sub(r"\s+([.,:;])", r"\1", text)
    text = re.sub(r"([.,;:])(?:\s*[.,;:])+", r"\1", text)
    text = re.sub(r"(?<=[a-z%\d])\.(?=[A-Z][a-z])", ". ", text)
    return re.sub(r"\s+", " ", text).strip(" ,;")


def decode(logits: np.ndarray, biased: bool = True) -> dict:
    lp = np.asarray(logits, np.float32)
    plain = tidy(greedy(lp))
    if not biased or not plain:
        return {"text": plain, "greedy": plain, "confidence": None}
    nbest = [(tidy(t), sc) for t, sc in beam(lp)]
    text = nbest[0][0]
    prob = np.exp(_log_softmax(lp).max(-1))
    said = lp.argmax(-1) != 0
    return {"text": text, "greedy": plain, "confidence": round(float(prob[said].mean()), 3) if said.any() else None,
            "unsure": unsure_numbers(nbest + [(plain, nbest[0][1] - 1.0)])}


_NUMS = re.compile(r"\d+(?:[.:/]\d+)*")


def unsure_numbers(nbest: list[tuple[str, float]], share: float = 0.05) -> list[dict]:
    """Numbers the recogniser nearly heard differently. A dose or a pulse that could be 15 or 50 must be shown, not chosen quietly."""
    top = _NUMS.findall(nbest[0][0])
    w = np.exp(np.array([s for _, s in nbest]) - nbest[0][1])
    same = lambda x: re.sub(r"[.:](?=\d\d$)", "", x).lstrip("0") or "0"      # 09:40, 9:40 and 940 are one reading
    votes = [dict() for _ in top]
    for (t, _), p in zip(nbest, w / w.sum()):
        n = _NUMS.findall(t)
        if len(n) == len(top):
            for i, x in enumerate(n):
                x = top[i] if same(x) == same(top[i]) else x
                votes[i][x] = votes[i].get(x, 0.0) + float(p)
    return [{"heard": a, "or": sorted((x for x, p in v.items() if x != a and p >= share), key=lambda x: -v[x])}
            for a, v in zip(top, votes) if any(x != a and p >= share for x, p in v.items())]


# ----------------------------------------------------------------------------- laptop runner

def _load():
    global _sess
    with _lock:
        if _sess is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = int(os.environ.get("FIELDSCRIBE_ASR_THREADS", str(max(1, min(4, (os.cpu_count() or 2) - 1)))))
            o.log_severity_level = 3
            _sess = ort.InferenceSession(str(DIR / "model.int8.onnx"), o, providers=["CPUExecutionProvider"])
    return _sess


def run(wav: np.ndarray) -> np.ndarray:
    x = features(pad(wav))[None]
    if x.shape[1] == 0:
        return np.zeros((0, 512), np.float32)
    s = _load()
    logits, n = s.run(None, {"x": x, "mask": np.ones(x.shape[:2], np.int64)})
    return logits[0, :int(n[0])]


def transcribe(wav: np.ndarray, biased: bool = True) -> dict:
    parts = [decode(run(c), biased) for c in chunks(np.asarray(wav, np.float32))]
    conf = [p["confidence"] for p in parts if p["confidence"] is not None]
    return {"text": " ".join(p["text"] for p in parts if p["text"]), "greedy": " ".join(p["greedy"] for p in parts if p["greedy"]),
            "confidence": round(sum(conf) / len(conf), 3) if conf else None}
