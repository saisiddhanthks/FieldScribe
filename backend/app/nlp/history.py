"""
Medical history from dictation: past conditions, regular (home) medications, medicines the patient took before
the ambulance arrived, past procedures, pregnancy and social history, plus pertinent negatives
("not diabetic", "no history of asthma").

Why it matters on the road:
* A home medicine must never be logged as care the crew gave ("on metformin 500 mg twice daily" is history,
  not a dose given), so these mentions are taken out of the treatment list.
* History changes what is safe: nitrates after sildenafil, a beta-blocker in an asthmatic, aspirin the patient
  already took at home, a head injury on an anticoagulant, a fluid bolus in heart failure. The safety review
  uses it, and the ED sees it before the patient arrives.

Runs on the normalised English text from ner.normalise (Hindi and Kannada are already mapped by nlp/indic).
"""
from __future__ import annotations

import re

# --------------------------------------------------------------------------- conditions (SNOMED CT where standard)

CONDITIONS: dict[str, dict] = {
    "Diabetes mellitus": {"snomed": "73211009", "aliases": ["diabetes", "diabetic", "dm", "t2dm", "type 2 diabetes", "type 1 diabetes",
                                                             "type 2 dm", "sugar patient", "sugar problem", "madhumeh", "sakkare kaayile",
                                                             "sugar ki bimari", "high sugar"]},
    "Hypertension": {"snomed": "38341003", "aliases": ["hypertension", "hypertensive", "htn", "high bp", "bp patient", "high blood pressure",
                                                       "bp problem", "bp ki bimari"]},
    "Coronary artery disease": {"snomed": "53741008", "aliases": ["coronary artery disease", "cad", "ihd", "ischaemic heart disease",
                                                                  "ischemic heart disease", "heart disease", "heart patient", "angina"]},
    "Previous myocardial infarction": {"snomed": "399211009", "aliases": ["old mi", "previous mi", "prior mi", "previous heart attack",
                                                                          "heart attack before", "had a heart attack", "old heart attack"]},
    "Heart failure": {"snomed": "84114007", "aliases": ["heart failure", "ccf", "chf", "congestive cardiac failure", "weak heart", "lvd"]},
    "Atrial fibrillation": {"snomed": "49436004", "aliases": ["atrial fibrillation", "af patient", "afib", "af"]},
    "Stroke / TIA": {"snomed": "230690007", "aliases": ["old stroke", "previous stroke", "old cva", "prior stroke", "tia", "had a stroke", "paralysis before"]},
    "Asthma": {"snomed": "195967001", "aliases": ["asthma", "asthmatic", "bronchial asthma", "dama"]},
    "COPD": {"snomed": "13645005", "aliases": ["copd", "chronic bronchitis", "emphysema"]},
    "Epilepsy": {"snomed": "84757009", "aliases": ["epilepsy", "epileptic", "seizure disorder", "known fits", "seizures before", "mirgi ki bimari"]},
    "Chronic kidney disease": {"snomed": "709044004", "aliases": ["ckd", "chronic kidney disease", "kidney disease", "renal failure", "on dialysis", "kidney failure", "ckd patient",
                                                                 "dialysis patient", "kidney problem"]},
    "Liver disease": {"snomed": "235856003", "aliases": ["liver disease", "cirrhosis", "chronic liver disease", "cld", "liver problem"]},
    "Hypothyroidism": {"snomed": "40930008", "aliases": ["hypothyroid", "hypothyroidism", "thyroid problem", "thyroid patient", "thyroid"]},
    "Tuberculosis": {"snomed": "56717001", "aliases": ["tuberculosis", "tb", "on att", "koch's"]},
    "Cancer": {"snomed": "363346000", "aliases": ["cancer", "malignancy", "carcinoma", "on chemotherapy", "chemo"]},
    "Bleeding disorder": {"snomed": "64779008", "aliases": ["bleeding disorder", "haemophilia", "hemophilia"]},
    "Dementia": {"snomed": "52448006", "aliases": ["dementia", "alzheimer", "alzheimer's"]},
    "Parkinson's disease": {"snomed": "49049000", "aliases": ["parkinson", "parkinson's", "parkinsons"]},
    "Sickle cell disease": {"snomed": "417357006", "aliases": ["sickle cell"]},
    "Psychiatric illness": {"snomed": "74732009", "aliases": ["psychiatric illness", "depression", "schizophrenia", "bipolar"]},
    "HIV": {"snomed": "86406008", "aliases": ["hiv", "hiv positive", "on art"]},
}

