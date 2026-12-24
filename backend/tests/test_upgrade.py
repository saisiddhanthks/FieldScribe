"""Role panels and per-incident access control, audit attacks, medical history, complex Copilot queries,
voice ID (speaker-locked dictation) and the desktop launcher's microphone grant."""
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import wave
from pathlib import Path

os.environ.setdefault("FIELDSCRIBE_DATA", tempfile.mkdtemp())

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app import asr, audit, db, services, voiceid  # noqa: E402
from app.nlp import history as HX  # noqa: E402
from app.nlp.ner import extract, normalise  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "voices.npz"


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "1")


def login(c, uid, pin):
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"user_id": uid, "pin": pin})
    assert r.status_code == 200, r.text
    return r.json()["user"]


def wav(x: np.ndarray, sr: int = 16000) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


# --------------------------------------------------------------------------------------------- access control

def test_each_role_gets_its_own_panel_and_scope(auth_on):
    with TestClient(app) as c:
        u = login(c, "emt07", "1080")
        assert u["home"] == "/shift" and "fleet" not in u["rights"] and "voice" in u["rights"]
        mine = c.get("/api/incidents").json()
        assert mine and all(i["crew"] == "EMT-07 R. Kumar" or i.get("mci_id") for i in mine)
        everyone = [r["id"] for r in db.q("SELECT id, crew FROM incidents WHERE crew != 'EMT-07 R. Kumar' AND mci_id IS NULL")]
        other = everyone[0]
        assert c.get(f"/api/incidents/{other}").status_code == 404           # not 403: existence isn't revealed
        assert c.get(f"/api/incidents/{other}/fhir").status_code == 404
        assert c.get(f"/api/incidents/{other}/pdf").status_code == 404
        assert c.get(f"/api/ledger?incident_id={other}").status_code == 404
        led = c.get("/api/ledger?limit=500").json()
        hidden = [b for b in led if b["incident_id"] == other]
        assert hidden and all(b.get("redacted") and "payload_raw" not in b for b in hidden)   # hashes stay, payload doesn't
        assert all(b["hash"] for b in hidden)
        for path in ("/api/analytics", "/api/eval", "/api/health/checks", "/api/admin/users"):
            assert c.get(path).status_code == 403, path
        inc = c.post("/api/incidents", json={"place": "Scope test", "crew": "EMT-12 S. Nair"}).json()
        assert inc["crew"] == "EMT-07 R. Kumar"                                # crew can't open incidents for others

        u = login(c, "edrao", "2020")
        assert u["home"] == "/handover" and u["hospital"] == "Victoria Hospital"
        ed = c.get("/api/incidents").json()
        assert ed and all(i["destination"] == "Victoria Hospital" or i.get("handover_by") == u["name"] for i in ed)
        jay = db.q1("SELECT id FROM incidents WHERE destination='Jayadeva Institute of Cardiology'")["id"]
        assert c.get(f"/api/incidents/{jay}").status_code == 404
        assert c.post(f"/api/incidents/{jay}/handover", json={}).status_code == 404
        assert c.post("/api/mci", json={"name": "x"}).status_code == 403
        assert c.get("/api/voice/status").status_code == 403
        assert c.post("/api/settings/online", json={"online": False}).status_code == 403

        login(c, "admin", "9090")
        assert len(c.get("/api/incidents").json()) == db.q1("SELECT COUNT(*) n FROM incidents")["n"]
        assert c.get("/api/analytics").status_code == 200


def test_copilot_cannot_read_other_crews_patients(auth_on):
    with TestClient(app) as c:
        login(c, "emt07", "1080")
        other = db.q1("SELECT id FROM incidents WHERE crew != 'EMT-07 R. Kumar' AND mci_id IS NULL")["id"]
        r = c.post("/api/agent/chat", json={"messages": [{"role": "user", "content": "what has been given so far?"}], "incident_id": other,
                                             "prefer": "offline"}).json()
        assert "not found" in r["reply"].lower() or "select" in r["reply"].lower()


