"""
Tokeniser between voice recognition and entity extraction.

A recogniser returns words, not facts: "one forty over ninety", "at 1042", "S P O two", "10 units I am", "dye's up and 5 mg".
Up to v3 those strings went to the extractor as they were, so doses were silently lost and "one forty" became 41.
This step runs on every transcript (and on typed text), in four passes:

  1. repair()  spelled-out letters, spoken numbers, clock times, units and routes become one standard form
  2. slots()   every dose that no known drug claims is compared, by sound, with the whole formulary
  3. an unexplained dose is never dropped: it is returned as an unrecognised medicine for the crew to name
  4. tokens()  the labelled tokens shown on the Capture screen, so the crew can see what each word was taken as

Each change is listed with its reason. Nothing guessed by sound can be signed without the crew confirming it.
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import lexicon as L

try:
    from rapidfuzz.distance import Levenshtein
    _ratio = Levenshtein.normalized_similarity
except Exception:  # pragma: no cover
    import difflib
    _ratio = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()

# ------------------------------------------------------------------ spoken numbers

UNITS_ = {w: i for i, w in enumerate("zero one two three four five six seven eight nine".split())}
TEENS = {w: i + 10 for i, w in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
TENS["fourty"] = 40
OH = {"oh", "o", "zero"}
NUMW = set(UNITS_) | set(TEENS) | set(TENS) | {"hundred", "thousand", "point"}
_NUM_ALT = "|".join(sorted(NUMW, key=len, reverse=True))
NUM_RUN = re.compile(rf"\b(?:{_NUM_ALT})(?:[\s-]+(?:and\s+(?=(?:{_NUM_ALT})\b))?(?:{_NUM_ALT}|oh|o)\b)*", re.I)


def _small(ws: list[str], i: int) -> tuple[int | None, int]:
    """A number below 100 starting at ws[i]: (value, next index)."""
    if i >= len(ws):
        return None, i
    w = ws[i]
    if w in TEENS:
        return TEENS[w], i + 1
    if w in TENS:
        if i + 1 < len(ws) and ws[i + 1] in UNITS_ and ws[i + 1] != "zero":
            return TENS[w] + UNITS_[ws[i + 1]], i + 2
        return TENS[w], i + 1
    if w in UNITS_:
        return UNITS_[w], i + 1
    return None, i


def clock(ws: list[str]) -> str | None:
    """["ten","forty","two"] -> 10:42 · ["eleven","oh","two"] -> 11:02 · ["fourteen","hundred"] -> 14:00. None if it isn't a time."""
    ws = [w for w in ws if w != "and"]
    opts = []
    for take in (1, 2):                                   # the hour is one word ("ten") or two ("twenty two")
        h, i = _small(ws[:take], 0)
        if h is None or i != take or h > 23:
            continue
        rest = ws[i:]
        if rest == ["hundred"]:
            opts.append((h, 0))
        elif len(rest) == 2 and rest[0] in OH and rest[1] in UNITS_:
            opts.append((h, UNITS_[rest[1]]))
        elif rest:
            m, j = _small(rest, 0)
            if m is not None and j == len(rest) and 10 <= m <= 59:
                opts.append((h, m))
    return f"{opts[-1][0]:02d}:{opts[-1][1]:02d}" if opts else None