PROCEDURES_PAST: dict[str, list[str]] = {
    "Coronary stent (PCI)": ["stent", "stented", "angioplasty", "ptca", "pci"],
    "CABG (bypass surgery)": ["cabg", "bypass surgery", "bypass done", "post cabg"],
    "Pacemaker": ["pacemaker", "ppi done"],
    "Dialysis": ["on dialysis", "dialysis patient", "hemodialysis", "haemodialysis"],
    "Valve replacement": ["valve replacement", "mvr", "avr"],
    "Recent surgery": ["recent surgery", "operated recently", "post op", "post-op"],
    "Caesarean section": ["caesarean", "c section", "lscs"],
}

# --------------------------------------------------------------------------- home medicines (generic: brands / aliases)

HOME_MEDS: dict[str, dict] = {
    "Metformin": {"class": "Antidiabetic", "aliases": ["metformin", "glycomet", "glucophage", "obimet", "glyciphage"]},
    "Glimepiride": {"class": "Sulfonylurea", "aliases": ["glimepiride", "amaryl", "glimy"]},
    "Gliclazide": {"class": "Sulfonylurea", "aliases": ["gliclazide", "diamicron", "reclide"]},
    "Insulin": {"class": "Insulin", "aliases": ["insulin", "mixtard", "lantus", "huminsulin", "actrapid", "novomix"]},
    "Sitagliptin": {"class": "Antidiabetic", "aliases": ["sitagliptin", "januvia", "istavel"]},
    "Amlodipine": {"class": "Antihypertensive", "aliases": ["amlodipine", "amlong", "amlopres", "stamlo"]},
    "Telmisartan": {"class": "Antihypertensive", "aliases": ["telmisartan", "telma", "telmikind"]},
    "Losartan": {"class": "Antihypertensive", "aliases": ["losartan", "losar", "repace"]},
    "Enalapril": {"class": "ACE inhibitor", "aliases": ["enalapril", "envas", "ramipril", "cardace"]},
    "Metoprolol": {"class": "Beta-blocker", "aliases": ["metoprolol", "metolar", "betaloc", "met xl", "metxl"]},
    "Atenolol": {"class": "Beta-blocker", "aliases": ["atenolol", "aten", "tenormin"]},
    "Propranolol": {"class": "Beta-blocker", "aliases": ["propranolol", "inderal", "ciplar"]},
    "Nifedipine": {"class": "Antihypertensive", "aliases": ["nifedipine", "nicardia", "depin"]},
    "Atorvastatin": {"class": "Statin", "aliases": ["atorvastatin", "atorva", "lipitor", "rosuvastatin", "rosuvas", "statin"]},
    "Aspirin": {"class": "Antiplatelet", "aliases": ["aspirin", "ecosprin", "disprin", "loprin", "ecosprin av"]},
    "Clopidogrel": {"class": "Antiplatelet", "aliases": ["clopidogrel", "clopilet", "plavix", "deplatt"]},
    "Ticagrelor": {"class": "Antiplatelet", "aliases": ["ticagrelor", "brilinta", "axcer"]},
    "Warfarin": {"class": "Anticoagulant", "aliases": ["warfarin", "warf", "acitrom", "acenocoumarol", "blood thinner", "blood thinners"]},
    "Apixaban": {"class": "Anticoagulant", "aliases": ["apixaban", "eliquis", "rivaroxaban", "xarelto", "dabigatran", "pradaxa"]},
    "Isosorbide": {"class": "Nitrate", "aliases": ["isosorbide", "sorbitrate", "isordil", "nitrocontin", "nikoran"]},
    "Sildenafil": {"class": "PDE-5 inhibitor", "aliases": ["sildenafil", "viagra", "tadalafil", "cialis", "penegra", "manforce"]},
    "Furosemide": {"class": "Diuretic", "aliases": ["furosemide", "frusemide", "lasix", "torsemide", "dytor"]},
    "Digoxin": {"class": "Antiarrhythmic", "aliases": ["digoxin", "lanoxin"]},
    "Levothyroxine": {"class": "Thyroid", "aliases": ["levothyroxine", "thyronorm", "eltroxin", "thyroxine"]},
    "Phenytoin": {"class": "Antiepileptic", "aliases": ["phenytoin", "eptoin", "dilantin"]},
    "Levetiracetam": {"class": "Antiepileptic", "aliases": ["levetiracetam", "levipil", "levera", "keppra"]},
    "Sodium valproate": {"class": "Antiepileptic", "aliases": ["valproate", "valparin", "epilex", "encorate"]},
    "Salbutamol inhaler": {"class": "Bronchodilator", "aliases": ["asthalin inhaler", "salbutamol inhaler", "levolin inhaler"]},
    "Steroid inhaler": {"class": "Inhaled steroid", "aliases": ["budecort", "budesonide inhaler", "foracort", "seroflo", "formoterol", "steroid inhaler", "inhaler"]},
    "Theophylline": {"class": "Bronchodilator", "aliases": ["deriphyllin", "theophylline", "doxofylline", "doxobid"]},
    "Prednisolone": {"class": "Steroid", "aliases": ["prednisolone", "wysolone", "omnacortil"]},
    "Antidepressant": {"class": "Psychiatric", "aliases": ["sertraline", "fluoxetine", "escitalopram", "amitriptyline"]},
}