def test_ed_needs_a_hospital(auth_on):
    with TestClient(app) as c:
        login(c, "admin", "9090")
        r = c.post("/api/admin/users", json={"id": "ednew", "name": "Dr. New", "role": "ed", "pin": "5831"})
        assert r.status_code == 400 and "hospital" in r.json()["detail"]
        assert c.post("/api/admin/users", json={"id": "ednew", "name": "Dr. New", "role": "ed", "pin": "5831", "hospital": "NIMHANS"}).status_code == 200


# --------------------------------------------------------------------------------------------- audit ledger

@pytest.mark.parametrize("mode,expect", [
    ("edit", "payload modified"), ("rehash", "signature invalid"), ("signer", "header modified"),
    ("delete", "missing"), ("truncate", "cut off the end"),
])
def test_every_attack_is_caught_and_restorable(monkeypatch, mode, expect):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    with TestClient(app) as c:
        assert c.get("/api/ledger/verify").json()["valid"]
        r = c.post(f"/api/ledger/tamper?mode={mode}").json()
        v = r["verify"]
        assert not v["valid"]
        assert any(expect in i for p in v["problems"] for i in p["issues"]), v["problems"]
        if mode == "rehash":   # the next block's link breaks too
            assert any("link" in i for p in v["problems"] for i in p["issues"])
        assert c.post("/api/ledger/restore").json()["verify"]["valid"]


def test_signer_is_sealed_in_new_blocks():
    blk = db.q1("SELECT * FROM ledger ORDER BY seq DESC LIMIT 1")
    assert blk["hv"] == 2
    h = audit.sha256(audit.canonical(audit.header(blk["seq"], blk["ts"], blk["incident_id"], blk["event_type"], blk["payload_hash"],
                                                  blk["prev_hash"], blk["signer"], 2)))
    assert h == blk["hash"]


# --------------------------------------------------------------------------------------------- medical history

def hx(text):
    h = HX.extract(normalise(text)); h.pop("spans"); return h


def test_history_conditions_meds_and_negatives():
    h = hx("62 year old male, known case of diabetes and hypertension on metformin 500 mg twice daily and amlodipine 5 mg. "
           "no h/o asthma. took ecosprin 300 mg at home before we arrived. smoker.")
    assert {c["name"] for c in h["conditions"]} == {"Diabetes mellitus", "Hypertension"}
    assert {m["name"] for m in h["medications"]} == {"Metformin", "Amlodipine"}
    assert h["pre_arrival"][0]["name"] == "Aspirin" and h["pre_arrival"][0]["dose"] == "300 mg"
    assert h["negatives"][0]["name"] == "Asthma" and "Smoker" in h["social"]
    # "no allergies, known diabetic": the negation does not jump across the comma to the next finding
    h = hx("no allergies, known diabetic on insulin")
    assert [c["name"] for c in h["conditions"]] == ["Diabetes mellitus"] and not h["negatives"]
    # the presenting problem is not past history
    assert not hx("asthma attack since morning, gave salbutamol nebulisation 5 mg")["conditions"]
    assert hx("28 weeks pregnant, g2p1")["conditions"][0]["weeks"] == 28


def test_home_medicines_are_never_logged_as_given():
    r = extract("known diabetic on metformin 500 mg bd and telma 40, takes ecosprin 75 daily. gave aspirin 300 mg chewed at 11:02")
    given = [e for e in r["entities"] if e["kind"] == "medication"]
    assert [e["fields"]["drug"]["value"] for e in given] == ["Aspirin"]
    assert given[0]["fields"]["dose"]["value"] == 300
    assert {m["name"] for m in r["patient"]["history"]["medications"]} >= {"Metformin", "Telmisartan", "Aspirin"}


