"""v3: triage that changes, records that sync by themselves, a complete timeline, a readable ledger, dose tampering,
several mass-casualty incidents, a scannable QR, and medicines the crew did not give."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("FIELDSCRIBE_DATA", tempfile.mkdtemp())

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app import audit, db, hub, services, timeline, triage  # noqa: E402
from app.nlp.ner import extract  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    monkeypatch.delenv("FIELDSCRIBE_HUB_URL", raising=False)
    with TestClient(app) as cl:
        cl.post("/api/settings/online", json={"online": True})
        yield cl


def new(c, **k):
    return c.post("/api/incidents", json={"place": "Test Road", "destination": "Victoria Hospital", **k}).json()


def sign(c, iid, text):
    ex = c.post("/api/extract", json={"text": text, "incident_id": iid}).json()
    ents = [dict(e, status="withheld" if e["negated"] else "confirmed") for e in ex["entities"] if not e["already_logged"]]
    r = c.post(f"/api/incidents/{iid}/records", json={"final_text": text, "entries": ents, "vitals": ex["vitals"], "patient": ex["patient"], "workflow": ex["workflow"], "alerts": ex["alerts"]})
    assert r.status_code == 200, r.text
    return ex, r.json()


# ------------------------------------------------------------------ triage

V = lambda **k: [{"name": a, "value": b} for a, b in k.items()]  # noqa: E731


def test_triage_levels():
    a = lambda v, **k: triage.assess({"vitals": v, "patient": {"age": 40, **k.pop("patient", {})}, **k})  # noqa: E731
    assert a(V(hr=80, bp="120/80", spo2=98, rr=16, gcs=15))["suggested"] == "GREEN"
    r = a(V(hr=135, bp="84/50", spo2=88, rr=30, gcs=13))
    assert r["suggested"] == "RED" and any("shock" in x for x in r["reasons"])
    assert a(V(hr=80, bp="120/80", spo2=91, rr=16, gcs=15))["suggested"] == "YELLOW"      # one score of 3
    assert a([])["suggested"] is None
    assert a(V(hr=80))["suggested"] is None                                                # one number is never "stable"
    kid = a(V(hr=140, bp="85/50", spo2=98, rr=30, gcs=15), patient={"age": 3})
    assert kid["news2"] is None and "Child" in kid["note"] and kid["suggested"] != "RED"   # normal toddler numbers
    assert a(V(hr=80, bp="120/80", spo2=98, rr=16, gcs=15), triage="GREEN")["worse"] is False
    assert a(V(hr=135, bp="84/50"), triage="GREEN")["worse"] is True


def test_news2_reference_values():
    n = triage.news2({"rr": 22, "spo2": 94, "bp": "105/60", "hr": 112, "gcs": 15, "temp": 38.5}, False)
    assert n["parts"] == {"Breathing rate": 2, "SpO2": 1, "Systolic BP": 1, "Pulse": 2, "Consciousness": 0, "Temperature": 1} and n["score"] == 7
    assert triage.news2({"rr": 16, "spo2": 98, "bp": "120/80", "hr": 70, "gcs": 15, "temp": 98.6}, True)["score"] == 2


def test_dictated_triage_replaces_the_old_one(c):
    i = new(c)["id"]
    for colour in ("yellow", "red", "green"):
        _, r = sign(c, i, f"reassessed, pulse 90. triage {colour}")
        assert r["incident"]["triage"] == colour.upper()


def test_past_illness_is_not_todays_emergency():
    assert "Stroke" not in (extract("h/o stroke 5 years ago, now has fever")["patient"].get("chief_complaints") or [])
    assert "Seizure" not in (extract("no fits, known case of seizure")["patient"].get("chief_complaints") or [])
    assert "Stroke" in extract("suspected stroke, slurred speech")["patient"]["chief_complaints"]


def test_years_back_is_not_age():
    assert "age" not in extract("appendix surgery ten years back. gave aspirin 300 mg oral")["patient"]
    assert "age" not in extract("diabetic for 12 years")["patient"]
    assert extract("62 year old male, diabetic for 12 years")["patient"]["age"] == 62


# ------------------------------------------------------------------ timeline and dates

def test_everything_signed_reaches_the_timeline(c):
    i = new(c)["id"]
    sign(c, i, "bp 142/90, pulse 96, spo2 95")
    sign(c, i, "known diabetic on metformin 500 mg bd")
    sign(c, i, "gave paracetamol 650 mg oral")
    sign(c, i, "patient calm, talking to his wife")
    c.patch(f"/api/incidents/{i}", json={"status": "transporting"})
    d = c.get(f"/api/incidents/{i}").json()
    text = " | ".join(x["text"] for x in d["timeline"])
    for want in ("BP 142/90", "Metformin", "Paracetamol 650 mg", "patient calm", "Transported", "Left scene"):
        assert want in text, (want, text)
    assert all(datetime.fromisoformat(x["at"]) for x in d["timeline"])
    assert [x["at"] for x in d["timeline"]] == sorted((x["at"] for x in d["timeline"]), key=lambda s: datetime.fromisoformat(s))


def test_times_across_midnight():
    ref = datetime.now().astimezone().replace(hour=0, minute=20, second=0, microsecond=0)
    at = datetime.fromisoformat(timeline.resolve_at("23:50", ref.isoformat()))
    assert at.date() == (ref - timedelta(days=1)).date()
    assert datetime.fromisoformat(timeline.resolve_at("00:10", ref.isoformat())).date() == ref.date()


def test_ledger_says_what_was_done(c):
    i = new(c)["id"]
    sign(c, i, "gave aspirin 300 mg oral at 10:42. bp 120/80")
    done = [b["done"] for b in c.get(f"/api/ledger?incident_id={i}").json()]
    assert any("Aspirin 300 mg by mouth at 10:42" in d and "BP 120/80" in d for d in done)
    assert done == [b["done"] for b in reversed(c.get(f"/api/incidents/{i}").json()["ledger"])]


# ------------------------------------------------------------------ repeat doses

def test_same_dose_heard_twice_is_not_a_second_dose(c):
    i = new(c)["id"]
    sign(c, i, "gave ondansetron 4 mg iv at 09:10")
    ex, r = sign(c, i, "gave ondansetron 4 mg iv at 09:10. pulse 88")
    assert not [a for a in ex["alerts"] if a["code"] == "DUPLICATE_DOSE"] and r["entries"] == 0
    ex = c.post("/api/extract", json={"text": "repeat ondansetron 4 mg iv at 09:40", "incident_id": i}).json()
    assert {"REPEAT_DOSE"} <= {a["code"] for a in ex["alerts"]} and "DUPLICATE_DOSE" not in {a["code"] for a in ex["alerts"]}
    ex = c.post("/api/extract", json={"text": "gave ondansetron 4 mg iv at 09:40", "incident_id": i}).json()
    warn = next(a for a in ex["alerts"] if a["code"] == "DUPLICATE_DOSE")
    assert warn["level"] == "warning" and "09:10" in warn["message"]


# ------------------------------------------------------------------ who gave it

@pytest.mark.parametrize("text,given", [
    ("daughter gave him crocin 500 mg before we reached. gave normal saline 500 ml iv at 13:12", ["Normal saline"]),
    ("on clopidogrel 75 mg od, aspirin 300 mg chewed at 10:42", ["Aspirin"]),
    ("gave aspirin 300 mg oral at 10:42, he takes metformin 500 mg daily", ["Aspirin"]),
    ("patient was given ondansetron 4 mg iv at 11:00", ["Ondansetron"]),
    ("started on ringer lactate 500 ml iv", ["Ringer lactate"]),
    ("gave paracetamol 650 mg oral before arrival at hospital", ["Paracetamol"]),
    ("we gave adrenaline 0.5 mg im, patient on oxygen 4 litres by mask", ["Adrenaline", "Oxygen"]),
])
def test_only_what_the_crew_gave_is_logged(text, given):
    assert [e["fields"]["drug"]["value"] for e in extract(text)["entities"] if e["kind"] == "medication"] == given


def test_unclear_giver_must_be_confirmed():
    who = lambda t: [a["level"] for a in extract(t)["alerts"] if a["code"] == "WHO_GAVE_IT"]  # noqa: E731
    assert who("already chewed ecosprin 300 mg") == ["critical"]          # blocks signing until the EMT answers
    assert who("aspirin 300 mg oral, ringer lactate 500 ml iv") == [] and who("gave aspirin 300 mg oral at 10:10") == []


# ------------------------------------------------------------------ tampering

@pytest.mark.parametrize("mode", ["edit", "record", "rehash"])
def test_dose_tampering_is_visible_caught_and_undone(c, mode):
    i = new(c)["id"]
    sign(c, i, "gave morphine 3 mg iv at 08:15")
    t = next(d for d in c.get("/api/ledger/doses").json() if d["incident_id"] == i)
    shown = lambda: next(e for e in c.get(f"/api/incidents/{i}").json()["entries"])["payload"]["dose"]  # noqa: E731
    r = c.post(f"/api/ledger/tamper?mode={mode}&entry_id={t['entry_id']}&dose=30").json()
    assert (r["tamper"]["before"], r["tamper"]["after"], r["tamper"]["seq"]) == (3, 30, t["seq"]) and shown() == 30
    v = r["verify"]
    assert not v["valid"] and v["first_bad_seq"] == t["seq"]
    if mode == "record":
        assert any("shows 30" in x and "3" in x for p in v["problems"] for x in p["issues"])
    assert c.post("/api/ledger/restore").json()["verify"]["valid"] and shown() == 3
    assert c.post(f"/api/ledger/tamper?mode={mode}&entry_id={t['entry_id']}&dose=3").status_code == 400


def test_amended_and_voided_entries_still_verify(c):
    i = new(c)["id"]
    sign(c, i, "gave fentanyl 50 mcg iv at 09:40. gave ondansetron 4 mg iv at 09:41")
    e = {x["name"]: x["id"] for x in c.get(f"/api/incidents/{i}").json()["entries"]}
    n = c.post(f"/api/entries/{e['Fentanyl']}/amend", json={"fields": {"dose": 25}, "reason": "misheard"}).json()["replacement"]
    c.post(f"/api/entries/{n}/amend", json={"fields": {"time": "09:45"}, "reason": "wrong time"})
    c.post(f"/api/entries/{e['Ondansetron']}/void", json={"reason": "not given"})
    assert audit.verify()["valid"], audit.verify()["problems"]


# ------------------------------------------------------------------ sync

def test_sync_sends_the_whole_record_and_checks_receipts(c):
    i = new(c)["id"]
    sign(c, i, "gave aspirin 300 mg oral at 10:42. bp 120/80")
    assert c.get("/api/sync").json()["state"] == "waiting"
    r = c.post("/api/sync/run").json()
    assert r["ok"] and r["state"] == "synced" and r["queued"] == 0 and r["where"]["real"] is False
    h = hub.open_hub()
    p = next(x for x in h.patients() if x["incident_id"] == i)["snapshot"]
    n = h.counts()["items"]
    assert p["entries"][0]["payload"]["dose"] == 300 and p["vitals"] and p["timeline"]
    with db.tx() as x:
        x.execute("UPDATE outbox SET status='queued'")           # as if the reply was lost: resend everything
    assert c.post("/api/sync/run").json()["ok"] and h.counts()["items"] == n
    h.close()


def test_bad_receipt_keeps_items_queued(c, monkeypatch):
    new(c)
    monkeypatch.setattr(hub.FileHub, "push", lambda self, d, e, p: {x["uid"]: "wrong" for x in e})
    r = c.post("/api/sync/run").json()
    assert not r["ok"] and r["queued"] > 0 and r["state"] == "unreachable"
    monkeypatch.undo()
    assert c.post("/api/sync/run").json()["ok"]


def test_hospital_redirect_comes_back_and_wins(c):
    i = new(c)["id"]
    c.post("/api/sync/run")
    to = c.post(f"/api/incidents/{i}/hub-edit").json()["destination"]
    c.post("/api/settings/online", json={"online": False})
    c.patch(f"/api/incidents/{i}", json={"destination": "St. John's Medical College Hospital"})
    r = c.post("/api/settings/online", json={"online": True}).json()["sync"]
    d = c.get(f"/api/incidents/{i}").json()
    assert d["destination"] == to and r["conflicts_now"] == 1
    assert any("Hospital changed" in b["done"] and "hospital's value was kept" in b["done"] for b in d["ledger"])
    assert audit.verify()["valid"]


def test_real_hub_over_http(c, monkeypatch, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tok = "t" * 40
    env = {**os.environ, "FIELDSCRIBE_HUB_DATA": str(tmp_path), "HUB_PORT": str(port), "HUB_HOST": "127.0.0.1", "FIELDSCRIBE_HUB_TOKEN": tok}
    env.pop("FIELDSCRIBE_DB_KEY", None)
    p = subprocess.Popen([sys.executable, str(ROOT / "hub_server.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/board", timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        monkeypatch.setenv("FIELDSCRIBE_HUB_URL", base)
        monkeypatch.setenv("FIELDSCRIBE_HUB_TOKEN", "x" * 40)
        i = new(c)["id"]
        r = c.post("/api/sync/run").json()
        assert not r["ok"] and "token" in r["error"] and r["queued"] > 0
        monkeypatch.setenv("FIELDSCRIBE_HUB_TOKEN", tok)
        r = c.post("/api/sync/run").json()
        assert r["ok"] and r["where"]["real"] and r["queued"] == 0, r
        import httpx
        b = httpx.get(base + "/board", trust_env=False).json()
        assert any(x["incident_id"] == i for x in b["patients"])
        assert len(b["patients"]) >= db.q1("SELECT COUNT(DISTINCT incident_id) n FROM outbox")["n"]     # older records moved to the new hub too
        assert httpx.get(base + "/board", headers={"Host": "evil.example"}, trust_env=False).status_code == 403
        assert httpx.post(base + "/hub/push", content=b"junk", trust_env=False).status_code == 401
        assert httpx.post(base + "/board/redirect", json={"id": i, "to": "NIMHANS"}, trust_env=False).status_code == 403
        assert httpx.post(base + "/board/redirect", json={"id": i, "to": "NIMHANS"}, headers={"X-FieldScribe": "board"}, trust_env=False).status_code == 200
        c.post("/api/sync/run")
        assert c.get(f"/api/incidents/{i}").json()["destination"] == "NIMHANS"
    finally:
        p.terminate()
        p.wait(10)
    new(c)
    r = c.post("/api/sync/run").json()
    assert not r["ok"] and r["state"] == "unreachable" and r["queued"] > 0


def test_screens_learn_about_changes(c):
    a = c.get("/api/changes").json()["rev"]
    assert c.get("/api/changes").json()["rev"] == a
    i = new(c)["id"]
    b = c.get("/api/changes").json()["rev"]
    c.patch(f"/api/incidents/{i}", json={"triage": "RED"})
    assert len({a, b, c.get("/api/changes").json()["rev"]}) == 3


# ------------------------------------------------------------------ mass casualty, QR, access

def test_two_mass_casualty_incidents_and_bulk_report(c):
    for e in c.get("/api/mci").json()["events"]:
        c.post(f"/api/mci/{e['id']}/close")
    a = c.post("/api/mci", json={"name": "Bus crash", "place": "Hosur Road"}).json()
    b = c.post("/api/mci", json={"name": "Factory fire", "place": "Peenya"}).json()
    ra = c.post(f"/api/mci/{a['id']}/casualties", json={"counts": {"RED": 2, "GREEN": 3}}).json()
    rb = c.post(f"/api/mci/{b['id']}/casualties", json={"counts": {"YELLOW": 2}}).json()
    assert len(ra["tags"]) == 5 and len(set(ra["tags"] + rb["tags"])) == 7
    assert ra["event"]["counts"]["RED"] == 2 and rb["event"]["total"] == 2
    assert len(c.get("/api/mci").json()["events"]) == 2
    assert c.post(f"/api/mci/{a['id']}/casualties", json={"counts": {"RED": 0}}).status_code == 400
    assert c.post(f"/api/mci/{a['id']}/casualties", json={"counts": {"RED": 500}}).status_code == 400
    for e in (a, b):
        c.post(f"/api/mci/{e['id']}/close")


def test_qr_is_readable_text(c):
    i = new(c, complaint="Chest pain")["id"]
    sign(c, i, "62 year old male allergic to penicillin. gave aspirin 300 mg oral at 10:42. bp 150/90, pulse 104. triage red")
    q = c.get(f"/api/incidents/{i}/qr").json()
    for want in ("Triage: RED", "62 y male", "Aspirin 300 mg", "BP 150/90", "ALLERGY: ", "penicillin"):
        assert want.lower() in q["text"].lower(), q["text"]
    assert "://" not in q["text"] and q["svg"].startswith("<")
    assert c.get(f"/api/incidents/{i}/pdf").content[:4] == b"%PDF"


def test_who_sees_what(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "1")
    with TestClient(app) as c:
        def login(u, p):
            c.post("/api/auth/logout")
            assert c.post("/api/auth/login", json={"user_id": u, "pin": p}).status_code == 200
        login("admin", "9090")
        everything = {x["id"] for x in c.get("/api/incidents").json()}
        assert everything == {r["id"] for r in db.q("SELECT id FROM incidents")}
        ev = c.post("/api/mci", json={"name": "Scope", "place": "X"}).json()
        cas = c.post(f"/api/mci/{ev['id']}/casualty", json={"triage": "RED"}).json()["incident"]["id"]
        login("emt07", "1080")
        assert all(x["crew"] == "EMT-07 R. Kumar" for x in c.get("/api/incidents").json())
        assert c.get(f"/api/incidents/{cas}").status_code == 200              # shared board while it is open
        assert c.get("/api/ledger/doses").status_code == 403
        login("edrao", "2020")
        assert all(x["destination"] == "Victoria Hospital" or x["handover_by"] == "Dr. A. Rao (ED)" for x in c.get("/api/incidents").json())
        login("admin", "9090")
        c.post(f"/api/mci/{ev['id']}/close")
        login("emt07", "1080")
        assert c.get(f"/api/incidents/{cas}").status_code == 404              # and not afterwards
        assert c.get(f"/api/incidents/{cas}/qr").status_code == 404