_DOSE = r"(\d+(?:\.\d+)?\s*(?:mg|mcg|units|iu|g)\b)?"
_FREQ = (r"(once daily|twice daily|thrice daily|daily|od|bd|bid|tds|tid|qid|hs|at night|in the morning|weekly|sos|"
         r"twice a day|once a day|three times a day|every day|regularly)")

# cue words that put a medicine in the history rather than in the care the crew gave
_HOME_CUES = re.compile(
    r"\b(?:is on|was on|patient on|pt on|already on|on regular|regular|takes|taking|took|had taken|has taken|consumed|"
    r"home medication|home medicines|regular medication|regular medicines|medications?\s*:|meds\s*:|"
    r"prescribed|known case of|k/?c/?o|h/?o|history of|on treatment|on medication|leta hai|leti hai|tagotare|tegedukolluttare)\b")
_GIVEN_CUES = re.compile(r"\b(?:gave|given|administered|started|put on|applied|we gave|i gave|diya|kottiddini|kottidini|kottidivi)\b")
_PRE_ARRIVAL = re.compile(r"\b(?:before (?:we|the ambulance|ambulance|arrival|we arrived)|prior to (?:arrival|our arrival)|at home|"
                          r"by (?:family|relatives|himself|herself|self)|self[- ]medicated|took .{0,30}? (?:before|earlier))\b")
_NEG = re.compile(r"\b(?:no|not|denies|denied|nil|non|never|without|negative for)\b(?:\s+(?:known|history of|h/o|past history of|a|an|significant))*\s*$")
_HX_CUE = re.compile(r"\b(?:known case of|k/?c/?o|h/?o|history of|past history|pmh|known|diagnosed with|suffers from|case of|"
                     r"old case of|on treatment for|patient of)\b")


# ------------------------------------------------------------------ whose dose is it?
# For each drug mention, the nearest governing words before it decide: the crew gave it, somebody else gave it (or the patient took
# it) before the crew came, or it is a medicine the patient lives on. Order matters: "neighbour gave" is not the crew giving.
_PERSON = (r"(?:wife|husband|son|daughter|mother|father|mom|mum|dad|brother|sister|uncle|aunt|family|relatives?|neighbou?rs?|friends?|bystanders?|"
           r"colleagues?|teacher|coach|school|chemist|pharmacist|caretaker|attender|clinic(?: doctor| nurse| staff)?|(?:local|family|village|company|clinic|private) (?:doctor|nurse|clinic)|"
           r"phc(?: doctor| nurse| staff)?|nursing home|rmp|asha(?: worker)?)")
def _any_med() -> str:
    from . import lexicon as L
    names = {a for m in HOME_MEDS.values() for a in m["aliases"]} | {a for m in L.DRUGS.values() for a in m["aliases"]} | {c.lower() for c in L.DRUGS}
    return r"(?:" + "|".join(re.escape(a) for a in sorted((n for n in names if len(n) > 2), key=len, reverse=True)) + r")\b"


_ANY_MED = _any_med()          # "on metformin" is history; "on scene" and "on transfer" are not
_ROLE_CUES = [
    ("pre", re.compile(r"\b" + _PERSON + r"\b(?:\s+(?!and\b)[a-z]+){0,2}?\s+(?:gave|given|injected|administered|started)\b")),
    ("pre", re.compile(r"\b(?:he|she|patient|pt|they)\s+(?:has |had |have |already |also |just |has already |had already )*(?:took|taken|swallowed|consumed|ingested|drank|had|used)\b")),
    ("pre", re.compile(r"(?<!we )(?<!i )\b(?:already took|already taken|had taken|has taken|took|swallowed|consumed|ingested|self[- ]?medicated(?: with)?|self[- ]?administered)\b")),
    ("home", re.compile(r"\b(?:takes|taking|uses|using|been on|prescribed|regular(?:ly)?(?: medications?| medicines?| tablets?)?|usual (?:tablets?|medicines?|medications?)|"
                        r"home (?:medications?|medicines?)|long[- ]term|maintained on|(?:medications?|meds)\s*(?:are|is|:)|leta hai|leti hai|tagotare)\b")),
    ("home", re.compile(r"(?<!started )(?<!put )(?<!start )(?<!kept )\bon\s+(?=(?:tab(?:let)?s?\.?\s+|inj\.?\s+|regular\s+|daily\s+|oral\s+)?" + _ANY_MED + ")")),
    ("care", re.compile(r"\b(?:gave|given|giving|administered|started|pushed|injected|loaded with|put on|we gave|i gave|repeated|diya|kottiddini|kottidini|kottidivi|chadhaya|lagaya)\b")),
]
_AFTER_PRE = re.compile(r"\b(?:before (?:we|the ambulance|ambulance|our|you|crew)\b|before arrival(?! (?:at|to|in))|prior to our|at home|last night|yesterday|this morning|in the morning|"
                        r"earlier today|(?:an?|one|two|three|\d+) (?:hours?|hrs?|days?) (?:ago|back)|half an hour (?:ago|back)|given by " + _PERSON + r")")