def number(ws: list[str]) -> list[str] | None:
    """Words -> one or more numbers, the way clinicians say them. "one forty" is 140, "ninety six" 96, "one oh five" 105."""
    ws = [w for w in ws if w != "and"]
    if "point" in ws:
        k = ws.index("point")
        head = number(ws[:k]) if k else ["0"]
        digs = [w for w in ws[k + 1:]]
        if not digs or head is None or len(head) != 1:
            return None
        if all(w in UNITS_ or w in OH for w in digs):
            return [head[0] + "." + "".join(str(UNITS_.get(w, 0)) for w in digs)]
        v, j = _small(digs, 0)
        return [head[0] + "." + str(v)] if v is not None and j == len(digs) else None
    out, i = [], 0
    while i < len(ws):
        v, j = _small(ws, i)
        if v is None:
            if ws[i] == "hundred":
                v, j = 1, i
            else:
                return None
        if j < len(ws) and ws[j] in ("hundred", "thousand"):
            total, big = 0, False
            while j < len(ws) and ws[j] in ("hundred", "thousand"):
                v, big = v * (100 if ws[j] == "hundred" else 1000), big or ws[j] == "thousand"
                j += 1
            total += v
            w, k = _small(ws, j)
            if w and big and k < len(ws) and ws[k] == "hundred":            # one thousand five hundred (and fifty)
                total, j = total + w * 100, k + 1
                w, k = _small(ws, j)
            if w and not (k < len(ws) and ws[k] in ("hundred", "thousand")):
                total, j = total + w, k
            out.append(str(total))
            i = j
            continue
        if 1 <= v <= 9 and j == i + 1 and j < len(ws):                     # "one forty", "one twelve", "one oh five", "one one two"
            if ws[j] in OH and j + 1 < len(ws) and ws[j + 1] in UNITS_:
                out.append(f"{v}0{UNITS_[ws[j + 1]]}")
                i = j + 2
                continue
            w, k = _small(ws, j)
            if w is not None and w >= 10:
                out.append(str(v * 100 + w))
                i = k
                continue
            if w is not None:                                              # digits read one by one: "nine four" -> 94
                run = [v]
                while j < len(ws) and ws[j] in UNITS_:
                    run.append(UNITS_[ws[j]])
                    j += 1
                out.append("".join(map(str, run)))
                i = j
                continue
        out.append(str(v))
        i = j
    return out


# ------------------------------------------------------------------ 1. repair

_U = r"(?:mg|mcg|ug|g|gm|gram|grams|ml|milligrams?|micrograms?|millilit(?:re|er)s?|units?|amp|puffs?|cc)"
_SPELL = [(r"\bs\.?\s*p\.?\s*o\.?\s*(?:2|two|to|too)\b", "spo2"), (r"\bg\.?\s*c\.?\s*s\b\.?", "gcs"), (r"\bg\.?\s*r\.?\s*b\.?\s*s\b\.?", "grbs"),
          (r"\bc\.?\s*b\.?\s*g\b\.?", "cbg"), (r"\be\.?\s*c\.?\s*g\b\.?", "ecg"), (r"\bb\.?\s*p\b\.?", "bp"), (r"\br\.\s*l\b\.?|\br l\b", "rl"),
          (r"\bn\.\s*s\b\.?|\bn s\b", "ns"), (r"\bn\.?\s+t\.?\s+g\b\.?", "ntg"), (r"\bt\.?\s+x\.?\s+a\b\.?", "txa"), (r"\bm\.?\s+l\b\.?", "ml"),
          (r"\bm\.?\s+g\b\.?", "mg"), (r"\bm\.?\s*c\.?\s*g\b\.?", "mcg"), (r"\bc\.?\s*p\.?\s*r\b\.?", "cpr"), (r"\br\.?\s+t\.?\s+a\b\.?", "rta"),
          (r"\bi\.?\s*v\b\.?", "iv"), (r"\bi\.\s*m\b\.?", "im"), (r"\bi m\b", "im"), (r"\bi\.\s*o\b\.?", "io")]
_AMP = re.compile(r"\b(?:amp(?:o|ou|u)?l(?:e|es|s)?|amps?|ample|ampele|ampules?)\b")


