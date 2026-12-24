"""
How serious is this patient? Turns the recorded vitals and complaint into a triage colour with its reasons.

Two parts, both shown to the crew:
  * NEWS2 (Royal College of Physicians, 2017) for patients aged 16 and over who are not pregnant.
    Aggregate 7 or more = RED, 5-6 or any single score of 3 = YELLOW, otherwise GREEN.
  * Red flags that need no arithmetic (no pulse, SpO2 below 85, GCS 8 or less, systolic below 90, suspected stroke...).
Children and pregnant patients get red flags only: NEWS2 is not valid for them, and the result says so.

This is a suggestion. The crew's own tag always stands; if the numbers look worse than the tag, the app says so.
The red-flag cut-offs are listed in RED_FLAGS / YELLOW_FLAGS so a doctor can review them (docs/doctor-review.md).
"""
from __future__ import annotations

RANK = {"BLACK": 4, "RED": 3, "YELLOW": 2, "GREEN": 1}
MEANING = {
    "RED": {"title": "Critical", "action": "Life at risk now. Treat and move immediately."},
    "YELLOW": {"title": "Serious", "action": "Could get worse. Needs hospital care soon."},
    "GREEN": {"title": "Stable", "action": "No danger signs recorded. Keep watching."},
    "BLACK": {"title": "Expectant / dead", "action": "Not breathing after the airway is opened."},
}

RED_COMPLAINTS = {
    "cardiac arrest": "Cardiac arrest", "stroke": "Suspected stroke: time-critical", "anaphylaxis": "Anaphylaxis",
}
YELLOW_COMPLAINTS = {
    "chest pain": "Chest pain: possible heart attack until an ECG says otherwise", "seizure": "Seizure",
    "poison": "Poisoning or overdose", "burn": "Burns", "road traffic": "Road traffic accident",
}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def latest(vitals: list[dict]) -> dict:
    """Newest reading of each vital. The list is already in time order."""
    out = {}
    for v in vitals:
        out[v["name"]] = v["value"]
    return out


def news2(v: dict, on_oxygen: bool) -> dict | None:
    """Aggregate over whatever was recorded. `missing` says which parts were not, so a low total is never oversold."""
    parts, missing = {}, []
    rr, spo2, hr, gcs, temp = (_num(v.get(k)) for k in ("rr", "spo2", "hr", "gcs", "temp"))
    sbp = _num(str(v.get("bp")).split("/")[0]) if v.get("bp") else None

    def band(name, x, bands):
        if x is None:
            missing.append(name)
            return
        parts[name] = next(s for limit, s in bands if x <= limit)
    inf = float("inf")
    band("Breathing rate", rr, [(8, 3), (11, 1), (20, 0), (24, 2), (inf, 3)])
    band("SpO2", spo2, [(91, 3), (93, 2), (95, 1), (inf, 0)])
    band("Systolic BP", sbp, [(90, 3), (100, 2), (110, 1), (219, 0), (inf, 3)])
    band("Pulse", hr, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (inf, 3)])
    if gcs is None:
        missing.append("Consciousness")
    else:
        parts["Consciousness"] = 0 if gcs >= 15 else 3
    if temp is None:
        missing.append("Temperature")
    else:
        c = (temp - 32) * 5 / 9 if temp > 50 else temp
        band("Temperature", c, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1), (inf, 2)])
    if not parts:
        return None
    if on_oxygen:
        parts["On oxygen"] = 2
    return {"score": sum(parts.values()), "parts": parts, "missing": missing, "single3": [k for k, s in parts.items() if s == 3]}


def assess(inc: dict) -> dict:
    """{suggested, reasons[], news2, current, source, worse, meaning}. `suggested` is None when nothing was recorded."""
    pat = inc.get("patient") or {}
    v = latest(inc.get("vitals") or [])
    ents = inc.get("entries") or []
    given = {e["name"] for e in ents if e.get("status") not in ("withheld", "voided", "superseded")}
    age = _num(pat.get("age"))
    pregnant = any(c["name"] == "Pregnancy" for c in (pat.get("history") or {}).get("conditions", []))
    text = " ".join([inc.get("complaint") or ""] + (pat.get("chief_complaints") or [])).lower()
    red, yellow = [], []
    spo2, hr, gcs, rr, glu = (_num(v.get(k)) for k in ("spo2", "hr", "gcs", "rr", "glucose"))
    sbp = _num(str(v.get("bp")).split("/")[0]) if v.get("bp") else None
    adult = age is None or age >= 16
    if "Cardiopulmonary resuscitation" in given:
        red.append("CPR was needed")
    if gcs is not None and gcs <= 8:
        red.append(f"GCS {gcs:g}: cannot protect the airway")
    elif gcs is not None and gcs < 15:
        yellow.append(f"GCS {gcs:g}: not fully alert")
    if spo2 is not None and spo2 < 85:
        red.append(f"SpO2 {spo2:g}%: severe low oxygen")
    elif spo2 is not None and spo2 < 92:
        yellow.append(f"SpO2 {spo2:g}%: low oxygen")
    if sbp is not None and adult and sbp < 90:
        red.append(f"Systolic BP {sbp:g}: shock")
    if glu is not None and glu < 54:
        (red if gcs is not None and gcs < 15 else yellow).append(f"Glucose {glu:g} mg/dL: dangerously low")
    for k, why in RED_COMPLAINTS.items():
        if k in text:
            red.append(why)
    for k, why in YELLOW_COMPLAINTS.items():
        if k in text:
            yellow.append(why)
    score = None
    if adult and not pregnant:
        score = news2(v, "Oxygen" in given)
        if score and score["score"] >= 7:
            red.append(f"NEWS2 score {score['score']}: high risk")
        elif score and score["score"] >= 5:
            yellow.append(f"NEWS2 score {score['score']}: medium risk")
        elif score and score["single3"]:
            yellow.append("One vital sign is far out of range: " + ", ".join(score["single3"]))
    note = None
    if not adult:
        note = "Child: adult scoring does not apply. Danger signs only; use your paediatric protocol."
    elif pregnant:
        note = "Pregnant: NEWS2 does not apply. Danger signs only."
    core = [n for n, x in (("pulse", hr), ("BP", sbp), ("SpO2", spo2), ("breathing rate", rr), ("GCS", gcs)) if x is None]
    if red:
        sug = "RED"
    elif yellow:
        sug = "YELLOW"
    elif len(core) <= 2 and (hr is not None or sbp is not None or spo2 is not None):
        sug = "GREEN"          # never call someone stable from one or two numbers
    else:
        sug = None
    current = (inc.get("triage") or "").upper() or None
    source = inc.get("triage_source") or ("crew" if current else None)
    shown = current or sug
    return {
        "suggested": sug, "reasons": red + yellow if red else yellow or (["Recorded vital signs are in the safe range"] if sug == "GREEN" else []),
        "news2": score, "note": note, "not_recorded": core, "current": current, "source": source, "shown": shown,
        "closed": inc.get("status") in ("handed_over", "closed"),
        "suggested_meaning": MEANING.get(sug or ""),
        "worse": bool(sug and current and RANK[sug] > RANK.get(current, 0)),
        "meaning": MEANING.get(shown or "", {"title": "Not assessed yet", "action": "Record pulse, BP, SpO2, breathing rate and GCS."}),
    }