_AFTER_HOME = re.compile(r"\b(?:od|bd|bid|tds|tid|qid|hs|sos|daily|once a day|twice a day|every (?:day|night|morning)|at night|at bedtime|weekly|regularly|"
                         r"for (?:his|her|the) (?!pain\b)[a-z]+|for (?:\d+|[a-z]+) (?:days|weeks|months|years)|since (?:\d+|[a-z]+) (?:days|weeks|months|years)|"
                         r"when(?:ever)? (?:he|she|needed)|tablets? at home|(?:inhaler|nebuli[sz]er|tablets?) at home)\b")
_CLOCK = re.compile(r"(?:\bat|@|\btime)\s*\d{1,2}:\d{2}\b")


def role(t: str, start: int, end: int) -> str | None:
    """'care' (the crew gave it), 'pre' (taken or given before the crew came), 'home' (regular medicine), None (nothing says)."""
    cs, ce = _clause(t, start)
    before, best = t[cs:start], None
    for kind, rx in _ROLE_CUES:
        for m in rx.finditer(t, cs, start + 12 if kind == "home" else start):
            if m.start() < start and (best is None or m.end() > best[0] or (m.end() == best[0] and kind == "pre")):
                best = (m.end(), kind)
    # look after the drug only as far as the next piece of care in the same sentence
    tail = re.split(r"\b(?:gave|administered|started|we |then )\b|;", t[end:ce])[0]
    if best and best[1] == "care":
        return "pre" if re.search(r"\bgiven by " + _PERSON, tail) else "care"
    nxt = re.search(r"\b" + _ANY_MED, tail)
    own = tail[:nxt.start()] if nxt else tail           # up to the next medicine in the list
    if best and best[1] == "home" and _CLOCK.search(own):
        return "care"        # "on clopidogrel, aspirin 300 mg chewed at 10:42": nobody gives a clock time for a regular tablet
    if best:
        if best[1] == "home" and _AFTER_PRE.search(tail) and not _AFTER_HOME.search(tail) and re.search(r"\b(?:using|taking)\b", before) is None:
            return "home"
        return best[1]
    if re.search(r"\b(?:given|administered|diya|kottiddini|kottidini|kottidivi|pushed)\b", tail) and not re.search(r"\bgiven by " + _PERSON, tail):
        return "care"
    if _AFTER_PRE.search(tail):
        return "pre"
    if _AFTER_HOME.search(tail) and not _CLOCK.search(own):
        return "home"
    return None


def _rx(alias: str) -> re.Pattern:
    return re.compile(r"(?<![a-z])" + re.escape(alias).replace(r"\ ", r"\s+") + r"(?![a-z])")


_COND_RX = [(name, a, _rx(a)) for name, m in CONDITIONS.items() for a in sorted(m["aliases"], key=len, reverse=True)]
_PROC_RX = [(name, a, _rx(a)) for name, al in PROCEDURES_PAST.items() for a in sorted(al, key=len, reverse=True)]
_MED_RX = [(name, a, _rx(a)) for name, m in HOME_MEDS.items() for a in sorted(m["aliases"], key=len, reverse=True)]

# words that are conditions only when the sentence is about history ("dm" or "tb" elsewhere is noise)
_NEEDS_CUE = {"dm", "tb", "cad", "ihd", "af patient", "af", "thyroid", "chemo", "dama", "hiv", "cld", "lvd", "tia", "angina", "stent", "pci"}


def _clause(t: str, pos: int) -> tuple[int, int]:
    s = max(t.rfind(".", 0, pos), t.rfind(";", 0, pos), t.rfind("\n", 0, pos)) + 1
    ends = [i for i in (t.find(".", pos), t.find(";", pos), t.find("\n", pos)) if i != -1]
    return s, (min(ends) if ends else len(t))


_NEG_CUE = re.compile(r"\b(?:no|not|denies|denied|nil|never|without|negative for|non)\b")
_FILLER = re.compile(r"\b(?:known|k/?c/?o|h/?o|history of|past history of|significant|a|an|case of|any|other|is|was|patient|pt|he|she|heart|kidney|liver|lung|thyroid|sugar|bp|problems?|disease|past)\b|[,/&]|\band\b|\bor\b")
_ALL_COND_ALIASES = sorted({a for m in CONDITIONS.values() for a in m["aliases"]}, key=len, reverse=True)
_ALIAS_RX = re.compile("|".join(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])" for a in _ALL_COND_ALIASES))


