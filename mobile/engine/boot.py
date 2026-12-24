"""
FieldScribe inside the phone.

The same FastAPI backend that runs on the ambulance laptop runs here on WebAssembly Python, in a background worker of the app. There is no
server and no network: the screens' requests are handed straight to the app object, and the database is a file in the app's own storage.
Phones have no threads for Python and no Ollama, so those parts are switched off below.
"""
import asyncio
import functools
import inspect
import json
import os
import sys
import threading

DATA = "/data"
os.environ.update(FIELDSCRIBE_DATA=DATA, FIELDSCRIBE_ENV=DATA + "/.env", FIELDSCRIBE_PHONE="1", FIELDSCRIBE_NER_MODE="rules")
sys.path.insert(0, "/app")


class _NoThread(threading.Thread):
    def start(self):
        pass                                        # background jobs are driven by tick() instead


threading.Thread = _NoThread


async def _inline(func, *args, **kw):
    kw.pop("limiter", None); kw.pop("abandon_on_cancel", None); kw.pop("cancellable", None)
    return func(*args)

import hashlib  # noqa: E402

if not hasattr(hashlib, "scrypt"):                  # this Python is built without OpenSSL; the cryptography package has the same function
    def _scrypt(password, *, salt, n, r, p, maxmem=0, dklen=64):
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
        return Scrypt(salt=salt, length=dklen, n=n, r=r, p=p).derive(password)
    hashlib.scrypt = _scrypt

import anyio.to_thread  # noqa: E402
anyio.to_thread.run_sync = _inline


async def _pool(func, *args, **kw):
    return func(*args, **kw)

import starlette.concurrency as _sc  # noqa: E402
_sc.run_in_threadpool = _pool
import fastapi.concurrency as _fc, fastapi.routing as _fr, fastapi.dependencies.utils as _fd  # noqa: E402,E401
for _m in (_fc, _fr, _fd):
    if hasattr(_m, "run_in_threadpool"):
        _m.run_in_threadpool = _pool

from app import main  # noqa: E402

COOKIE_FILE = DATA + "/session"
_cookie = open(COOKIE_FILE).read() if os.path.exists(COOKIE_FILE) else ""


async def start():
    for h in main.app.router.on_startup:
        r = h()
        if inspect.isawaitable(r):
            await r


async def call(method: str, url: str, headers: dict, body: bytes):
    """One request through the app: (status, headers, bytes)."""
    global _cookie
    path, _, q = url.partition("?")
    from urllib.parse import unquote
    hs = [(k.lower().encode(), str(v).encode()) for k, v in headers.items() if k.lower() not in ("cookie", "accept-encoding")]
    hs.append((b"host", b"phone"))
    if _cookie:
        hs.append((b"cookie", _cookie.encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "https", "path": unquote(path),
             "raw_path": path.encode(), "query_string": q.encode(), "headers": hs, "client": ("127.0.0.1", 1), "server": ("phone", 443), "root_path": ""}
    sent, out, done = False, {"status": 500, "headers": []}, []

    async def receive():
        nonlocal sent
        if sent:
            await asyncio.sleep(3600)
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(m):
        if m["type"] == "http.response.start":
            out.update(status=m["status"], headers=m["headers"])
        elif m["type"] == "http.response.body":
            done.append(bytes(m.get("body", b"")))
    await main.app(scope, receive, send)
    h = {}
    for k, v in out["headers"]:
        k, v = k.decode().lower(), v.decode("latin-1")
        if k == "set-cookie":
            pair = v.split(";")[0]
            if pair.startswith("fs_token="):
                _cookie = "" if pair == "fs_token=" or pair == 'fs_token=""' or "max-age=0" in v.lower() else pair
                with open(COOKIE_FILE, "w") as f:
                    f.write(_cookie)
            continue
        h[k] = v
    return out["status"], json.dumps(h), b"".join(done)


async def tick():
    """Called every few seconds by the worker: what the laptop does in a background thread."""
    main.services.autosync_step()


# ------------------------------------------------------------------ speech: Python prepares and decodes, onnxruntime-web runs the models

async def _hear(audio, language, noise, locked, speakers, strictness):
    """The phone's version of main.asr_pipeline: same order and same choice between recordings, with the models run by the worker."""
    import time
    import numpy as np
    from fastapi import HTTPException
    from app import denoise, hearing, medasr, voiceid
    from js import runMedasr, runDenoise
    t0 = time.perf_counter()
    lock = None
    audio = np.asarray(audio, np.float32)
    dur = len(audio) / 16000
    if locked and voiceid.available():
        prints = main._voice_roster(speakers)
        if not prints:
            raise HTTPException(409, "Voice lock is on but no voice ID is enrolled for you. Enrol in Settings > Voice ID, or switch the lock off.")
        f = voiceid.filter_speakers(audio, prints, strictness if strictness in voiceid.STRICTNESS else "normal", hop_s=0.5)
        lock = {k: f.get(k) for k in ("segments", "voices", "kept_s", "dropped_s", "speech_s", "snr_db", "noise_profile", "fallback", "ms")}
        lock["speakers"] = list(prints)
        audio = f["audio"]
    db = denoise.noise_db(audio)
    vs = [("as recorded", audio)]
    if noise != "off" and not (noise == "auto" and db >= hearing.QUIET_DB) and len(audio) >= 8000:
        spec = denoise.stft(audio)
        res = await runDenoise(to_js(spec.reshape(-1)), spec.shape[0])
        clean = denoise.istft(np.asarray(res.to_py(), np.float32).reshape(spec.shape), len(audio))
        vs.append(("noise filter", denoise.blend(audio, clean)))
    tried = []
    for name, w in vs:
        parts = []
        for c in medasr.chunks(w):
            x = medasr.features(medasr.pad(c))
            r = await runMedasr(to_js(x.reshape(-1)), x.shape[0])
            parts.append(np.asarray(r.to_py(), np.float32).reshape(-1, 512))
        n = [max(1, int((p.argmax(-1) != 0).sum())) for p in parts]
        tried.append((name, parts, float(np.average([hearing.certainty(p) for p in parts], weights=n)) if parts else 0.0))
    best = max(tried, key=lambda x: x[2])
    dec = [medasr.decode(p) for p in best[1]]
    el = time.perf_counter() - t0
    return {"text": " ".join(d["text"] for d in dec if d["text"]), "segments": [], "language": "en", "language_probability": 1.0,
            "audio_seconds": round(dur, 2), "elapsed_seconds": round(el, 2), "rtf": round(el / dur, 3) if dur else None, "model": "MedASR 105M", "compute_type": "int8",
            "confidence": round(best[2], 3), "unsure": [u for d in dec for u in d.get("unsure", [])],
            "noise": {"scene_db": round(db, 1), "quiet": len(vs) == 1, "used": best[0], "tried": {n: round(c, 3) for n, _, c in tried}}, "_lock": lock}


from pyodide.ffi import to_js  # noqa: E402
main.PHONE_HEAR = _hear
main.asr.status = lambda: {"available": True, "loaded": True, "model": "MedASR 105M", "compute_type": "int8", "device": "phone", "beam": 10, "threads": 1, "error": None,
                           "engine": "MedASR (clinical, on this phone)", "other_languages": None, "noise_filter": True, "voice_isolation": False}
main.asr.ready = lambda language="en": language == "en"