def repair(text: str) -> tuple[str, list[dict]]:
    t = " " + text.lower().replace("’", "'") + " "
    fixes: list[dict] = []

    def sub(rx, rep, why, flags=0):
        nonlocal t

        def go(m):
            new = rep(m) if callable(rep) else m.expand(rep)
            if new is None:
                return m.group(0)
            a, b = " ".join(m.group(0).split()), " ".join(new.split())
            if a != b:
                fixes.append({"from": a, "to": b, "why": why})
            return new
        t = re.sub(rx, go, t, flags=flags)

    for rx, to in _SPELL:
        sub(rx, to, "letters joined")
    sub(r"\b(\d+(?:\.\d+)?)\s*(?:l|lit(?:re|er)s?)\s*(?:/|per|a)\s*(?:min(?:ute)?s?)\b", r"\1 l/min", "unit")
    sub(_AMP.pattern, "amp", "unit")
    # numbers in words. A time needs a time word before it or "hours" after it, or a route/verb just before.

    def num(m):
        ws = re.findall(r"[a-z]+", m.group(0).lower())
        before, after = t[:m.start()].rstrip(), t[m.end():].lstrip()
        core = [w for w in ws if w != "and"]
        cued = re.search(r"(?:\bat|@|\btime|\baround|\babout|\bby)$", before) or re.match(r"(?:hours|hrs|hour|am|pm|o'?clock|baje)\b", after)
        if cued and len(core) >= 2 and not re.match(_U + r"\b|percent|%|over\b|by\b|/", after):
            c = clock(core)
            if c:
                return c
        if core and core[-1] in ("o",):                                    # a trailing stray "o" is not a digit
            return None
        v = number(core)
        if v is None:
            return None
        return " ".join(v)
    sub(NUM_RUN.pattern, num, "number", re.I)
    sub(r"\b(\d+)\s+point\s+(\d+)\b", r"\1.\2", "number")
    sub(r"(?<![\d.:])(\d+)\s*(?:and a half)\b", r"\1.5", "number")
    # written clock forms after a time word: 1042, 10.42, 14/11, 815, "13 or 5"
    AT = r"(\b(?:at|around|time|@)\s+)"
    hm = lambda h, m: f"{int(h):02d}:{int(m):02d}" if int(h) < 24 and int(m) < 60 else None
    tail = r"(?!\s*(?:" + _U + r"|percent|%|over|by|/|l/min|j|joules)\b)(?![\d.:/]*\d)"
    sub(AT + r"(\d{1,2})[.:/h ](\d{2})" + tail, lambda m: (hm(m[2], m[3]) and m[1] + hm(m[2], m[3])), "time")
    sub(AT + r"(\d{1,2}?)(\d{2})" + tail, lambda m: (hm(m[2], m[3]) and m[1] + hm(m[2], m[3])), "time")
    sub(AT + r"(\d{1,2})\s*(?:or|oh|o)\s*(\d)\b", lambda m: (hm(m[2], m[3]) and m[1] + hm(m[2], m[3])), "time")
    sub(r"(\b(?:iv|im|sc|io|intramuscular|intravenous|intranasal|sublingual|oral|orally|chewed|given)\s+)([01]\d|2[0-3])([0-5]\d)" + tail,
        lambda m: f"{m[1]}at {m[2]}:{m[3]}", "time")
    sub(r"(\b(?:iv|im|sc|io|intramuscular|intravenous|intranasal|sublingual|oral|orally)\s+)([1-9])([0-5]\d)(?=\s*(?:[.,;]|$))", r"\1at \2:\3", "time")
    # routes that sound like small words, only straight after a dose
    D = r"((?<![\d:])\d+(?:\.\d+)?\s*" + _U + r"\s+)"
    sub(r"(\d\s*(?:mg|ml|mcg|g))(iv|im)\b", r"\1 \2", "route")
    sub(r"(\d\s*ml)v\b", r"\1 iv", "route")
    sub(D + r"i am\b", r"\1im", "route")
    sub(D + r"(?:i've|i have)\b", r"\1iv", "route")
    sub(D + r"via\s+(?=\d{1,2}:\d{2})", r"\1iv at ", "route")
    sub(D + r"(?:every|avi|ivy|ivi|ivia|av|of e|of v|of ivy|avail)(?=\s*(?:[.,;]|$|at\b|slowly|given|stat|started))", r"\1iv", "route")
    # vitals the recogniser spells oddly
    sub(r"\bs\s?p\s?d?\s?[o0]?\s?[.-]?\s?[o0]?2\s?(\d{2}|100)\b(?!\s*" + _U + ")", lambda m: f"spo2 {m[1]}" if int(m[1]) >= 50 else None, "vital")
    sub(r"\bspeed\s*(?:o|0|oh|odd)?\s*(?:to|2|two|-)?\s*(\d{2}|100)\s*(?:%|percent)", r"spo2 \1 percent", "vital")
    if re.search(r"\b(?:bp|blood pressure|spo2|respiratory rate|gcs)\b", t):
        sub(r"(?:^|(?<=[\s,.]))(?:plus|pulls|pals|\+)\s?(\d{2,3})\b(?!\s*" + _U + ")", r"pulse \1", "vital")
    sub(r"\b((?:pulse|hr|heart rate|bp|blood pressure|sugar|grbs|now)\s+)1\s+(\d{2})\b", r"\g<1>1\2", "number")
    sub(r"\b(gcs\s*)a\s?8\b", r"\g<1>8", "vital")
    return " ".join(t.split()), fixes