def _negated(t: str, start: int) -> bool:
    """'no h/o diabetes', 'not a known diabetic', 'denies asthma, copd': the negation reaches the mention only across
    filler words and other conditions in the same list, never across real content ('no allergies, known diabetic')."""
    s, _ = _clause(t, start)
    before = t[s:start]
    cues = list(_NEG_CUE.finditer(before))
    if not cues:
        return False
    gap = before[cues[-1].end():]
    if re.search(r"\b(?:allerg\w*|complaints?|pain|fever|injury|but)\b", gap):
        return False
    gap = _ALIAS_RX.sub(" ", gap)
    gap = _FILLER.sub(" ", gap)
    return not gap.strip()


def extract(t: str) -> dict:
    """Return {conditions, medications, pre_arrival, procedures, social, pregnancy, negatives, spans}.
    `spans` are text ranges that belong to history; the treatment extractor ignores drug mentions inside them."""
    conditions: dict[str, dict] = {}
    negatives: dict[str, dict] = {}
    taken: list[tuple[int, int]] = []

    def free(a, b):
        return not any(a < y and x < b for x, y in taken)

    meds: dict[str, dict] = {}
    pre: dict[str, dict] = {}
    med_spans = []
    for name, alias, rx in _MED_RX:
        for m in rx.finditer(t):
            if not free(m.start(), m.end()):
                continue
            cs, ce = _clause(t, m.start())
            before = t[max(cs, m.start() - 45):m.start()]
            after = t[m.end():min(ce, m.end() + 45)]
            cl = t[cs:ce]
            prev = max((e for _, e in med_spans if e <= m.start()), default=None)
            listed = prev is not None and m.start() - prev < 40 and re.fullmatch(
                r"(?:[\s,]|and|&|plus|also|\d+(?:\.\d+)?|mg|mcg|units|" + _FREQ[1:-1] + r")*", t[prev:m.start()]) is not None
            bare_on = bool(re.search(r"\b(?:on|also on)\s*$", before)) and bool(_HX_CUE.search(cl) or _ALIAS_RX.search(cl))
            home = listed or bare_on or bool(_HOME_CUES.search(before)) or bool(re.match(r"\s*" + _DOSE + r"\s*" + _FREQ, after)) or \
                bool(re.search(r"\b(?:for (?:his|her|the) (?:sugar|bp|heart|fits|thyroid)|for years|since \d+ years|daily)\b", after))
            given = bool(_GIVEN_CUES.search(before[-25:]))
            who = role(t, m.start(), m.end())
            if who == "care" or (who is None and given and not re.search(r"\b(?:took|had taken|taken by|by (?:family|relatives|himself|herself))\b", before)):
                continue           # care the crew gave: the treatment extractor owns it
            if who is None and listed and _CLOCK.search(cl[m.end() - cs:]):
                continue           # "on metformin, aspirin 300 mg chewed at 10:42": a clock time means it was given now
            home = home or who in ("home", "pre")
            if not home and not _PRE_ARRIVAL.search(cl):
                continue
            if _negated(t, m.start()) and not re.search(r"\b(?:stopped|not taking|missed)\b", before):
                continue
            dm = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mg|mcg|units|iu|g)?\b(?!\s*(?:year|yr|min|hour|day|week|percent|%|:))", after)
            fm = re.search(_FREQ, after[:30])
            rec = {"name": name, "class": HOME_MEDS[name]["class"], "said": alias,
                   "dose": (f"{dm.group(1)} {dm.group(2)}" if dm.group(2) else dm.group(1)) if dm else None, "frequency": fm.group(1) if fm else None,
                   "evidence": cl.strip()[:90]}
            if re.search(r"\b(?:stopped|not taking|missed|ran out)\b", cl):
                rec["note"] = "stopped or missed doses"
            took_now = re.search(r"\b(?:took|had taken|has taken|consumed|given by (?:family|relatives)|self[- ]medicated)\b", before) \
                and (who == "pre" or _PRE_ARRIVAL.search(cl) or re.search(r"\b(?:today|this morning|tonight|an hour ago|minutes ago|before)\b", cl))
            if took_now or (who == "pre" and not re.search(_FREQ, after[:30])):
                tm = re.search(r"\b(\d{1,2}:\d{2})\b", cl)
                pre.setdefault(name, {**rec, "time": tm.group(1) if tm else None})
            else:
                meds.setdefault(name, rec)
            end = m.end() + (dm.end() if dm else 0)
            med_spans.append((m.start(), end))
            taken.append((m.start(), end))
    # any other drug in the lexicon (paracetamol, diazepam, morphine...) that the patient took or lives on
    from . import lexicon as L
    from .ner import _find_drugs
    for d in _find_drugs(t):
        a, b = d["start"], d["end"]
        if not free(a, b) or d["canon"] in ("Oxygen",):
            continue
        who = role(t, a, b)
        if who not in ("home", "pre") or _negated(t, a):
            continue
        cs, ce = _clause(t, a)
        after = t[b:min(ce, b + 45)]
        dm = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mg|mcg|units|iu|g|ml)?\b(?!\s*(?:year|yr|min|hour|day|week|percent|%|:))", after)
        fm = re.search(_FREQ, after[:30])
        tm = re.search(r"\bat\s+(\d{1,2}:\d{2})\b", after)
        rec = {"name": d["canon"], "class": (L.DRUGS.get(d["canon"]) or {}).get("class"), "said": d["alias"],
               "dose": " ".join(x for x in dm.groups() if x) if dm else None, "frequency": fm.group(1) if fm else None, "evidence": t[cs:ce].strip()[:90]}
        (pre.setdefault(d["canon"], {**rec, "time": tm.group(1) if tm else None}) if who == "pre" else meds.setdefault(d["canon"], rec))
        end = b + (dm.end() if dm else 0)
        med_spans.append((a, end))
        taken.append((a, end))
    for name, alias, rx in _COND_RX:
        for m in rx.finditer(t):
            if not free(m.start(), m.end()):
                continue
            cs, ce = _clause(t, m.start())
            cl = t[cs:ce]
            if alias in _NEEDS_CUE and not (_HX_CUE.search(cl) or any(cs <= x < ce for x, _ in med_spans)):
                continue
            # "asthma attack now", "seizure now": the presenting problem is not a past history line on its own
            if alias in ("asthma", "angina") and not (_HX_CUE.search(cl) or re.search(r"\b(?:asthmatic|known|asthma patient|since (?:childhood|birth|\d+ years|many years))\b", cl)):
                if re.search(r"\b(?:attack|now|since|today|acute)\b", cl):
                    continue
            item = {"name": name, "snomed": CONDITIONS[name]["snomed"], "evidence": t[max(cs, m.start() - 20):min(ce, m.end() + 25)].strip()}
            if _negated(t, m.start()):
                negatives.setdefault(name, {**item, "status": "absent"})
            else:
                conditions.setdefault(name, {**item, "status": "present"})
            taken.append((m.start(), m.end()))
    procedures: dict[str, dict] = {}
    for name, alias, rx in _PROC_RX:
        for m in rx.finditer(t):
            cs, ce = _clause(t, m.start())
            cl = t[cs:ce]
            # "stent", "pci" in today's care plan ("for pci") are not history unless the clause is about the past
            if alias in _NEEDS_CUE | {"stent", "angioplasty", "pacemaker"} and not (
                    _HX_CUE.search(cl) or re.search(r"\b(?:done|placed|post|previous|old|years? ago|in 20\d\d|had)\b", cl)):
                continue
            if _negated(t, m.start()):
                continue
            procedures.setdefault(name, {"name": name, "evidence": cl.strip()[:80]})
            taken.append((m.start(), m.end()))
    none_known = bool(re.search(r"\b(?:no (?:significant |known |relevant )?(?:past|previous|prior) (?:medical |surgical )?(?:history|illness(?:es)?)|"
                                r"no comorbidit(?:y|ies)|nil (?:significant )?(?:past )?history|no known (?:medical )?(?:illness|conditions?)|"
                                r"not on any (?:regular )?(?:medication|medicines|treatment)|no regular (?:medication|medicines)|"
                                r"no pmh|pmh nil|koi bimari nahi|yaavude kaayile illa)\b", t))
    social = []
    if re.search(r"\b(?:smoker|smokes|smoking|beedi|bidi|cigarettes?)\b", t) and not re.search(r"\b(?:non[- ]?smoker|doesn'?t smoke|does not smoke|no smoking)\b", t):
        social.append("Smoker")
    if re.search(r"\b(?:alcoholic|alcohol (?:use|intake|consumption)|drinks (?:alcohol|daily|regularly)|chronic alcohol|daru|sharaab)\b", t) and \
            not re.search(r"\bno alcohol|non[- ]?alcoholic|doesn'?t drink", t):
        social.append("Alcohol use")
    if re.search(r"\b(?:tobacco|gutka|gutkha|pan masala|khaini)\b", t):
        social.append("Tobacco chewing")
    preg = None
    m = re.search(r"\b(\d{1,2})\s*(?:weeks?|wks?)\s*(?:pregnant|gestation|of pregnancy|ga)\b|\bpregnant\b[^.;]{0,25}?(\d{1,2})\s*(?:weeks?|wks?)", t)
    if m:
        preg = {"weeks": int(m.group(1) or m.group(2))}
    elif re.search(r"\b(?:pregnant|pregnancy|garbhavati|garbhini)\b", t) and not re.search(r"\b(?:not pregnant|no pregnancy)\b", t):
        preg = {"weeks": None}
    m = re.search(r"\bg(\d)\s*p(\d)", t)
    if m:
        preg = {**(preg or {}), "gravida": int(m.group(1)), "para": int(m.group(2))}
    if preg is not None:
        conditions.setdefault("Pregnancy", {"name": "Pregnancy", "snomed": "77386006", "status": "present", **preg,
                                            "evidence": "pregnancy" + (f" {preg['weeks']} weeks" if preg.get("weeks") else "")})
    out = {"conditions": list(conditions.values()), "negatives": [n for k, n in negatives.items() if k not in conditions],
           "medications": list(meds.values()), "pre_arrival": list(pre.values()), "procedures": list(procedures.values()),
           "social": social, "spans": med_spans}
    if none_known and not conditions and not meds:
        out["none_known"] = True          # history was asked and there is none: worth recording, not the same as unknown
    return out


