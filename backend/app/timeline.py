"""
What happened to this patient, in order, with full dates.

* resolve_at: crews dictate "10:42"; this works out which day that was, so calls that cross midnight sort correctly.
* describe:   one plain sentence for any audit block ("Aspirin 300 mg oral at 10:42; BP 120/80").
* build:      the care timeline. Everything that is signed appears here: drugs, procedures, vitals, history, triage,
              hospital choice, amendments, legal records and handover.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import db

ROUTE = {"PO": "by mouth", "IV": "IV", "IM": "IM", "SL": "under the tongue", "SC": "SC", "IO": "IO", "NEB": "nebulised",
         "INH": "inhaled", "IN": "intranasal", "PR": "rectal", "TOP": "on the skin"}
VITAL = {"hr": "Pulse", "spo2": "SpO2", "bp": "BP", "rr": "Breathing rate", "gcs": "GCS", "glucose": "Glucose", "temp": "Temp",
         "pain": "Pain", "pupils": "Pupils"}
STATUS = {"on_scene": "On scene", "transporting": "Transported", "handed_over": "Handed over", "closed": "Closed"}
STEP = {"call_received": "Call received", "at_scene": "Reached scene", "patient_contact": "Reached patient", "left_scene": "Left scene",
        "at_hospital": "Reached hospital", "handover": "Handover", "last_known_well": "Last known well"}


def local(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso).astimezone() if iso else None


def resolve_at(hhmm: str | None, ref_iso: str | None) -> str | None:
    """Full timestamp for a dictated clock time: the most recent such time not later than the moment it was signed
    (10 minutes of clock drift allowed)."""
    ref = local(ref_iso)
    if ref is None:
        return None
    try:
        h, m = map(int, str(hhmm).split(":"))
        t = ref.replace(hour=h, minute=m, second=0, microsecond=0)
    except (ValueError, TypeError):
        return ref.isoformat(timespec="seconds")
    if t > ref + timedelta(minutes=10):
        t -= timedelta(days=1)
    return t.isoformat(timespec="seconds")


def nearest_at(hhmm: str | None, ref_iso: str | None) -> str | None:
    """Workflow times can fall before or after the incident was opened: take the closest day."""
    ref = local(ref_iso)
    try:
        h, m = map(int, str(hhmm).split(":"))
        base = ref.replace(hour=h, minute=m, second=0, microsecond=0)
    except (ValueError, TypeError, AttributeError):
        return None
    return min((base + timedelta(days=d) for d in (-1, 0, 1)), key=lambda x: abs(x - ref)).isoformat(timespec="seconds")


def dose_text(f: dict) -> str:
    if f.get("rate"):
        return str(f["rate"])
    d = f.get("dose")
    if d in (None, ""):
        return "dose not recorded"
    return f"{d:g} {f.get('unit') or ''}".strip() if isinstance(d, (int, float)) else f"{d} {f.get('unit') or ''}".strip()


def entry_text(kind: str, f: dict, status: str = "confirmed") -> str:
    if kind == "medication":
        s = f"{f.get('drug')} {dose_text(f)} {ROUTE.get(f.get('route'), f.get('route') or '')}".strip()
        if status == "withheld":
            return f"{f.get('drug')} NOT given"
    else:
        s = " ".join(str(x) for x in (f.get("procedure"), f.get("site") and f"({f['site']})", f.get("energy")) if x)
    return s


def _unit(name: str, value) -> str:
    return {"spo2": "%", "glucose": " mg/dL", "gcs": "/15", "pain": "/10", "hr": "/min", "rr": "/min"}.get(name, "")


def vital_text(v: dict) -> str:
    return f"{VITAL.get(v['name'], v['name'])} {v['value']}{_unit(v['name'], v['value'])}"


def describe(event: str, p: dict | None) -> str:
    """What was done, in one line, from the signed payload itself (never from the editable tables)."""
    from .nlp import history as HX
    p = p or {}
    if event == "INCIDENT_OPENED":
        return "Incident opened" + (f" at {p['place']}" if p.get("place") else "") + (f": {p['complaint']}" if p.get("complaint") else "") + f". {p.get('vehicle') or ''}".rstrip(". ")
    if event == "RECORD_SIGNED":
        bits = [entry_text(e["kind"], e.get("fields") or {}, e.get("status")) + (f" at {(e.get('fields') or {}).get('time')}" if (e.get("fields") or {}).get("time") else "")
                for e in p.get("entries", [])]
        if p.get("vitals"):
            bits.append(", ".join(vital_text(v) for v in p["vitals"]))
        hx = HX.summary(p.get("medical_history"))
        if hx:
            bits.append("History: " + hx)
        if p.get("triage"):
            bits.append(f"Triage {p['triage']}")
        return "; ".join(bits) or "Signed a note with no drugs, procedures or vitals"
    if event == "INCIDENT_UPDATED":
        out = []
        if p.get("status"):
            out.append(f"Status changed to {STATUS.get(p['status'], p['status'])}")
        if p.get("triage"):
            out.append(f"Triage set to {p['triage']}" + (f" ({p['triage_reason']})" if p.get("triage_reason") else ""))
        if p.get("destination"):
            out.append(f"Hospital set to {p['destination']}" + (f", {p['eta_min']} min away" if p.get("eta_min") else ""))
        if p.get("complaint"):
            out.append(f"Complaint: {p['complaint']}")
        if p.get("place"):
            out.append(f"Place: {p['place']}")
        out += [f"{STEP.get(k, k)} at {v}" for k, v in (p.get("workflow") or {}).items() if v]
        return "; ".join(out) or "Incident details updated"
    if event == "HANDOVER_ACK":
        return f"Patient handed over to {p.get('received_by') or 'the hospital'}"
    if event == "ENTRY_AMENDED":
        ch = ", ".join(f"{k} {v.get('from')} → {v.get('to')}" for k, v in (p.get("changes") or {}).items())
        return f"Corrected {p.get('name')}: {ch or 'no field changed'}. Reason: {p.get('reason')}"
    if event == "ENTRY_VOIDED":
        return f"Cancelled {p.get('name')} (entered in error). Reason: {p.get('reason')}"
    if event == "HISTORY_NOTED":
        add = HX.summary(p.get("added"))
        rem = ", ".join(p.get("removed") or [])
        return "; ".join(x for x in (add and f"History noted: {add}", rem and f"History removed: {rem} ({p.get('reason')})") if x) or "History updated"
    if event == "PATIENT_UPDATED":
        return "Patient details updated: " + ", ".join(k.replace("_", " ") for k in p)
    if event == "MLC_RECORDED":
        if not p.get("is_mlc"):
            return "Marked as not a medico-legal case"
        return "Medico-legal case: " + ", ".join(x for x in (p.get("category"), p.get("police_station") and f"{p['police_station']} police", "police informed" if p.get("informed") else "police not informed yet") if x)
    if event == "CARE_REFUSED":
        return f"Refused {p.get('what')} care, signed by {p.get('signed_by')}. Risks explained"
    if event == "MCI_DECLARED":
        return f"Mass casualty declared: {p.get('name')}, {p.get('place')}"
    if event == "MCI_TRIAGED":
        return f"Casualty {p.get('tag')} tagged {p.get('triage')}"
    if event == "MCI_CLOSED":
        return "Mass casualty incident closed"
    if event == "VOICE_ENROLLED":
        return f"Voice ID enrolled for {p.get('name') or p.get('user') or 'crew member'}"
    if event == "HUB_EDIT_APPLIED":
        ch = ", ".join(f"{k.replace('_', ' ')} {v.get('from') or 'not set'} → {v.get('to')}" for k, v in (p.get("changes") or {}).items())
        return f"Hospital changed: {ch}" + (". The crew had also changed this; the hospital's value was kept" if p.get("conflict") else "")
    return event.replace("_", " ").capitalize()


KIND = {"INCIDENT_OPENED": "open", "HANDOVER_ACK": "handover", "ENTRY_AMENDED": "correction", "ENTRY_VOIDED": "correction",
        "MLC_RECORDED": "legal", "CARE_REFUSED": "legal", "MCI_TRIAGED": "triage", "HUB_EDIT_APPLIED": "hospital", "PATIENT_UPDATED": "patient"}


def build(inc: dict) -> list[dict]:
    """Oldest first. Each item: at (full timestamp), kind, text, by, block, plus the entry when it can be amended."""
    from .nlp import history as HX
    out = []
    recs = {r["id"]: r for r in inc.get("records", [])}
    blk = lambda rid: (recs.get(rid) or {}).get("ledger_seq")          # noqa: E731
    for e in inc.get("entries", []):
        out.append({"at": e.get("at"), "kind": e["kind"], "text": entry_text(e["kind"], e["payload"], e["status"]), "by": e.get("signer"),
                    "block": blk(e.get("record_id")), "entry": e, "assumed_time": e["payload"].get("time_source") == "capture"})
    groups: dict = {}
    for v in inc.get("vitals", []):
        groups.setdefault((v.get("at"), v.get("record_id")), []).append(v)
    for (at, rid), vs in groups.items():
        out.append({"at": at, "kind": "vitals", "text": ", ".join(vital_text(v) for v in vs), "by": (recs.get(rid) or {}).get("signer"), "block": blk(rid)})
    for k, t in (inc.get("workflow") or {}).items():
        out.append({"at": nearest_at(t, inc["created_at"]), "kind": "step", "text": STEP.get(k, k.replace("_", " ").capitalize()), "by": None, "block": None})
    with_items = {e.get("record_id") for e in inc.get("entries", []) + inc.get("history", [])} | {v.get("record_id") for v in inc.get("vitals", [])}
    for b in db.q("SELECT seq, ts, event_type, payload, signer FROM ledger WHERE incident_id=? ORDER BY seq", (inc["id"],)):
        p = db.jload(b["payload"], {}) or {}
        ev = b["event_type"]
        if ev == "RECORD_SIGNED":
            hx = HX.summary(p.get("medical_history"))
            if p.get("triage"):
                out.append({"at": b["ts"], "kind": "triage", "text": f"Triage set to {p['triage']}", "by": b["signer"], "block": b["seq"]})
            if hx:
                out.append({"at": b["ts"], "kind": "history", "text": "History: " + hx, "by": b["signer"], "block": b["seq"]})
            elif not p.get("triage") and p.get("record_id") not in with_items:      # a note with nothing structured in it still happened
                note = ((recs.get(p.get("record_id")) or {}).get("final_text") or "").strip()
                out.append({"at": b["ts"], "kind": "note", "text": f"Note: {note[:160]}" if note else "Signed note", "by": b["signer"], "block": b["seq"]})
            continue
        if ev == "HISTORY_NOTED":
            out.append({"at": b["ts"], "kind": "history", "text": describe(ev, p), "by": b["signer"], "block": b["seq"]})
            continue
        if ev == "INCIDENT_UPDATED":
            p = {k: v for k, v in p.items() if k != "workflow"}
            if not any(p.get(k) for k in ("status", "triage", "destination", "complaint", "place")):
                continue
        kind = KIND.get(ev) or ("triage" if p.get("triage") else "hospital" if p.get("destination") else "status")
        out.append({"at": b["ts"], "kind": kind, "text": describe(ev, p), "by": b["signer"], "block": b["seq"]})
    out.sort(key=lambda x: (local(x["at"]).timestamp() if x["at"] else 0, x["block"] or 0))
    return out
