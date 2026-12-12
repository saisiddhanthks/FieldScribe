"""
Copilot query planner: turns one long, mixed message from the roadside into a list of small, ordered jobs.

    "62M chest pain, known diabetic on metformin, took ecosprin at home. gave sorbitrate 5 mg SL at 10:40,
     bp 150/90. can I give aspirin 300? what's the nearest cath lab? and when do I recheck vitals?"

becomes: note history -> log the care that WAS done (never the questions) -> check aspirin for this patient
(duplicate with the dose taken at home) -> pick a PCI hospital -> vitals recheck timer -> chest-pain protocol.

Every job maps to a deterministic tool, so a small local model (or no model at all) can answer complex
questions correctly; a larger model gets the same breakdown as a hint.
"""
from __future__ import annotations

import re

from ..nlp import lexicon as L

_Q_START = re.compile(r"^\s*(?:what|which|how|when|where|why|who|should|shall|can|could|may|is|are|do|does|did|has|have|will|any|tell|show|list|"
                      r"give me|summar|remind|check|kya|kitna|kab|kahan|yaavaga|elli|enu)\b")
_Q_ANY = re.compile(r"\b(?:should i|should we|can i|can we|shall i|is it (?:ok|safe|fine)|safe to|ok to|okay to|how much|what dose|dose of|"
                    r"max(?:imum)? dose|how long|when (?:was|did|do|should|to)|what (?:did|have|was|is|are|else)|which|where (?:should|to|do)|"
                    r"any (?:allerg|history)|is (?:he|she|the patient) on|do i need|next step|what next)\b")
_DONE = re.compile(r"\b(?:gave|given|give[n]? him|administered|applied|started|inserted|put on|done|did|placed|secured|attached|"
                   r"diya|de diya|lagaya|lagayi|chadhaya|kiya|kottiddini|kottidini|haakiddini)\b")
_VITAL = re.compile(r"\b(?:bp|pulse|hr|spo2|sats?|grbs|cbg|gcs|rr|resp(?:iratory)? rate|temp)\b\s*[:=]?\s*\d")
_HX_WORDS = re.compile(r"\b(?:known case|k/?c/?o|h/?o|history of|past history|diabetic|hypertensive|asthmatic|epileptic|is on|patient on|"
                       r"takes|taking|took|regular medic|home medic|on (?:metformin|insulin|warfarin|aspirin|ecosprin|clopidogrel|amlodipine|"
                       r"telma|thyronorm|levipil|eptoin|lasix|viagra|sildenafil)|not (?:a )?known|no h/o|denies)\b")

_DRUG_ALIASES = sorted(((a, c) for c, m in L.DRUGS.items() for a in m["aliases"] if len(a) >= 3), key=lambda x: -len(x[0]))


def drugs_in(text: str) -> list[str]:
    t = text.lower()
    out = []
    for a, c in _DRUG_ALIASES:
        if re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", t) and c not in out:
            out.append(c)
    return out


def split(text: str) -> list[str]:
    """Sentences and questions; '?' always ends a part, ' and ' starts a new part only before a question word."""
    t = re.sub(r"\s+", " ", text.strip())
    parts = re.split(r"(?<=[?.!;])\s+|\n+", t)
    out = []
    for p in parts:
        # "gave aspirin 300 and what about morphine" -> two parts
        sub = re.split(r",?\s+(?:and|also|plus|aur|mattu)\s+(?=(?:what|which|how|when|where|should|can|is|do|any)\b)", p)
        out += [s.strip(" ,") for s in sub if s.strip(" ,")]
    return out


def is_question(p: str) -> bool:
    return p.rstrip().endswith("?") or bool(_Q_START.match(p.lower())) or bool(_Q_ANY.search(p.lower()))


def care_only(text: str) -> str:
    """The parts of a message that report care done or vitals measured. Questions and plans are removed so they
    can never be logged ('can I give morphine 5 mg?' is not morphine given)."""
    keep = []
    for p in split(text):
        if is_question(p):
            continue
        if re.search(r"\b(?:will give|going to give|planning|plan to|about to|need to give|to be given|consider|suggest)\b", p.lower()):
            continue
        keep.append(p)
    return ". ".join(keep)