def empty(h: dict | None) -> bool:
    return not h or not any(h.get(k) for k in ("conditions", "negatives", "medications", "pre_arrival", "procedures", "social", "none_known"))


def merge(old: dict | None, new: dict | None) -> dict:
    """Union of what has been said across the call; a later statement wins (e.g. "actually not diabetic")."""
    old, new = dict(old or {}), dict(new or {})
    out = {}
    for k in ("conditions", "negatives", "medications", "pre_arrival", "procedures"):
        by = {i["name"]: i for i in old.get(k, [])}
        for i in new.get(k, []):
            by[i["name"]] = {**by.get(i["name"], {}), **{kk: vv for kk, vv in i.items() if vv not in (None, "")}}
        out[k] = list(by.values())
    # a condition newly stated as absent removes it from present, and the other way round
    newly_absent = {i["name"] for i in new.get("negatives", [])}
    newly_present = {i["name"] for i in new.get("conditions", [])}
    out["conditions"] = [c for c in out["conditions"] if c["name"] not in newly_absent or c["name"] in newly_present]
    out["negatives"] = [c for c in out["negatives"] if c["name"] not in newly_present]
    out["social"] = sorted(set(old.get("social", [])) | set(new.get("social", [])))
    has = any(out.get(k) for k in ("conditions", "medications", "procedures"))
    out["none_known"] = (bool(new.get("none_known")) or bool(old.get("none_known"))) and not has
    return {k: v for k, v in out.items() if v}


