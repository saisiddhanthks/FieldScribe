"""
Tamper-evident audit ledger.

Each event is appended as a block:
    payload_hash = SHA-256(canonical_json(payload))
    hash         = SHA-256(canonical_json({seq, ts, incident_id, event_type, payload_hash, prev_hash, signer, v}))
    signature    = Ed25519_sign(device_key, hash)
Changing any historical payload breaks its payload_hash; changing any header (including who signed) breaks its
hash; re-hashing an edited block breaks its signature and the link from the next block; deleting a block leaves a
gap and a broken link; cutting blocks off the end is caught by the signed head checkpoint kept outside the
database. `verify()` replays the whole chain and says exactly which check failed at which block.
Blocks written before header v2 (no signer in the hash) still verify with the v1 rule.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

from . import db

GENESIS = "0" * 64
KEY_DIR = Path(os.environ.get("FIELDSCRIBE_KEYS", db.DATA_DIR / "keys"))


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _load_key() -> Ed25519PrivateKey:
    KEY_DIR.mkdir(parents=True, exist_ok=True)
    p = KEY_DIR / "device_ed25519.pem"
    if p.exists():
        return serialization.load_pem_private_key(p.read_bytes(), password=None)
    k = Ed25519PrivateKey.generate()
    p.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    try:
        os.chmod(p, 0o600)
    except Exception:
        pass
    return k


_KEY: Ed25519PrivateKey | None = None


def key() -> Ed25519PrivateKey:
    global _KEY
    if _KEY is None:
        _KEY = _load_key()
    return _KEY


def public_key_b64() -> str:
    raw = key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def key_id() -> str:
    return sha256(base64.b64decode(public_key_b64()))[:16]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


HEADER_V = 2


def header(seq, ts, incident_id, event_type, payload_hash, prev_hash, signer=None, v: int | None = None) -> dict:
    h = {"seq": seq, "ts": ts, "incident_id": incident_id, "event_type": event_type,
         "payload_hash": payload_hash, "prev_hash": prev_hash}
    if v and v >= 2:
        h.update({"signer": signer, "v": v})
    return h


def _checkpoint_file() -> Path:
    return KEY_DIR / "ledger_head.json"


def _write_checkpoint(seq: int, h: str) -> None:
    """Signed note of the newest block, kept outside the database: cutting blocks off the end of the chain is then
    detectable (the hub keeps the same head at every sync)."""
    try:
        body = {"seq": seq, "hash": h, "at": now_iso()}
        sig = base64.b64encode(key().sign(canonical(body))).decode()
        KEY_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _checkpoint_file().with_suffix(".tmp")
        tmp.write_text(json.dumps({**body, "signature": sig, "key_id": key_id()}))
        os.replace(tmp, _checkpoint_file())
    except OSError:
        pass


def clear_checkpoint() -> None:
    try:
        _checkpoint_file().unlink()
    except OSError:
        pass


def checkpoint() -> dict | None:
    f = _checkpoint_file()
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text())
        body = {k: d[k] for k in ("seq", "hash", "at")}
        key().public_key().verify(base64.b64decode(d["signature"]), canonical(body))
        return {**body, "valid": True}
    except Exception:
        return {"valid": False}


def append(event_type: str, incident_id: str | None, payload: dict, signer: str, ts: str | None = None, con=None) -> dict:
    def _do(c):
        last = c.execute("SELECT seq, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        seq = (last["seq"] + 1) if last else 1
        prev = last["hash"] if last else GENESIS
        t = ts or now_iso()
        ph = sha256(canonical(payload))
        h = sha256(canonical(header(seq, t, incident_id, event_type, ph, prev, signer, HEADER_V)))
        sig = base64.b64encode(key().sign(bytes.fromhex(h))).decode()
        c.execute("INSERT INTO ledger(seq,ts,incident_id,event_type,payload,payload_hash,prev_hash,hash,signature,signer,key_id,hv)"
                  " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (seq, t, incident_id, event_type, canonical(payload).decode(), ph, prev, h, sig, signer, key_id(), HEADER_V))
        _write_checkpoint(seq, h)
        return {"seq": seq, "hash": h, "prev_hash": prev, "ts": t, "signature": sig}
    if con is not None:
        return _do(con)
    with db.tx() as c:
        return _do(c)


_FIELDS = ("drug", "procedure", "dose", "unit", "route", "time", "rate", "device", "site", "energy")


def signed_entries(rows: list[dict]) -> dict[str, dict]:
    """Replay the chain: what every clinical entry must say according to the signed blocks. {entry_id: {seq, fields, status}}"""
    out: dict[str, dict] = {}
    for r in rows:
        if r["event_type"] not in ("RECORD_SIGNED", "ENTRY_AMENDED", "ENTRY_VOIDED"):
            continue
        p = db.jload(r["payload"], {}) or {}
        if r["event_type"] == "RECORD_SIGNED":
            for e in p.get("entries", []):
                out[e["id"]] = {"seq": r["seq"], "name": e.get("name"), "fields": dict(e.get("fields") or {}), "status": e.get("status")}
        elif r["event_type"] == "ENTRY_AMENDED" and p.get("original") in out:
            old = out[p["original"]]
            f = dict(old["fields"])
            f.update({k: v.get("to") for k, v in (p.get("changes") or {}).items()})
            out[p["replacement"]] = {"seq": r["seq"], "name": p.get("name"), "fields": f, "status": p.get("status")}
            old["status"] = "superseded"
        elif r["event_type"] == "ENTRY_VOIDED" and p.get("entry") in out:
            out[p["entry"]]["status"] = "voided"
    return out


def _n(x):
    return f"{x:g}" if isinstance(x, float) else x


def record_mismatches(rows: list[dict]) -> dict[int, list[str]]:
    """Compare the patient record people read with what was signed. Catches someone editing the record itself and leaving the
    ledger alone, which a hash chain on its own can never notice."""
    want = signed_entries(rows)
    bad: dict[int, list[str]] = {}
    seen = set()
    for e in db.q("SELECT id, name, payload, status FROM entries"):
        w = want.get(e["id"])
        seen.add(e["id"])
        if not w:
            continue                         # its block is missing: the chain checks above already report that
        have = db.jload(e["payload"], {}) or {}
        for k in _FIELDS:
            a, b = have.get(k), w["fields"].get(k)
            if a in ("", None) and b in ("", None):
                continue
            if a != b:
                bad.setdefault(w["seq"], []).append(f"patient record altered: {w['name']} {k} shows {_n(a)}, but {_n(b)} was signed")
        if w["status"] and e["status"] != w["status"]:
            bad.setdefault(w["seq"], []).append(f"patient record altered: {w['name']} shows {e['status']}, but {w['status']} was signed")
    for eid, w in want.items():
        if eid not in seen:
            bad.setdefault(w["seq"], []).append(f"patient record altered: {w['name']} was signed but has been removed from the record")
    return bad


def verify(incident_id: str | None = None, detail: bool = False) -> dict:
    """Replay the chain. Per block: payload hash, header hash, Ed25519 signature, link to the previous block and an
    unbroken sequence; then the signed head checkpoint (blocks cut off the end)."""
    rows = db.q("SELECT * FROM ledger ORDER BY seq")
    pub: Ed25519PublicKey = key().public_key()
    prev = GENESIS
    prev_seq = 0
    altered = record_mismatches(rows)
    problems = []
    checks = []
    for r in rows:
        ph = sha256(r["payload"].encode())
        issues = []
        c = {"seq": r["seq"], "payload": ph == r["payload_hash"], "link": r["prev_hash"] == prev, "order": r["seq"] == prev_seq + 1}
        if not c["order"]:
            issues.append(f"blocks #{prev_seq + 1}{'' if r['seq'] - prev_seq == 2 else '-#' + str(r['seq'] - 1)} missing (sequence gap)")
        if not c["payload"]:
            issues.append("payload modified (payload hash mismatch)")
        if not c["link"]:
            issues.append("chain link broken (prev_hash does not match the previous block)")
        h = sha256(canonical(header(r["seq"], r["ts"], r["incident_id"], r["event_type"], r["payload_hash"], r["prev_hash"],
                                    r.get("signer"), r.get("hv"))))
        c["header"] = h == r["hash"]
        if not c["header"]:
            issues.append("block header modified (hash mismatch)")
        try:
            pub.verify(base64.b64decode(r["signature"]), bytes.fromhex(r["hash"]))
            c["signature"] = True
        except (InvalidSignature, ValueError):
            c["signature"] = False
            issues.append("signature invalid (block re-written without the device key)")
        c["record"] = r["seq"] not in altered
        issues += altered.get(r["seq"], [])
        if issues:
            problems.append({"seq": r["seq"], "event_type": r["event_type"], "incident_id": r["incident_id"], "issues": issues})
        if detail:
            checks.append(c)
        prev = r["hash"]
        prev_seq = r["seq"]
    cp = checkpoint()
    truncated = None
    if cp and cp.get("valid") and cp["seq"] > prev_seq:
        truncated = {"expected_seq": cp["seq"], "last_seq": prev_seq, "missing": cp["seq"] - prev_seq}
        problems.append({"seq": prev_seq + 1, "event_type": "CHAIN_END", "incident_id": None,
                         "issues": [f"{cp['seq'] - prev_seq} block(s) cut off the end (signed head says #{cp['seq']})"]})
    elif cp and cp.get("valid") and cp["seq"] == prev_seq and rows and cp["hash"] != rows[-1]["hash"]:
        problems.append({"seq": prev_seq, "event_type": rows[-1]["event_type"], "incident_id": rows[-1]["incident_id"],
                         "issues": ["newest block replaced (does not match the signed head)"]})
    scoped = [p for p in problems if incident_id is None or p["incident_id"] == incident_id]
    out = {
        "valid": not problems,
        "scope_valid": not scoped,
        "blocks": len(rows),
        "head": rows[-1]["hash"] if rows else GENESIS,
        "problems": problems,
        "first_bad_seq": min(p["seq"] for p in problems) if problems else None,
        "truncated": truncated,
        "checkpoint": {"seq": cp["seq"], "at": cp["at"]} if cp and cp.get("valid") else None,
        "key_id": key_id(),
        "algorithm": "SHA-256 hash chain + Ed25519 signatures",
        "verified_at": now_iso(),
    }
    if detail:
        out["checks"] = checks
    return out


ATTACKS = {
    "edit": "Change a signed dose (x10) straight in the database",
    "record": "Change a dose in the patient record and leave the ledger alone",
    "rehash": "Change a dose and recompute its hashes to cover the tracks",
    "signer": "Change who signed a block",
    "delete": "Delete a signed block from the middle of the chain",
    "truncate": "Cut the newest blocks off the end of the chain",
}


def _target(c, seq):
    """The block to attack: the one asked for, else the newest signed record that has a dose and is not the very last
    block (so the broken link to the next block is visible too)."""
    if seq:
        return c.execute("SELECT * FROM ledger WHERE seq=?", (seq,)).fetchone()
    last = (c.execute("SELECT MAX(seq) m FROM ledger").fetchone() or {"m": 0})["m"]
    rows = c.execute("SELECT * FROM ledger WHERE event_type='RECORD_SIGNED' ORDER BY seq DESC LIMIT 40").fetchall()
    for r in rows:
        if r["seq"] == last:
            continue
        try:
            p = json.loads(r["payload"])
        except ValueError:
            continue
        if any(isinstance((e.get("fields") or {}).get("dose"), (int, float)) for e in p.get("entries", [])):
            return r
    return rows[0] if rows else None


def _backup(c, row):
    c.execute("CREATE TABLE IF NOT EXISTS tamper_rows (seq INTEGER PRIMARY KEY, row TEXT)")
    c.execute("INSERT OR IGNORE INTO tamper_rows(seq,row) VALUES(?,?)", (row["seq"], json.dumps(dict(row))))


def signed_doses(limit: int = 80) -> list[dict]:
    """Every signed dose a drill can attack, newest first."""
    rows = db.q("SELECT l.seq, l.ts, l.payload, l.incident_id, i.dispatch_id FROM ledger l LEFT JOIN incidents i ON i.id=l.incident_id "
                "WHERE l.event_type='RECORD_SIGNED' ORDER BY l.seq DESC LIMIT 200")
    live = {r["id"] for r in db.q("SELECT id FROM entries WHERE status='confirmed'")}
    out = []
    for r in rows:
        for e in (db.jload(r["payload"], {}) or {}).get("entries", []):
            f = e.get("fields") or {}
            if isinstance(f.get("dose"), (int, float)) and e["id"] in live:
                out.append({"seq": r["seq"], "entry_id": e["id"], "name": e.get("name"), "dose": f["dose"], "unit": f.get("unit"), "time": f.get("time"),
                            "ts": r["ts"], "incident_id": r["incident_id"], "dispatch_id": r["dispatch_id"]})
    return out[:limit]


def tamper(seq: int | None = None, mode: str = "edit", entry_id: str | None = None, dose: float | None = None) -> dict:
    """Demo only: change history the way an insider with database access might, so verification can catch it."""
    if mode not in ATTACKS:
        return {"ok": False, "error": f"unknown attack {mode}"}
    if mode in ("edit", "record", "rehash") and not entry_id:
        doses = [d for d in signed_doses() if seq is None or d["seq"] == seq]
        if not doses:
            return {"ok": False, "error": "No signed dose to attack yet. Sign a record that has a drug dose first."}
        last = (db.q1("SELECT MAX(seq) m FROM ledger") or {}).get("m")
        entry_id = next((d for d in doses if d["seq"] != last), doses[0])["entry_id"]
    if entry_id:
        hit = next((d for d in signed_doses(2000) if d["entry_id"] == entry_id), None)
        if not hit:
            return {"ok": False, "error": "That dose is not in a signed record"}
        seq = hit["seq"]
        dose = hit["dose"] * 10 if dose is None else float(dose)
        if dose == hit["dose"]:
            return {"ok": False, "error": f"Enter a dose different from the signed one ({hit['dose']:g} {hit['unit'] or ''})"}
    db.set_setting("drill", str(int(db.setting("drill", "0") or 0) + 1))
    with db.tx() as c:
        row = _target(c, seq)
        if not row:
            return {"ok": False, "error": "no block to tamper"}
        row = dict(row)
        if mode == "truncate":
            tail = c.execute("SELECT * FROM ledger ORDER BY seq DESC LIMIT 2").fetchall()
            for t in tail:
                _backup(c, t)
                c.execute("DELETE FROM ledger WHERE seq=?", (t["seq"],))
            return {"ok": True, "mode": mode, "seq": min(t["seq"] for t in tail), "change": f"deleted blocks #{', #'.join(str(t['seq']) for t in reversed(tail))}"}
        if mode == "delete":
            if row["seq"] == c.execute("SELECT MAX(seq) m FROM ledger").fetchone()["m"]:
                row = dict(c.execute("SELECT * FROM ledger WHERE seq < ? ORDER BY seq DESC LIMIT 1", (row["seq"],)).fetchone() or row)
            _backup(c, row)
            c.execute("DELETE FROM ledger WHERE seq=?", (row["seq"],))
            return {"ok": True, "mode": mode, "seq": row["seq"], "change": f"deleted block #{row['seq']} ({row['event_type'].lower().replace('_', ' ')})"}
        _backup(c, row)
        if mode == "signer":
            c.execute("UPDATE ledger SET signer=? WHERE seq=?", ("Someone Else", row["seq"]))
            return {"ok": True, "mode": mode, "seq": row["seq"], "change": f"signer '{row['signer']}' -> 'Someone Else'"}
        payload = json.loads(row["payload"])
        item = next(e for e in payload["entries"] if e["id"] == entry_id)
        old = item["fields"]["dose"]
        change = f"{item.get('name')} {old:g} {item['fields'].get('unit') or ''} changed to {dose:g} {item['fields'].get('unit') or ''}"
        extra = {"entry_id": entry_id, "name": item.get("name"), "unit": item["fields"].get("unit"), "before": old, "after": dose, "incident_id": row["incident_id"]}
        item["fields"]["dose"] = dose
        # the dose people read on the incident page is changed too, exactly as an insider would want
        if mode in ("record", "edit", "rehash"):
            ent = c.execute("SELECT payload FROM entries WHERE id=?", (entry_id,)).fetchone()
            c.execute("CREATE TABLE IF NOT EXISTS tamper_entries (id TEXT PRIMARY KEY, payload TEXT)")
            c.execute("INSERT OR IGNORE INTO tamper_entries(id,payload) VALUES(?,?)", (entry_id, ent["payload"]))
            c.execute("UPDATE entries SET payload=? WHERE id=?", (json.dumps({**json.loads(ent["payload"]), "dose": dose}), entry_id))
        if mode == "record":
            return {"ok": True, "mode": mode, "seq": row["seq"], "change": change + " in the patient record", **extra}
        raw = canonical(payload).decode()
        if mode == "edit":
            c.execute("UPDATE ledger SET payload=? WHERE seq=?", (raw, row["seq"]))
        else:  # rehash: a careful attacker recomputes both hashes, but cannot sign without the device's private key
            ph = sha256(raw.encode())
            h = sha256(canonical(header(row["seq"], row["ts"], row["incident_id"], row["event_type"], ph, row["prev_hash"],
                                        row.get("signer"), row.get("hv"))))
            c.execute("UPDATE ledger SET payload=?, payload_hash=?, hash=? WHERE seq=?", (raw, ph, h, row["seq"]))
            change += ", hashes recomputed"
    return {"ok": True, "mode": mode, "seq": row["seq"], "change": change, **extra}


def restore() -> dict:
    db.set_setting("drill", str(int(db.setting("drill", "0") or 0) + 1))
    with db.tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS tamper_rows (seq INTEGER PRIMARY KEY, row TEXT)")
        n = 0
        for r in c.execute("SELECT * FROM tamper_backup").fetchall():      # drills from older versions
            c.execute("UPDATE ledger SET payload=? WHERE seq=?", (r["payload"], r["seq"]))
            n += 1
        c.execute("DELETE FROM tamper_backup")
        for r in c.execute("SELECT * FROM tamper_rows ORDER BY seq").fetchall():
            row = json.loads(r["row"])
            cols = [k for k in row if k in ("seq", "ts", "incident_id", "event_type", "payload", "payload_hash", "prev_hash", "hash",
                                             "signature", "signer", "key_id", "hv")]
            c.execute(f"INSERT OR REPLACE INTO ledger({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(row[k] for k in cols))
            n += 1
        c.execute("DELETE FROM tamper_rows")
        c.execute("CREATE TABLE IF NOT EXISTS tamper_entries (id TEXT PRIMARY KEY, payload TEXT)")
        for r in c.execute("SELECT * FROM tamper_entries").fetchall():
            c.execute("UPDATE entries SET payload=? WHERE id=?", (r["payload"], r["id"]))
            n += 1
        c.execute("DELETE FROM tamper_entries")
    return {"ok": True, "restored": n}