# ------------------------------------------------------------------ 2. medicines by sound

def sound(w: str) -> str:
    """A coarse key: letters that a recogniser mixes up share a symbol, vowels weigh little."""
    w = re.sub(r"[^a-z]", "", w.lower())
    for a, b in (("ph", "f"), ("sch", "sk"), ("ch", "k"), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("th", "t"), ("gh", "g"), ("wh", "w"), ("tion", "sn"), ("sh", "s")):
        w = w.replace(a, b)
    w = re.sub(r"c(?=[eiy])", "s", w)
    w = w.translate(str.maketrans({"c": "k", "q": "k", "z": "s", "j": "g", "v": "f", "w": "f", "b": "p", "d": "t", "y": "i"}))
    w = w[:1] + w[1:].replace("h", "")
    w = re.sub(r"[aeiou]+", "a", w)
    return re.sub(r"(.)\1+", r"\1", w)


@lru_cache(1)
def _forms() -> list[tuple[str, str, str, str]]:
    out = []
    for canon, d in L.DRUGS.items():
        for a in d["aliases"]:
            s = re.sub(r"[^a-z]", "", a)
            if len(s) >= 5 and a not in L.AMBIGUOUS:
                out.append((canon, a, s, sound(s)))
    return out


def plausible(canon: str, dose: float | None, unit: str | None) -> float:
    """1.0: this drug is given in this dose. 0: never. Used as evidence, because a dose is usually heard better than a name."""
    d = L.DRUGS[canon]
    if dose is None:
        return 0.5
    scale = {"mcg": 0.001, "mg": 1.0, "g": 1000.0}
    lo, hi = d.get("range") or (0, 0)
    u = d["default_unit"]
    if unit in scale and u in scale:
        x, lo, hi = dose * scale[unit], lo * scale[u], hi * scale[u]
    elif unit == u:
        x = dose
    elif unit in ("amp", "tab", None):
        return 0.5
    else:
        return 0.0
    return 1.0 if lo <= x <= hi else 0.55 if lo / 2 <= x <= hi * 2 else 0.1


FILL = {"on", "in", "of", "at", "the", "a", "an", "and", "to", "is", "it", "as", "or", "for", "with", "then", "was", "we", "i", "injection", "inj",
        "tablet", "tab", "syrup", "one", "dose"}
VERBS = {"gave", "given", "give", "started", "start", "administered", "pushed", "infused", "repeat", "repeated", "another", "after", "patient", "her", "him",
         "applied", "done", "now", "stat", "slowly", "orally", "oral", "iv", "im", "chewed", "nebulised", "nebulized", "sublingual", "intramuscular", "intranasal",
         "kate", "gade", "gid", "gated", "ated", "strted"}
NOT_DRUG = set("""output urine loss blood vomited vomit weight fluid fluids water secretions suctioned removed joules shock approximately
    around nearly bag bottle volume total remaining more extra infusion energy pain gcs pulse rate sugar bp spo2 temperature age aged years year old
    minutes minute hours hour allergic allergy""".split())


def by_sound(words: list[str], dose: float | None, unit: str | None) -> list[tuple[float, str, str, int]]:
    """Formulary entries that sound like the last 1-3 words: [(score, canonical, alias, words used)], best first."""
    best: dict[str, tuple] = {}
    for n in (1, 2, 3):
        if n > len(words):
            break
        w = words[-n:]
        s = re.sub(r"[^a-z]", "", "".join(w))
        if len(s) < 4:
            continue
        k = sound(s)
        for canon, alias, a, ka in _forms():
            if abs(len(a) - len(s)) > 5:
                continue
            sc = 0.5 * _ratio(k, ka) + 0.5 * _ratio(s, a)
            if len(ka) <= 3:
                sc -= 0.08
            p = plausible(canon, dose, unit)
            sc = sc * (0.80 + 0.20 * p) - (0.12 if p == 0 else 0) - 0.02 * (n - 1)
            if canon not in best or sc > best[canon][0]:
                best[canon] = (round(sc, 3), canon, alias, n)
    return sorted(best.values(), key=lambda x: -x[0])


ACCEPT, MARGIN = 0.56, 0.05


