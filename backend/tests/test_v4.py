"""v4: the step between voice recognition and the record, the speech engine around MedASR, noise filtering, and the phone app's engine."""
import os
import tempfile

os.environ.setdefault("FIELDSCRIBE_DATA", tempfile.mkdtemp())

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import denoise, hearing, isolate, medasr, services  # noqa: E402
from app.main import app  # noqa: E402
from app.nlp import voicetext as VT  # noqa: E402
from app.nlp.ner import extract  # noqa: E402


def meds(t):
    return [{k: v.get("value") for k, v in e["fields"].items()} | {"src": e["fields"]["drug"]["source"], "crit": [f["code"] for f in e["flags"] if f["level"] == "critical"]}
            for e in extract(t)["entities"] if e["kind"] == "medication"]


def vit(t):
    return {v["name"]: v["value"] for v in extract(t)["vitals"]}


@pytest.mark.parametrize("said,want", [
    ("one forty", "140"), ("ninety six", "96"), ("one oh five", "105"), ("one hundred and ten", "110"), ("one hundred ten", "110"), ("two hundred and fifty", "250"),
    ("zero point five", "0.5"), ("point five", "0.5"), ("twenty two point seven five", "22.75"), ("three hundred", "300"), ("one thousand", "1000"),
    ("one thousand five hundred", "1500"), ("one thousand five hundred and fifty", "1550"), ("five thousand", "5000"), ("one one two", "112"), ("nine four", "94"), ("fifty", "50"), ("one twelve", "112")])
def test_spoken_numbers(said, want):
    assert VT.number(said.split()) == [want]


@pytest.mark.parametrize("said,want", [("ten forty two", "10:42"), ("eleven oh two", "11:02"), ("twenty two thirty", "22:30"), ("fourteen hundred", "14:00"),
                                       ("twenty thirty", "20:30"), ("two oh eight", "02:08"), ("ten ten", "10:10"), ("twenty five", None), ("ninety six", None)])
def test_spoken_clock(said, want):
    assert VT.clock(said.split()) == want


def test_vitals_said_in_words_are_not_misread():
    """v3 turned 'one forty over ninety' into 41/90 and 'one thirty two' into 33."""
    v = vit("Blood pressure one forty over ninety, pulse one thirty two, S P O two ninety four percent, G C S eight, G R B S fifty four.")
    assert v["bp"] == "140/90" and v["hr"] == 132 and v["spo2"] == 94 and v["gcs"] == 8 and v["glucose"] == 54


@pytest.mark.parametrize("heard,drug,dose,unit,route,time", [
    ("Amiodron 300 mg IV after third shock.", "Amiodarone", 300, "mg", "IV", None),
    ("Trinkceamic acid 1 g IV given at 9:40.", "Tranexamic acid", 1, "g", "IV", "09:40"),
    ("Oxyussin 10 units I am given at 2:08 after delivery of baby.", "Oxytocin", 10, "units", "IM", "02:08")])
def test_misheard_medicine_is_matched_by_sound_and_held_for_a_check(heard, drug, dose, unit, route, time):
    m = meds(heard)[0]
    assert (m["drug"], m["dose"], m["unit"], m["route"], m["time"]) == (drug, dose, unit, route, time)
    assert m["src"] == "exact" or m["crit"] or m["src"] == "fuzzy"          # a guess is never presented as certain


@pytest.mark.parametrize("heard,drug", [("Dye's up and 5mg of e at 2230.", "Diazepam"), ("The Klevnak 75mg intramuscular at 1745", "Diclofenac")])
def test_a_badly_garbled_name_is_asked_about_not_guessed(heard, drug):
    e = next(e for e in extract(heard)["entities"] if e["kind"] == "medication")
    assert e["fields"]["drug"]["source"] == "unknown" and drug in e["candidates"]


def test_a_dose_is_never_dropped_silently():
    m = meds("Gave zubrowka 40 mg iv at 10:15.")
    assert len(m) == 1 and m[0]["src"] == "unknown" and "UNKNOWN_DRUG" in m[0]["crit"] and m[0]["dose"] == 40


@pytest.mark.parametrize("t", ["Urine output 200 ml.", "Vomited about 100 ml of blood.", "Weight 60 kg, no complaints.", "Patient allergic to penicillin.",
                               "Shocked at 200 joules, CPR continued.", "Takes metformin 500 mg twice daily at home."])
def test_ordinary_numbers_do_not_become_medicines(t):
    assert not [m for m in meds(t) if m["src"] in ("sound", "unknown")]


def test_known_medicines_are_untouched_by_the_sound_matcher():
    m = meds("Gave aspirin 300 mg oral at 10:42, started IV normal saline 500 ml, oxygen 4 litres by mask.")
    assert [x["drug"] for x in m] == ["Aspirin", "Normal saline", "Oxygen"] and all(x["src"] not in ("sound", "unknown") for x in m)


def test_tokens_label_every_part():
    r = extract("Gave aspirin three hundred milligrams orally at ten forty two, pulse ninety six.")
    got = {t["l"]: t["t"] for t in r["tokens"]}
    assert got["DRUG"] == "aspirin" and got["DOSE"].startswith("300") and got["ROUTE"] == "orally" and "10:42" in got["TIME"] and "96" in got["VITAL"]
    assert any(x["to"] == "300" for x in r["repairs"])


