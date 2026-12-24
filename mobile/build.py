"""
Builds the phone app's web part: mobile/build/www (used by the Android app and by the iPhone web app).

    cd frontend && VITE_PHONE=1 npx vite build && cd ..
    python mobile/build.py --pyodide <unpacked pyodide release> --ort <node_modules/onnxruntime-web/dist> --wheels <folder of pure wheels> --rapidfuzz <rapidfuzz sdist>

The speech model is taken from backend/models/medasr (python backend/fetch_model.py).
"""
import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WANT = ["httpx", "numpy", "pydantic", "fastapi", "cryptography", "pillow", "typing-inspection", "annotated-doc"]
PART = 48 << 20

a = argparse.ArgumentParser()
for x in ("pyodide", "ort", "wheels", "rapidfuzz"):
    a.add_argument("--" + x, required=True, type=Path)
a = a.parse_args()
out = ROOT / "mobile" / "build" / "www"
if out.exists():
    shutil.rmtree(out)
shutil.copytree(ROOT / "frontend" / "dist-phone", out, ignore=shutil.ignore_patterns("sw.js"))
for d in ("py", "ort", "models"):
    (out / d).mkdir()

# --- Python runtime and only the packages the backend uses
lock = json.loads((a.pyodide / "pyodide-lock.json").read_text())
need, todo = {}, [re.sub(r"[-_.]+", "-", w).lower() for w in WANT]
while todo:
    n = todo.pop()
    if n not in need:
        need[n] = lock["packages"][n]
        todo += [re.sub(r"[-_.]+", "-", d).lower() for d in need[n]["depends"]]
lock["packages"] = need
(out / "py" / "pyodide-lock.json").write_text(json.dumps(lock))
for f in ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip"] + [p["file_name"] for p in need.values()]:
    shutil.copy(a.pyodide / f, out / "py" / f)

with zipfile.ZipFile(out / "py" / "pure.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for w in sorted(a.wheels.glob("*none-any.whl")):
        with zipfile.ZipFile(w) as src:
            for n in src.namelist():
                if not re.search(r"(^|/)(tests?|docs)/|\.dist-info/(?!METADATA|licenses|LICENSE)|\.(pyi|pfb|afm)$", n) or n.endswith(".pfb"):
                    z.writestr(n, src.read(n))
    for f in sorted((a.rapidfuzz / "src" / "rapidfuzz").rglob("*.py")):
        z.write(f, "rapidfuzz/" + str(f.relative_to(a.rapidfuzz / "src" / "rapidfuzz")))
    z.write(a.rapidfuzz / "LICENSE", "rapidfuzz/LICENSE")
with zipfile.ZipFile(out / "py" / "app.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted((ROOT / "backend" / "app").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.name != "gtcrn_simple.onnx":
            z.write(f, "app/" + str(f.relative_to(ROOT / "backend" / "app")))
    z.write(ROOT / "backend" / "hospitals.json", "hospitals.json")
    z.write(ROOT / "mobile" / "engine" / "boot.py", "boot.py")

# --- models
model = (ROOT / "backend" / "models" / "medasr" / "model.int8.onnx").read_bytes()
parts, shas = [], {}
for i in range(0, len(model), PART):
    n = f"medasr.{i // PART}.bin"
    (out / "models" / n).write_bytes(model[i:i + PART])
    parts.append(n)
    shas[n] = hashlib.sha256(model[i:i + PART]).hexdigest()
shutil.copy(ROOT / "backend" / "app" / "assets" / "gtcrn_simple.onnx", out / "models")
shutil.copy(ROOT / "mobile" / "NOTICES.txt", out / "NOTICES.txt")

# --- onnxruntime-web, plain WebAssembly build
mjs = (a.ort / "ort.wasm.min.mjs").read_text()
(out / "ort" / "ort.wasm.min.mjs").write_text(mjs)
for f in ("ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"):
    shutil.copy(a.ort / f, out / "ort" / f)

# --- shell
w = (ROOT / "mobile" / "shell" / "worker.js").read_text()
w = w.replace("let py, call,", f"const PACKAGES = {json.dumps(WANT)}\nconst MODEL_PARTS = {json.dumps(parts)}\nconst MODEL_SHA = {json.dumps(shas)}\nlet py, call,", 1)
(out / "worker.js").write_text(w)
shutil.copy(ROOT / "mobile" / "shell" / "phone.js", out / "phone.js")
h = (out / "index.html").read_text()
h = h.replace("<script type=\"module\"", '<script src="./phone.js"></script>\n    <script type="module"', 1)
h = h.replace('content="width=device-width, initial-scale=1.0"', 'content="width=device-width, initial-scale=1, viewport-fit=cover"')
h = h.replace("</head>", '  <meta name="apple-mobile-web-app-capable" content="yes" />\n    <meta name="mobile-web-app-capable" content="yes" />\n    <meta name="apple-mobile-web-app-status-bar-style" content="black" />\n    <meta name="apple-mobile-web-app-title" content="FieldScribe" />\n  </head>')
(out / "index.html").write_text(h)
m = json.loads((out / "manifest.webmanifest").read_text())
m.update(start_url="./index.html", scope="./", id="fieldscribe-phone", display="standalone")
for k in ("icons", "screenshots", "shortcuts"):
    for i in m.get(k, []):
        if "src" in i:
            i["src"] = "./" + i["src"].lstrip("/")
m.pop("shortcuts", None)
(out / "manifest.webmanifest").write_text(json.dumps(m))
files = sorted("./" + str(f.relative_to(out)) for f in out.rglob("*") if f.is_file())
sha = hashlib.sha256()
for f in files:
    sha.update((out / f).read_bytes())
sw = (ROOT / "mobile" / "shell" / "sw.js").read_text().replace("__BUILD__", "fieldscribe-phone-" + sha.hexdigest()[:12]).replace("__FILES__", json.dumps(files))
(out / "sw.js").write_text(sw)
print(f"{out}: {len(files)} files, {sum((out / f).stat().st_size for f in files) / 1e6:.0f} MB")
