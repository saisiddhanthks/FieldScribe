"""Download the speech models once, so that FieldScribe then runs with no internet.

    python fetch_model.py                   # clinical English (MedASR), voice isolation (VoxLock): about 230 MB
    python fetch_model.py small             # also Whisper small, for the Hindi and Kannada options (~480 MB, weak on Kannada)
    python fetch_model.py base              # a smaller Whisper (~145 MB)
    python fetch_model.py large-v3-turbo    # a stronger Whisper for Hindi (~1.6 GB, needs 8 GB RAM)

Every file is checked against its SHA-256 before use.
"""
import hashlib
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "models"
BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
FILES = {
    "medasr": ("asr-models/sherpa-onnx-medasr-ctc-en-int8-2025-12-25.tar.bz2", "71eea1debeedce91d7d2c56bafd26c7c765aa26fdfeeb8786a2ec321eaac0241", ["model.int8.onnx"]),
    "voxlock": ("speech-enhancement-models/sherpa-onnx-voxlock-int8.tar.bz2", "bcb947f9e8676d3e963f6048b0088505c84f0843bfdc88cb26dde3264d81570b", ["enroll.onnx", "chunk_int8.onnx"]),
}
NOTICE = """MedASR is provided under and subject to the Health AI Developer Foundations Terms of Use found at
https://developers.google.com/health-ai-developer-foundations/terms
Those terms, including the use restrictions in section 3.2 and the Prohibited Use Policy, apply to everyone who uses or passes on this model.
The file here is the int8 ONNX conversion by the sherpa-onnx project. FieldScribe has not changed the model itself.
"""


def fetch(name: str) -> None:
    url, sha, want = FILES[name]
    dest = OUT / name
    if all((dest / f).exists() for f in want):
        print(f"{name}: already here")
        return
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        tmp, h, got = Path(d) / "m.tar.bz2", hashlib.sha256(), 0
        for attempt in range(3):
            try:
                h, got = hashlib.sha256(), 0
                with urllib.request.urlopen(BASE + url, timeout=60) as r, open(tmp, "wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
                        got += len(chunk)
                        print(f"\r{name}: {got / 1e6:.0f} of {total / 1e6:.0f} MB", end="", flush=True)
                break
            except OSError as e:
                print(f"\n{name}: connection problem ({e}), trying again")
                if attempt == 2:
                    raise SystemExit(f"Could not download {name}. Check the internet connection and run this again.")
        print()
        if h.hexdigest() != sha:
            raise SystemExit(f"{name}: the download is damaged (checksum differs). Run this again.")
        with tarfile.open(tmp, "r:bz2") as t:
            for m in t.getmembers():
                n = Path(m.name).name
                if n in want and m.isfile():
                    part = dest / (n + ".part")
                    part.write_bytes(t.extractfile(m).read())
                    part.replace(dest / n)
    if name == "medasr":
        (dest / "NOTICE.txt").write_text(NOTICE, encoding="utf-8")
    print(f"{name}: ready")


if __name__ == "__main__":
    for n in FILES:
        fetch(n)
    for size in sys.argv[1:]:
        if size in FILES:
            continue
        from faster_whisper import download_model
        out = OUT / size
        out.mkdir(parents=True, exist_ok=True)
        print(f"Whisper {size} ready at: {download_model(size, output_dir=str(out))}")
