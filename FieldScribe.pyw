"""
FieldScribe desktop app (Windows, macOS, Linux).

Double-click the FieldScribe shortcut: this starts the on-device backend with no console window, shows a small
start-up screen, then opens FieldScribe in its own app window (Microsoft Edge or Chrome in app mode, which
every Windows 10/11 laptop has). Closing the window stops FieldScribe. If FieldScribe is already running, it
just opens another window.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", 8000))
URL = f"http://127.0.0.1:{PORT}"
WIN = platform.system() == "Windows"
STATE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "FieldScribe"
STATE.mkdir(parents=True, exist_ok=True)
LOG = STATE / "fieldscribe.log"
NO_WINDOW = 0x08000000 if WIN else 0


def up() -> bool:
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def python_exe() -> str:
    """The console-less interpreter's sibling python.exe in the same venv (so the backend has no window either)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def start_backend() -> subprocess.Popen:
    log = open(LOG, "ab")
    log.write(f"\n==== start {time.ctime()} ====\n".encode())
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    return subprocess.Popen([python_exe(), str(ROOT / "run.py"), "--no-browser"], cwd=str(ROOT), stdout=log, stderr=log,
                            stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW)


def app_browser() -> str | None:
    if WIN:
        pf = [os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files"),
              os.environ.get("LOCALAPPDATA", "")]
        for base in pf:
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"):
                p = Path(base) / rel
                if p.exists():
                    return str(p)
        return None
    if platform.system() == "Darwin":
        for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if Path(p).exists():
                return p
        return None
    return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("microsoft-edge")


def _webkit_now() -> str:
    """Chromium stores times as microseconds since 1601-01-01."""
    return str(int((time.time() + 11644473600) * 1_000_000))