def test_history_safety_checks():
    codes = lambda t, p=None: {a["code"] for a in extract(t, patient=p)["alerts"]}  # noqa: E731
    assert "NITRATE_PDE5" in codes("he takes viagra, took one last night. gave sorbitrate 5 mg sublingual")
    assert "PRE_ARRIVAL_DUPLICATE" in codes("took ecosprin 300 mg at home before we arrived. gave aspirin 300 mg oral")
    assert "ANTICOAG_TRAUMA" in codes("patient on warfarin, fell from stairs, head injury")
    # history said in an earlier record still protects a later one
    stored = {"history": {"medications": [{"name": "Sildenafil", "class": "PDE-5 inhibitor"}]}, "allergies": ["Diclofenac"]}
    assert {"NITRATE_PDE5"} <= codes("gave isosorbide dinitrate 5 mg sl", stored)
    assert "ALLERGY_CONFLICT" in codes("gave voveran 75 mg im", stored)


def test_history_is_merged_sealed_and_exported(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    with TestClient(app) as c:
        inc = c.post("/api/incidents", json={"place": "History test"}).json()
        ex = c.post("/api/extract", json={"text": "known asthmatic on budecort inhaler. gave salbutamol nebulisation 5 mg", "incident_id": inc["id"]}).json()
        s = c.post(f"/api/incidents/{inc['id']}/records", json={"final_text": "x", "entries": [dict(e, status="confirmed") for e in ex["entities"]],
                                                              "patient": ex["patient"]}).json()
        blk = db.q1("SELECT payload FROM ledger WHERE seq=?", (s["ledger"]["seq"],))
        assert "Asthma" in blk["payload"]                                  # history is part of the signed record
        r = c.post(f"/api/incidents/{inc['id']}/history", json={"statement": "also takes metoprolol 25 mg od"}).json()
        assert "Metoprolol" in r["summary"]
        # later care is checked against the stored history
        ex2 = c.post("/api/extract", json={"text": "gave voveran 75 mg im", "incident_id": inc["id"]}).json()
        assert any(a["code"] == "NSAID_ASTHMA" for a in ex2["alerts"])
        fh = c.get(f"/api/incidents/{inc['id']}/fhir").json()
        kinds = {e["resource"]["resourceType"] for e in fh["entry"]}
        assert {"Condition", "MedicationStatement"} <= kinds
        assert c.get(f"/api/incidents/{inc['id']}/pdf").status_code == 200
        bad = c.post(f"/api/incidents/{inc['id']}/history", json={"remove": ["Metoprolol"]})
        assert bad.status_code == 400                                      # a reason is required
        ok = c.post(f"/api/incidents/{inc['id']}/history", json={"remove": ["Metoprolol"], "reason": "relative corrected"}).json()
        assert "Metoprolol" not in ok["summary"]
        assert audit.verify()["valid"]


# --------------------------------------------------------------------------------------------- complex Copilot queries

def test_complex_message_is_split_into_jobs_and_questions_are_never_logged(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    from app.agent import agent, planner
    assert planner.care_only("gave aspirin 300 mg. should I give morphine 5 mg iv?") == "gave aspirin 300 mg."
    jobs = [j["job"] for j in planner.plan("known diabetic. gave gtn 0.4 mg sl. can I give aspirin? which hospital? when do I recheck vitals?", True)]
    assert jobs == ["history", "log", "med_check", "hospital", "timers"]
    with TestClient(app):
        inc = services.create_incident({"place": "MG Road", "lat": 12.975, "lng": 77.606})
        r = agent.chat([{"role": "user", "content":
                         "62 year old male chest pain, known diabetic on metformin, took ecosprin 300 mg at home. gave sorbitrate 5 mg sublingual at 10:40, "
                         "bp 150/90. can I give aspirin 300 mg? should I give morphine 5 mg iv? which hospital should we take him to?"}],
                       inc["id"], "EMT-07 R. Kumar", prefer="offline")
        reply = r["reply"]
        logged = [e["name"] for item in r["logged"] for e in item["entries"]]
        assert logged == ["Isosorbide dinitrate"]                          # aspirin and morphine were questions
        assert "already taken before arrival" in reply                      # aspirin answer uses the history
        assert "Morphine" in reply and "Take to" in reply
        assert "Metformin" in reply                                          # history noted
        names = [t["name"] for t in r["tool_calls"]]
        assert names.count("check_medication") == 2 and "choose_hospital" in names


# --------------------------------------------------------------------------------------------- voice ID

@pytest.fixture(scope="module")
def voices():
    z = np.load(FIX)
    return {k: z[k].astype(np.float32) for k in z.files}


def test_numpy_encoder_matches_reference_shape_and_norm(voices):
    e, parts = voiceid.embed(voices["a_test0"])
    assert e.shape == (256,) and abs(np.linalg.norm(e) - 1) < 1e-4 and (parts >= 0).all()


def test_enrol_and_tell_voices_apart(voices):
    a = voiceid.build_voiceprint([voices[f"a_enrol{i}"] for i in range(3)])
    b = voiceid.build_voiceprint([voices[f"b_enrol{i}"] for i in range(3)])
    assert a["ok"] and b["ok"] and len(a["conditions"]) == 4
    for k in ("a_test0", "a_test1"):
        e, _ = voiceid.embed(voices[k])
        assert voiceid.cosine(e, a["embedding"]) > voiceid.cosine(e, b["embedding"]) + 0.05
        assert voiceid.cosine(e, a["embedding"]) >= a["threshold"]
    bad = voiceid.build_voiceprint([voices["a_enrol0"][:8000]])
    assert not bad["ok"] and bad["problems"]


def test_filter_keeps_crew_and_drops_bystander(voices):
    a = voiceid.build_voiceprint([voices[f"a_enrol{i}"] for i in range(3)])
    gap = np.zeros(4000, np.float32)
    parts = [voices["a_test0"], gap, voices["b_talk0"] * 0.8, gap, voices["a_test1"], gap, voices["b_talk1"] * 0.8]
    x = np.concatenate(parts)
    lab = np.concatenate([np.full(len(p), t) for p, t in zip(parts, [1, 0, 2, 0, 1, 0, 2])])
    rng = np.random.default_rng(0)
    x = x + rng.normal(0, 0.003, len(x)).astype(np.float32)           # road hiss
    r = voiceid.filter_speakers(x, {"EMT-07 R. Kumar": a})
    keep = np.zeros(len(x), bool)
    for s in r["segments"]:
        if s["kept"]:
            keep[int(s["start"] * 16000):int(s["end"] * 16000)] = True
    assert keep[lab == 1].mean() > 0.6, r["segments"]
    assert keep[lab == 2].mean() < 0.2, r["segments"]
    assert r["kept_s"] > 0 and r["dropped_s"] > 0 and r["audio"].size < x.size


def test_voice_api_enrol_lock_and_delete(auth_on, voices, monkeypatch):
    heard = {}

    def fake_asr(audio, language="en", noise="auto", sample=None):
        heard["seconds"] = audio.size / 16000
        return {"text": "ondansetron 4 mg iv" if audio.size else "", "segments": [], "language": "en", "language_probability": 1,
                "audio_seconds": round(audio.size / 16000, 2), "elapsed_seconds": 0.01, "rtf": 0.01, "model": "fake", "compute_type": "int8"}
    monkeypatch.setattr(asr, "AVAILABLE", True)
    monkeypatch.setattr(asr, "transcribe_audio", fake_asr)
    with TestClient(app) as c:
        login(c, "emt07", "1080")
        r = c.post("/api/asr", files={"file": ("d.wav", wav(voices["a_test0"]), "audio/wav")}, data={"voice_lock": "1"})
        assert r.status_code == 409                                         # lock on but not enrolled: say so
        files = [("files", (f"p{i}.wav", wav(voices[f"a_enrol{i}"]), "audio/wav")) for i in range(3)]
        e = c.post("/api/voice/enroll", files=files)
        assert e.status_code == 200, e.text
        st = c.get("/api/voice/status").json()
        assert st["me"]["user_id"] == "emt07" and len(st["phrases"]) == 3
        ver = c.post("/api/voice/verify", files={"file": ("v.wav", wav(voices["a_test1"]), "audio/wav")}).json()
        assert ver["me"]["match"]
        mix = np.concatenate([voices["a_test0"], np.zeros(4000, np.float32), voices["b_talk0"], np.zeros(4000, np.float32), voices["b_talk1"]])
        out = c.post("/api/asr", files={"file": ("d.wav", wav(mix), "audio/wav")}, data={"voice_lock": "1"}).json()
        vl = out["voice_lock"]
        assert vl["speakers"] == ["EMT-07 R. Kumar"] and vl["dropped_s"] > 2
        assert heard["seconds"] < len(mix) / 16000 * 0.75                   # Whisper never heard the bystander
        plain = c.post("/api/asr", files={"file": ("d.wav", wav(mix), "audio/wav")}).json()
        assert "voice_lock" not in plain
        led = db.q1("SELECT payload FROM ledger WHERE event_type='VOICE_ENROLLED' ORDER BY seq DESC LIMIT 1")["payload"]
        assert "voiceprint_sha256" in led and "embedding" not in led       # the ledger never holds the voice itself
        assert c.delete("/api/voice/me").status_code == 200
        assert c.get("/api/voice/status").json()["me"] is None


def test_wav_decode_resamples_any_rate():
    x = np.sin(2 * np.pi * 440 * np.arange(48000) / 48000).astype(np.float32) * 0.5
    y = voiceid.decode(wav(x, 48000))
    assert abs(len(y) - 16000) <= 2 and 0.3 < np.abs(y).max() < 0.6


# --------------------------------------------------------------------------------------------- desktop launcher

def _launcher():
    p = Path(__file__).resolve().parents[2] / "FieldScribe.pyw"
    loader = importlib.machinery.SourceFileLoader("fs_launcher", str(p))
    spec = importlib.util.spec_from_loader("fs_launcher", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_launcher_grants_mic_to_its_own_window_only(tmp_path):
    m = _launcher()
    prof = tmp_path / "window"
    (prof / "Default").mkdir(parents=True)
    origin = f"http://127.0.0.1:{m.PORT}"
    (prof / "Default" / "Preferences").write_text(json.dumps({
        "browser": {"keep": 1},
        "profile": {"content_settings": {"exceptions": {
            "media_stream_mic": {f"{origin},*": {"setting": 2}},                        # blocked earlier
            "permission_autoblocking_data": {f"{origin},*": {"dismiss_count": 3}},       # embargo after dismissals
            "media_stream_camera": {"https://other.example,*": {"setting": 1}}}}}}))
    assert m.grant_microphone(prof)
    d = json.loads((prof / "Default" / "Preferences").read_text())
    exc = d["profile"]["content_settings"]["exceptions"]
    assert exc["media_stream_mic"][f"{origin},*"]["setting"] == 1
    assert exc["media_stream_mic"][f"http://localhost:{m.PORT},*"]["setting"] == 1
    assert f"{origin},*" not in exc["permission_autoblocking_data"]
    assert d["browser"]["keep"] == 1 and "https://other.example,*" in exc["media_stream_camera"]   # nothing else changed
    assert set(exc["media_stream_mic"]) == {f"{origin},*", f"http://localhost:{m.PORT},*"}
    fresh = tmp_path / "new"
    assert m.grant_microphone(fresh) and (fresh / "Default" / "Preferences").exists()


def test_mic_health_endpoint(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    with TestClient(app) as c:
        r = c.get("/api/device/mic").json()
        assert "windows_blocked" in r
        chk = {i["key"]: i for i in c.get("/api/health/checks").json()["items"]}
        assert "mic" in chk and "voiceid" in chk