def slots(t: str, claimed: list[tuple[int, int]], dose_rx, unit_of) -> list[dict]:
    """Doses that no recognised drug explains. Returns drug mentions for the extractor (method 'sound' or 'unknown')."""
    out = []
    for m in dose_rx.finditer(t):
        a = t[:m.start()]
        cut = max([0] + [x.end() for x in re.finditer(r"[.;:](?=\s|$)|,|\bthen\b(?!\s+to\b)", a)] + [e for s, e in claimed if e <= m.start()])
        if any(s < m.end() and m.start() < e for s, e in claimed):
            continue
        seg = a[cut:]
        # another dose in the same phrase means the words before it are already used
        prev = [x.end() for x in dose_rx.finditer(seg)]
        if prev:
            cut += prev[-1]
            seg = a[cut:]
        toks = [(x.group(0), cut + x.start(), cut + x.end()) for x in re.finditer(r"[a-z][a-z'\-]*", seg)]
        words = [w for w, _, _ in toks]
        if not words or any(w in NOT_DRUG for w in words[-3:]):
            continue
        dose, unit = float(m.group(1)), unit_of[m.group(2)]
        if unit in ("L", "L/min"):
            continue
        cands = by_sound(words, dose, unit)
        trimmed = [i for i, w in enumerate(words) if w not in FILL]
        if trimmed and trimmed[-1] < len(words) - 1:                       # "dye's up and 5 mg": also try without the filler
            alt = by_sound(words[:trimmed[-1] + 1], dose, unit)
            pad = len(words) - 1 - trimmed[-1]
            cands = sorted(cands + [(s, c, al, n + pad) for s, c, al, n in alt], key=lambda x: -x[0])
        seen, uniq = set(), []
        for c in cands:
            if c[1] not in seen:
                seen.add(c[1])
                uniq.append(c)
        top = uniq[0] if uniq else None
        clear = top and top[0] >= ACCEPT and (len(uniq) < 2 or top[0] - uniq[1][0] >= MARGIN)
        if clear:
            st = toks[-top[3]]
            out.append({"canon": top[1], "alias": t[st[1]:toks[-1][2]], "start": st[1], "end": toks[-1][2], "method": "sound", "score": round(top[0] * 100),
                        "matched": top[2], "options": [c[1] for c in uniq[:3]]})
            continue
        real = [(w, s, e) for w, s, e in toks if w not in FILL and w not in VERBS]
        if not real:
            continue
        name = real[-2:] if len(real) > 1 and real[-1][1] - real[-2][2] <= 1 else real[-1:]
        out.append({"canon": t[name[0][1]:name[-1][2]].title(), "alias": t[name[0][1]:name[-1][2]], "start": name[0][1], "end": name[-1][2], "method": "unknown",
                    "score": 0, "options": [c[1] for c in uniq[:3] if c[0] >= 0.42]})
    return out


# ------------------------------------------------------------------ 4. what the crew sees

def tokens(t: str, entities: list[dict], vitals: list[dict], rx: dict) -> list[dict]:
    """Every word of the cleaned transcript with the label it was given."""
    marks = [(e["start"], e["end"], "DRUG" if e["kind"] == "medication" else "CARE") for e in entities] + [(v["start"], v["end"], "VITAL") for v in vitals]
    toks = []
    i = 0
    pats = [("TIME", rx["time"]), ("DOSE", rx["dose"]), ("ROUTE", rx["route"]), ("NEG", rx["neg"])]
    while i < len(t):
        if t[i].isspace():
            i += 1
            continue
        hit = next(((e, l) for s, e, l in marks if s == i), None)
        if not hit:
            nxt = min([s for s, _, _ in marks if s > i] + [len(t)])
            for lab, r in pats:
                m = r.match(t, i, nxt)
                if m and m.end() > i:
                    hit = (m.end(), lab)
                    break
        if not hit:
            m = re.compile(r"[a-z]+(?:'[a-z]+)?|\d+(?:[.:/]\d+)*|\S", re.I).match(t, i)
            hit = (m.end(), "NUM" if m.group(0)[0].isdigit() else "WORD")
        text = t[i:hit[0]].strip()
        if re.search(r"\w", text):
            toks.append({"t": text, "l": hit[1]})
        i = max(hit[0], i + 1)
    return toks