def plan(text: str, has_incident: bool) -> list[dict]:
    parts = split(text)
    jobs: list[dict] = []
    t = text.lower()
    statements = [p for p in parts if not is_question(p)]
    questions = [p for p in parts if is_question(p)]
    care_text = care_only(text)
    if re.search(r"\b(?:verify|audit|tamper|ledger|chain)\b", t):
        jobs.append({"job": "audit"})
    if any(_HX_WORDS.search(s.lower()) for s in statements):
        jobs.append({"job": "history", "text": ". ".join(s for s in statements if _HX_WORDS.search(s.lower()))})
    if care_text and (_DONE.search(care_text.lower()) or _VITAL.search(care_text.lower())):
        jobs.append({"job": "log", "text": care_text})
    for q in questions:
        ql = q.lower()
        ds = drugs_in(q)
        if re.search(r"\b(?:handover|atmist|hand over|summary for (?:the )?ed)\b", ql):
            jobs.append({"job": "handover", "q": q})
        elif re.search(r"\b(?:hospital|take (?:him|her|the patient|them)|destination|cath ?lab|pci|stroke unit|trauma (?:centre|center)|"
                       r"burns? unit|neuro ?surg|where (?:should|to|do) we)\b", ql):
            jobs.append({"job": "hospital", "q": q})
        elif re.search(r"\b(?:due|repeat|recheck|re-check|next dose|reassess|timer|how often)\b", ql) and not ds:
            jobs.append({"job": "timers", "q": q})
        elif ds and re.search(r"\b(?:can|should|shall|safe|ok|okay|dose|how much|max|give|allowed|contraindicat|interact)\b", ql) \
                and not re.search(r"\b(?:when (?:was|did)|did we|have we|was .* given)\b", ql):
            for d in ds:
                m = re.search(r"(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|units)?", ql)
                jobs.append({"job": "med_check", "drug": d, "dose": float(m.group(1)) if m else None, "unit": (m.group(2) if m else None), "q": q})
        elif re.search(r"\b(?:allerg)", ql):
            jobs.append({"job": "allergies", "q": q})
        elif re.search(r"\b(?:history|past|comorbid|background|regular (?:med|medicine)|home (?:med|medicine)|is (?:he|she|the patient) on|takes?)\b", ql):
            jobs.append({"job": "history_q", "q": q})
        elif re.search(r"\b(?:trend|vitals?|bp|pulse|spo2|sats?|gcs|grbs|sugar|better|worse|improv)\b", ql):
            jobs.append({"job": "vitals", "q": q, "names": [n for n in ("bp", "hr", "spo2", "gcs", "glucose", "rr", "pain") if
                                                            re.search({"hr": r"\b(?:pulse|hr|heart rate)\b", "glucose": r"\b(?:grbs|sugar|glucose|cbg)\b",
                                                                       "spo2": r"\b(?:spo2|sats?|saturation|oxygen level)\b"}.get(n, r"\b" + n + r"\b"), ql)]})
        elif re.search(r"\b(?:given|gave|give[n]?|administered|done|logged|record(?:ed)?|so far|status|summar)\b", ql) or ds:
            jobs.append({"job": "record", "q": q, "drugs": ds})
        elif re.search(r"\b(?:what (?:next|else|now)|next step|what should i do|how (?:do|should) i (?:manage|treat)|manage|treat)\b", ql):
            jobs.append({"job": "protocol", "q": q})
        else:
            jobs.append({"job": "protocol", "q": q})
    return jobs


def hint(text: str, has_incident: bool) -> str:
    """Short breakdown for an LLM: what to do, in which order."""
    jobs = plan(text, has_incident)
    if len(jobs) <= 1:
        return ""
    names = {"history": "note the medical history (log_care records it)", "log": "log only the care already done (log_care)",
             "med_check": "check_medication for {drug}", "hospital": "choose_hospital", "timers": "care_timers",
             "vitals": "get_incident vitals", "record": "get_incident care", "allergies": "get_incident allergies",
             "history_q": "get_incident medical history", "handover": "draft_handover", "audit": "verify_audit_chain",
             "protocol": "find_protocols"}
    steps = [names[j["job"]].format(**j) for j in jobs]
    return "[This message has several parts. Answer every part, in this order: " + "; ".join(f"{i}) {s}" for i, s in enumerate(steps, 1)) + "]"