def summary(h: dict | None) -> str:
    """One line for the handover: 'K/c/o Diabetes, Hypertension · on Metformin 500 mg BD, Warfarin · took Aspirin 300 mg at home'."""
    if empty(h):
        return ""
    parts = []
    if h.get("none_known"):
        parts.append("no significant past history")
    if h.get("conditions"):
        parts.append("K/c/o " + ", ".join(c["name"] + (f" ({c['weeks']} wk)" if c.get("weeks") else "") for c in h["conditions"]))
    if h.get("procedures"):
        parts.append("past: " + ", ".join(p["name"] for p in h["procedures"]))
    if h.get("medications"):
        parts.append("on " + ", ".join(m["name"] + (f" {m['dose']}" if m.get("dose") else "") + (f" {m['frequency']}" if m.get("frequency") else "")
                                       for m in h["medications"]))
    if h.get("pre_arrival"):
        parts.append("took before arrival: " + ", ".join(m["name"] + (f" {m['dose']}" if m.get("dose") else "") + (f" at {m['time']}" if m.get("time") else "")
                                                         for m in h["pre_arrival"]))
    if h.get("social"):
        parts.append(", ".join(h["social"]).lower())
    if h.get("negatives"):
        parts.append("no " + ", ".join(n["name"].lower() for n in h["negatives"]))
    return " · ".join(parts)


_ELSEWHERE = re.compile(r"\b(?:" + _PERSON + r"|passer[- ]?by|gp|somebody|someone|stranger|police|nearby|hospice|palliative|medication list|prescription|gets|finished|course of|already|"
                        r"normally|usually|sometimes|yesterday|last (?:night|week|month)|this morning|earlier|(?:hours?|days?|weeks?) (?:ago|back))\b")


def unclear_giver(t: str, start: int, end: int) -> bool:
    """The rules could not tell who gave this drug, and the sentence hints that it was not the crew: ask, never assume."""
    cs, ce = _clause(t, start)
    return role(t, start, end) is None and bool(_ELSEWHERE.search(t[cs:ce])) and not re.search(r"\bby (?:us|me|our crew)\b", t[cs:ce])


# --------------------------------------------------------------------------- safety: history x care

_ANTICOAG = {"Warfarin", "Apixaban"}