def grant_microphone(profile: Path, port: int = PORT) -> bool:
    """Allow the microphone for FieldScribe's own origins in its private app-window profile.

    Why: the app window has no address bar, so a permission prompt that was dismissed (or blocked after a few
    dismissals - Chromium's "embargo") can never be reset by the crew, and dictation silently stops working. The
    profile is FieldScribe's own (--user-data-dir), it only ever opens 127.0.0.1, and only these origins get the mic.
    Safe to run every start; it never touches the person's normal browser profile."""
    import json
    pref = profile / "Default" / "Preferences"
    try:
        data = json.loads(pref.read_text(encoding="utf-8")) if pref.exists() else {}
    except Exception:
        data = {}
    origins = [f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
    prof = data.setdefault("profile", {})
    cs = prof.setdefault("content_settings", {})
    exc = cs.setdefault("exceptions", {})
    mic = exc.setdefault("media_stream_mic", {})
    changed = False
    for o in origins:
        key = f"{o},*"
        if mic.get(key, {}).get("setting") != 1:
            mic[key] = {"last_modified": _webkit_now(), "setting": 1}
            changed = True
        # lift any embargo left by earlier dismissed prompts
        for blk in ("permission_autoblocking_data", "permission_actions"):
            store = exc.get(blk)
            if isinstance(store, dict):
                for k in [k for k in store if k.startswith(o)]:
                    store.pop(k, None)
                    changed = True
    if not changed and pref.exists():
        return True
    try:
        pref.parent.mkdir(parents=True, exist_ok=True)
        tmp = pref.with_suffix(".fs-tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, pref)
        return True
    except Exception:
        return False


def windows_mic_blocked() -> str | None:
    """Windows privacy switches that silently block every desktop app's microphone (Chrome then reports
    'Permission denied' without ever asking). Returns which switch is off, or None."""
    if not WIN:
        return None
    try:
        import winreg
        base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
        for hive, label in ((winreg.HKEY_LOCAL_MACHINE, "Microphone access (for this device)"),
                            (winreg.HKEY_CURRENT_USER, "Let apps access your microphone")):
            try:
                with winreg.OpenKey(hive, base) as k:
                    if winreg.QueryValueEx(k, "Value")[0] == "Deny":
                        return label
            except OSError:
                pass
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\NonPackaged") as k:
                if winreg.QueryValueEx(k, "Value")[0] == "Deny":
                    return "Let desktop apps access your microphone"
        except OSError:
            pass
    except Exception:
        return None
    return None


def open_window(grant: bool = True) -> subprocess.Popen | None:
    b = app_browser()
    if not b:
        webbrowser.open(URL)
        return None
    profile = STATE / "window"
    if grant and not _profile_in_use(profile):
        grant_microphone(profile)          # only while the profile is closed, or the browser would overwrite it
    return subprocess.Popen([b, f"--app={URL}", f"--user-data-dir={profile}", "--window-size=1440,900",
                             "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                             "--autoplay-policy=no-user-gesture-required",
                             # FieldScribe's own window (its own profile, showing only this laptop's 127.0.0.1) never needs the
                             # permission pop-up that crews were dismissing by accident
                             "--auto-accept-camera-and-microphone-capture"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _profile_in_use(profile: Path) -> bool:
    """A running Chromium holds its profile lock (Windows: 'lockfile' open; macOS/Linux: 'SingletonLock' symlink)."""
    lf = profile / "lockfile"
    if lf.exists():
        try:
            lf.unlink()                    # succeeds only when no browser has it open
        except OSError:
            return True
    return (profile / "SingletonLock").is_symlink() or (profile / "SingletonLock").exists()


def splash_and_wait(backend: subprocess.Popen) -> bool:
    """Small start-up window while the backend loads (first start can take ~20 s while models load)."""
    def poll() -> bool:
        for _ in range(300):
            if up():
                return True
            if backend.poll() is not None:
                return False
            time.sleep(0.5)
        return False

    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:            # no display / no Tk: wait without a splash
        return poll()
    ok = {"v": False}
    root.overrideredirect(True)
    root.configure(bg="#000000")
    w, h = 420, 170
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")
    root.attributes("-topmost", True)
    tk.Label(root, text="FieldScribe", fg="#e8eef2", bg="#000000", font=("Segoe UI Semibold", 22)).pack(pady=(26, 2))
    msg = tk.Label(root, text="Starting the on-device record…", fg="#8a979f", bg="#000000", font=("Segoe UI", 11))
    msg.pack()
    bar = tk.Canvas(root, width=300, height=4, bg="#182027", highlightthickness=0)
    bar.pack(pady=18)
    seg = bar.create_rectangle(0, 0, 70, 4, fill="#3ee07f", width=0)
    steps = ["Starting the on-device record…", "Opening the encrypted database…", "Loading speech and language models…", "Almost ready…"]
    t0 = time.time()

    def tick():
        x = (time.time() * 220) % 370 - 70
        bar.coords(seg, x, 0, x + 70, 4)
        msg.config(text=steps[min(int((time.time() - t0) / 5), len(steps) - 1)])
        if up():
            ok["v"] = True
            root.destroy()
            return
        if backend.poll() is not None or time.time() - t0 > 150:
            msg.config(text=f"FieldScribe could not start. See {LOG}", fg="#ff4b4b")
            root.after(6000, root.destroy)
            return
        root.after(60, tick)

    root.after(60, tick)
    root.mainloop()
    return ok["v"]


def main() -> None:
    if up():                                   # already running: just open a window
        open_window(grant=False)
        return
    backend = start_backend()
    if not splash_and_wait(backend):
        if backend.poll() is None:
            backend.terminate()
        if WIN:
            os.startfile(str(LOG))             # show the log so the problem is visible
        return
    win = open_window()
    try:
        if win is not None:
            t0 = time.time()
            win.wait()
            if time.time() - t0 < 4:           # the browser handed the window to an already-open instance
                while up():                    # keep serving until that window is gone or the backend stops
                    time.sleep(5)
                    if not _app_window_alive():
                        break
        else:
            _keepalive_window()
    finally:
        if backend.poll() is None:
            backend.terminate()
            try:
                backend.wait(8)
            except Exception:
                backend.kill()


def _app_window_alive() -> bool:
    if not WIN:
        return True
    try:
        ps = ("Get-CimInstance Win32_Process -Filter \"name='msedge.exe' or name='chrome.exe' or name='brave.exe'\" "
              "| Select-Object -ExpandProperty CommandLine")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15,
                             creationflags=NO_WINDOW).stdout
        return str(STATE / "window").lower() in out.lower()
    except Exception:
        return True


def _keepalive_window() -> None:
    """No app-capable browser: FieldScribe opened in the default browser; this little window keeps it running."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:
        while up():
            time.sleep(10)
        return
    root.title("FieldScribe")
    root.configure(bg="#000000")
    root.geometry("360x130")
    tk.Label(root, text=f"FieldScribe is running at {URL}", fg="#e8eef2", bg="#000000", font=("Segoe UI", 11)).pack(pady=(24, 8))
    tk.Button(root, text="Open again", command=lambda: webbrowser.open(URL)).pack()
    tk.Label(root, text="Close this window to stop FieldScribe.", fg="#8a979f", bg="#000000", font=("Segoe UI", 9)).pack(pady=8)
    root.mainloop()


if __name__ == "__main__":
    threading.excepthook = lambda a: None
    main()