def test_an_unnamed_medicine_cannot_be_signed(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    with TestClient(app) as c:
        i = c.post("/api/incidents", json={"complaint": "Test"}).json()["id"]
        r = c.post("/api/extract", json={"text": "Gave zubrowka 40 mg iv.", "incident_id": i}).json()
        ents = [{**e, "status": "confirmed"} for e in r["entities"]]
        bad = c.post(f"/api/incidents/{i}/records", json={"final_text": r["input"], "entries": ents})
        assert bad.status_code == 422 and "Choose the medicine" in bad.json()["detail"]
        ents[0]["fields"]["drug"] = {"value": "Furosemide", "confidence": 1, "source": "emt"}
        ok = c.post(f"/api/incidents/{i}/records", json={"final_text": r["input"], "entries": ents})
        assert ok.status_code == 200


# ----------------------------------------------------------------- speech engine

def test_features_and_padding():
    x = np.sin(np.arange(16000) * 0.2).astype(np.float32) * 0.3
    f = medasr.features(medasr.pad(x))
    assert f.shape[1] == 128 and np.isfinite(f).all() and abs(f.shape[0] - 218) <= 2


def _logits(pieces, v, other=None):
    """Frames that spell the given word pieces, each followed by a blank; `other` adds a near-tie rival at a position."""
    out = []
    for k, p in enumerate(pieces):
        row = np.full(512, -12.0, np.float32)
        row[v.index(p)] = 0.0
        if other and k in other:
            row[v.index(other[k][0])] = other[k][1]
        blank = np.full(512, -12.0, np.float32)
        blank[0] = 0.0
        out += [row, blank]
    return np.stack(out)


def test_drug_list_breaks_a_near_tie():
    v = medasr.vocab()
    word, seg = " ondansetron", []
    while word:
        p = max((x for x in v if x and word.startswith(x)), key=len)
        seg.append(p)
        word = word[len(p):]
    k = next(i for i in range(1, len(seg)) if seg[i].isalpha())
    rival = next(x for x in v if x.isalpha() and len(x) == len(seg[k]) and x != seg[k])
    lg = _logits(seg, v)
    lg[2 * k, v.index(rival)], lg[2 * k, v.index(seg[k])] = 0.0, -0.4       # the wrong piece is slightly likelier
    assert "ondansetron" not in medasr.greedy(lg) and medasr.beam(lg)[0][0] == "ondansetron"


def test_close_numbers_are_reported_and_equal_times_are_not():
    assert medasr.unsure_numbers([("dose 15 mg", 0.0), ("dose 50 mg", -0.3)]) == [{"heard": "15", "or": ["50"]}]
    assert medasr.unsure_numbers([("at 9:40", 0.0), ("at 09:40", -0.1), ("at 940", -0.2)]) == []


def test_long_dictation_is_cut_at_a_pause():
    x = np.random.default_rng(0).normal(0, 0.1, 16000 * 40).astype(np.float32)
    x[16000 * 24:16000 * 25] = 0
    c = medasr.chunks(x)
    assert len(c) == 2 and 24.0 <= len(c[0]) / 16000 <= 25.0 and sum(map(len, c)) == len(x)


def test_noise_filter_reduces_noise_and_keeps_length():
    if not denoise.available():
        pytest.skip("onnxruntime not installed")
    n = np.random.default_rng(1).normal(0, 0.05, 32000).astype(np.float32)
    y = denoise.enhance(n)
    assert len(y) == len(n) and np.sqrt((y[4000:] ** 2).mean()) < 0.3 * np.sqrt((n ** 2).mean())
    assert np.abs(denoise.istft(denoise.stft(n), len(n)) - n)[600:-600].max() < 1e-4


def test_quiet_recordings_skip_the_filters():
    x = np.zeros(32000, np.float32)
    x[8000:16000] = np.sin(np.arange(8000) * 0.3) * 0.3
    x += np.random.default_rng(2).normal(0, 1e-4, 32000).astype(np.float32)
    assert [n for n, _ in hearing.versions(x)[0]] == ["as recorded"]
    assert [n for n, _ in hearing.versions(x, "off")[0]] == ["as recorded"]


def test_voice_sample_is_always_three_seconds():
    assert len(isolate.loudest(np.ones(8000, np.float32))) == isolate.SAMPLE
    x = np.zeros(16000 * 10, np.float32)
    x[16000 * 5:16000 * 8] = 0.5
    assert isolate.loudest(x).min() == 0.5


def test_autosync_step_sends_without_threads(monkeypatch):
    monkeypatch.setenv("FIELDSCRIBE_AUTH", "0")
    monkeypatch.delenv("FIELDSCRIBE_HUB_URL", raising=False)
    with TestClient(app) as c:
        c.post("/api/settings/online", json={"online": True})
        c.post("/api/incidents", json={"complaint": "Sync"})
        services.autosync_step()
        assert c.get("/api/sync").json()["queued"] == 0