def safety(h: dict, entities: list, ctx: dict, vitals: list[dict]) -> list[dict]:
    """Alerts that only exist because of the history. entities: ner.Entity objects."""
    if empty(h):
        return []
    out = []
    conds = {c["name"] for c in h.get("conditions", [])}
    meds = {m["name"] for m in h.get("medications", [])}
    pre = {m["name"]: m for m in h.get("pre_arrival", [])}
    complaints = set(ctx.get("chief_complaints", []))

    def given(drug):
        return [e for e in entities if e.kind == "medication" and not e.negated and e.fields.get("drug") and e.fields["drug"].value == drug]

    def flag(level, code, msg, e=None):
        a = {"level": level, "code": code, "message": msg, "source": "history"}
        if e is not None:
            a["entity_id"] = e.id
            e.flags.append({"level": level, "code": code, "message": msg})
        out.append(a)

    pde5 = "Sildenafil" in meds or "Sildenafil" in pre
    for drug in ("Nitroglycerin", "Isosorbide dinitrate"):
        for e in given(drug):
            if pde5:
                flag("critical", "NITRATE_PDE5", f"{drug} with recent sildenafil/tadalafil: risk of severe hypotension. Confirm the last dose time.", e)
    for drug in pre:
        if drug in pre:
            for e in given(drug):
                p = pre[drug]
                # the same medicine on top of an earlier dose nobody on the crew gave
                flag("warning", "PRE_ARRIVAL_DUPLICATE", f"{drug} already taken before arrival" + (f" ({p['dose']}" + (f" at {p['time']})" if p.get("time") else ")") if p.get("dose") else "")
                     + ". Check the total dose.", e)
    beta = {"Metoprolol", "Atenolol", "Propranolol"}
    if conds & {"Asthma", "COPD"}:
        for e in entities:
            if e.kind == "medication" and not e.negated and e.fields.get("drug") and str(e.fields["drug"].value) in beta:
                flag("critical", "BETA_BLOCKER_ASTHMA", f"{e.fields['drug'].value} in a patient with {', '.join(sorted(conds & {'Asthma', 'COPD'}))}: bronchospasm risk.", e)
        for drug in ("Diclofenac", "Aspirin"):
            for e in given(drug):
                flag("warning", "NSAID_ASTHMA", f"{drug} in a patient with {', '.join(sorted(conds & {'Asthma', 'COPD'}))}: can trigger bronchospasm. "
                     "Watch the breathing and have salbutamol ready.", e)
    if meds & _ANTICOAG or "Bleeding disorder" in conds:
        why = ", ".join(sorted(meds & _ANTICOAG)) or "bleeding disorder"
        if complaints & {"Road traffic accident", "Fall"} or re.search(r"head", " ".join(complaints).lower()):
            flag("warning", "ANTICOAG_TRAUMA", f"Trauma on {why}: high risk of hidden or intracranial bleeding. Prefer a CT-capable centre and tell the ED.")
        for e in given("Aspirin") + given("Tranexamic acid"):
            flag("warning", "ANTICOAG_INTERACTION", f"{e.fields['drug'].value} given to a patient on {why}. Tell the receiving ED.", e)
    if "Heart failure" in conds or "Chronic kidney disease" in conds:
        for drug in ("Normal saline", "Ringer lactate"):
            for e in given(drug):
                d = e.fields.get("dose")
                vol = float(d.value) if d and isinstance(d.value, (int, float)) else None
                if vol is None or vol >= 500:
                    flag("warning", "FLUID_HF", f"{drug} bolus in a patient with {'heart failure' if 'Heart failure' in conds else 'kidney disease'}: "
                         "give in small aliquots and listen for crackles.", e)
    if "Chronic kidney disease" in conds:
        for e in given("Diclofenac"):
            flag("warning", "NSAID_KIDNEY", "Diclofenac in kidney disease can worsen kidney function: avoid unless medical direction agrees.", e)
    if "Pregnancy" in conds:
        for drug in ("Diclofenac", "Tramadol"):
            for e in given(drug):
                flag("warning", "PREGNANCY_DRUG", f"{drug} in pregnancy: avoid unless medical direction agrees.", e)
    has_glucose = any(v["name"] == "glucose" for v in vitals)
    if "Diabetes mellitus" in conds and not has_glucose and (complaints & {"Unconscious / syncope", "Seizure", "Stroke"} or
                                                             any(v["name"] == "gcs" and str(v["value"]).isdigit() and int(v["value"]) < 15 for v in vitals)):
        flag("warning", "DIABETIC_NO_GLUCOSE", "Known diabetic with altered consciousness: check GRBS now.")
    if meds & {"Insulin", "Glimepiride", "Gliclazide"} and "Hypoglycaemia" in complaints:
        flag("info", "HYPO_RECURRENCE", "Hypoglycaemia on insulin or a sulfonylurea can come back for hours: recheck GRBS and transport.")
    return out
