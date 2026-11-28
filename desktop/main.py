"""MeetFlow desktop app (macOS): a native window around the local MeetFlow server, plus a first-launch assistant.

Started by MeetFlow.app/Contents/MacOS/MeetFlow, which has already created a Python environment containing pywebview.
Only the standard library and pywebview are imported at module level: everything else (FastAPI, PyTorch, Whisper…)
is installed by the setup assistant on first launch.

Layout (MEETFLOW_HOME, default ~/Library/Application Support/MeetFlow):
  venv/            Python environment with the AI engine
  data/            recordings, transcripts, database (MeetFlow "storage")
  meetflow.env     user settings (MI_* variables)
  setup_state.json what the assistant has finished
  logs/            launcher.log, meetflow.log
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

import webview

APP_DIR = Path(__file__).resolve().parents[1]                     # bundled MeetFlow source
HOME = Path(os.environ.get("MEETFLOW_HOME") or Path.home() / "Library/Application Support/MeetFlow")
UV = os.environ.get("MEETFLOW_UV") or shutil.which("uv") or "uv"
LOCK = APP_DIR / "requirements.lock"
STATE_FILE = HOME / "setup_state.json"
ENV_FILE = HOME / "meetflow.env"
DEFAULT_PORT = 47800
OLLAMA = "http://127.0.0.1:11434"
OLLAMA_ZIP = "https://github.com/ollama/ollama/releases/latest/download/Ollama-darwin.zip"
DIARIZATION_MODEL = "pyannote/speaker-diarization-community-1"
BUILD_INFO = json.loads((APP_DIR / "build_info.json").read_text()) if (APP_DIR / "build_info.json").exists() else {}
VERSION = BUILD_INFO.get("version", "dev")
REPO = BUILD_INFO.get("repo", "")

for d in (HOME, HOME / "logs", HOME / "data"):
    d.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("meetflow.desktop")
_handler = RotatingFileHandler(HOME / "logs" / "meetflow.log", maxBytes=2_000_000, backupCount=3)
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler])


# ------------------------------------------------------------------ small helpers
def lock_hash() -> str:
    return hashlib.sha256(LOCK.read_bytes()).hexdigest()[:16] if LOCK.exists() else "none"


def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def write_state(**changes) -> dict:
    state = {**read_state(), **changes}
    STATE_FILE.write_text(json.dumps(state, indent=2))
    return state


def read_env() -> dict[str, str]:
    out = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def llm_model() -> str:
    env = read_env()
    if env.get("MI_LLM_MODEL"):
        return env["MI_LLM_MODEL"]
    text = (APP_DIR / "configs" / "models.yaml").read_text()
    m = re.search(r"^llm:\s*\n(?:\s+.*\n)*?\s+model:\s*['\"]?([^'\"\s#]+)", text, re.M)
    return m.group(1) if m else "qwen3.5:4b"


def asr_model() -> str:
    env = read_env()
    if env.get("MI_ASR_MODEL"):
        return env["MI_ASR_MODEL"]
    text = (APP_DIR / "configs" / "models.yaml").read_text()
    m = re.search(r"^asr:\s*\n(?:\s+.*\n)*?\s+model:\s*['\"]?([^'\"\s#]+)", text, re.M)
    return m.group(1) if m else "large-v3-turbo"


def http_json(url: str, data: dict | None = None, timeout: float = 5) -> dict:
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def ollama_running() -> bool:
    try:
        http_json(f"{OLLAMA}/api/version", timeout=2)
        return True
    except (OSError, ValueError):
        return False


def ollama_app() -> Path | None:
    for p in (Path("/Applications/Ollama.app"), Path.home() / "Applications/Ollama.app"):
        if p.exists():
            return p
    return None


def is_ready(state: dict | None = None) -> bool:
    s = state or read_state()
    return (s.get("engine") == lock_hash() and s.get("whisper") == "done"
            and s.get("ollama") in ("done", "skipped") and s.get("speakers") in ("done", "skipped"))


def dir_size(path: Path) -> int:
    try:
        out = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, timeout=20).stdout
        return int(out.split()[0]) * 1024
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


# ------------------------------------------------------------------ setup assistant (runs in background threads)
class Setup:
    """State shared with setup.html through the JS API. Each step: status, progress (0..1 or None), message."""

    def __init__(self):
        s = read_state()
        self.steps = {
            "engine": {"status": "done" if s.get("engine") == lock_hash() else "pending", "progress": None, "message": ""},
            "ollama": {"status": s.get("ollama", "pending"), "progress": None, "message": ""},
            "whisper": {"status": s.get("whisper", "pending"), "progress": None, "message": ""},
            "speakers": {"status": s.get("speakers", "pending"), "progress": None, "message": ""},
        }
        self.log_lines: list[str] = []
        # An app update only needs the engine refreshed: open MeetFlow automatically when that finishes.
        self.auto_open = all(self.steps[k]["status"] in ("done", "skipped") for k in ("ollama", "whisper", "speakers"))
        self.started = False
        self.lock = threading.Lock()

    # -- plumbing
    def set(self, step: str, **kw) -> None:
        with self.lock:
            self.steps[step].update(kw)
        if "status" in kw and kw["status"] in ("done", "skipped"):
            write_state(**{step: lock_hash() if step == "engine" else kw["status"]})

    def say(self, line: str) -> None:
        line = line.rstrip()
        if line:
            log.info("setup: %s", line)
            with self.lock:
                self.log_lines = (self.log_lines + [line])[-200:]

    def busy(self) -> bool:
        return any(s["status"] == "running" for s in self.steps.values())

    def snapshot(self) -> dict:
        with self.lock:
            return {"steps": json.loads(json.dumps(self.steps)), "log": self.log_lines[-12:],
                    "ready": is_ready(), "auto_open": self.auto_open, "llm_model": llm_model(), "asr_model": asr_model(), "version": VERSION,
                    "ollama_installed": bool(ollama_app() or shutil.which("ollama")), "home": str(HOME)}

    def start(self) -> None:
        if self.started:
            return
        self.started = True
        threading.Thread(target=self._engine_then_models, daemon=True).start()
        if self.steps["ollama"]["status"] not in ("done", "skipped"):
            threading.Thread(target=self.prepare_ollama, daemon=True).start()

    # -- step 1: AI engine (Python packages from the pinned lock file)
    def _engine_then_models(self) -> None:
        if self.steps["engine"]["status"] != "done":
            self.install_engine()
        if self.steps["engine"]["status"] != "done":
            return
        if self.steps["speakers"]["status"] == "pending":
            self.detect_hf_token()
        if self.steps["whisper"]["status"] != "done":
            self.download_whisper()

    def detect_hf_token(self) -> None:
        """Already logged in to Hugging Face with access to the model (e.g. `hf auth login` earlier)? Then skip step 4."""
        try:
            import huggingface_hub as hf

            token = hf.get_token()
            if token:
                hf.auth_check(DIARIZATION_MODEL, token=token)
                self.set("speakers", status="done", message="Already connected to Hugging Face")
        except Exception as exc:  # noqa: BLE001 - no token, no access or offline: ask the user
            log.info("no usable Hugging Face token yet: %s", str(exc)[:120])

    def install_engine(self) -> None:
        self.set("engine", status="running", progress=0.0, message="Downloading the AI engine…")
        expected = int(BUILD_INFO.get("expected_cache_bytes") or 2_400_000_000)
        cache = Path(os.environ.get("UV_CACHE_DIR") or HOME / "cache")
        start_size = dir_size(cache)
        done = threading.Event()

        def watch():
            while not done.wait(3):
                grown = max(dir_size(cache) - start_size, 0)
                frac = min(grown / expected, 0.97)
                self.set("engine", progress=frac, message=f"Downloading and unpacking… {grown / 1e9:.1f} GB")

        threading.Thread(target=watch, daemon=True).start()
        cmd = [UV, "pip", "sync", "--python", sys.executable, str(LOCK)]
        self.say("$ uv pip sync requirements.lock")
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env={**os.environ, "UV_CACHE_DIR": str(cache), "NO_COLOR": "1"})
            for line in proc.stdout:
                self.say(line)
            code = proc.wait()
        except OSError as exc:
            code = -1
            self.say(str(exc))
        done.set()
        if code == 0:
            self.set("engine", status="done", progress=1.0, message="Installed")
        else:
            self.set("engine", status="error", progress=None,
                     message="Installation failed. Check your internet connection and click Retry.")

    # -- step 2: Ollama + the language model
    def prepare_ollama(self) -> None:
        self.set("ollama", status="running", progress=None, message="Looking for Ollama…")
        if not ollama_running():
            app = ollama_app()
            if app:
                self.say(f"Starting {app}")
                subprocess.run(["open", "-g", str(app)], check=False)
            elif shutil.which("ollama"):
                subprocess.Popen([shutil.which("ollama"), "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            else:
                self.set("ollama", status="action", message="Ollama (free, runs the AI model locally) is not installed.")
                return
            for _ in range(60):
                if ollama_running():
                    break
                time.sleep(1)
            else:
                self.set("ollama", status="error", message="Ollama did not start. Open the Ollama app, then click Retry.")
                return
        self.pull_model()

    def install_ollama(self) -> None:
        """Download the official Ollama app from its GitHub releases into ~/Applications (only when the user asks)."""
        self.set("ollama", status="running", progress=0.0, message="Downloading Ollama…")
        target_dir = Path.home() / "Applications"
        target_dir.mkdir(exist_ok=True)
        tmp = HOME / "Ollama-darwin.zip"
        try:
            with urllib.request.urlopen(OLLAMA_ZIP, timeout=60) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        self.set("ollama", progress=got / total, message=f"Downloading Ollama… {got / 1e6:.0f} of {total / 1e6:.0f} MB")
            self.set("ollama", progress=None, message="Installing Ollama…")
            subprocess.run(["ditto", "-x", "-k", str(tmp), str(target_dir)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            self.say(f"Ollama download failed: {exc}")
            self.set("ollama", status="error", message="Couldn't download Ollama. Install it from ollama.com, then click Retry.")
            return
        finally:
            tmp.unlink(missing_ok=True)
        self.say(f"Installed Ollama in {target_dir}")
        self.prepare_ollama()

    def pull_model(self) -> None:
        model = llm_model()
        try:
            tags = http_json(f"{OLLAMA}/api/tags").get("models", [])
            if any(t.get("name") in (model, f"{model}:latest") for t in tags):
                self.set("ollama", status="done", progress=1.0, message=f"{model} is ready")
                return
        except (OSError, ValueError):
            pass
        self.set("ollama", progress=0.0, message=f"Downloading the AI model {model}…")
        req = urllib.request.Request(f"{OLLAMA}/api/pull", data=json.dumps({"model": model, "stream": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=3600) as r:
                for raw in r:
                    msg = json.loads(raw or b"{}")
                    if msg.get("error"):
                        raise RuntimeError(msg["error"])
                    if msg.get("total") and msg.get("completed") is not None:
                        self.set("ollama", progress=msg["completed"] / msg["total"],
                                 message=f"Downloading {model}… {msg['completed'] / 1e9:.1f} of {msg['total'] / 1e9:.1f} GB")
                    elif msg.get("status"):
                        self.set("ollama", message=f"{model}: {msg['status']}")
        except (OSError, ValueError, RuntimeError) as exc:
            self.say(f"Model download failed: {exc}")
            self.set("ollama", status="error", message=f"Couldn't download {model}. Click Retry.")
            return
        self.set("ollama", status="done", progress=1.0, message=f"{model} is ready")

    # -- step 3: Whisper speech model (needs the engine)
    def download_whisper(self) -> None:
        model = asr_model()
        self.set("whisper", status="running", progress=0.0, message=f"Downloading the speech model {model}…")
        code = (f"from faster_whisper import download_model; download_model({model!r})")
        try:
            proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            buf = b""
            while chunk := proc.stdout.read(256):
                buf = (buf + chunk)[-2000:]
                pcts = re.findall(rb"(\d{1,3})%\|", buf)
                if pcts:
                    self.set("whisper", progress=min(int(pcts[-1]) / 100, 1.0))
            ok = proc.wait() == 0
            if not ok:
                self.say(buf.decode(errors="replace")[-600:])
        except OSError as exc:
            ok = False
            self.say(str(exc))
        if ok:
            self.set("whisper", status="done", progress=1.0, message=f"{model} is ready")
        else:
            self.set("whisper", status="error", message="Couldn't download the speech model. Click Retry.")

    # -- step 4: speaker detection token (optional, needs the engine)
    def save_hf_token(self, token: str) -> dict:
        token = (token or "").strip()
        if not token.startswith("hf_"):
            return {"ok": False, "message": "That doesn't look like a Hugging Face token (it starts with hf_)."}
        if self.steps["engine"]["status"] != "done":
            return {"ok": False, "message": "Wait for the AI engine to finish installing, then try again."}
        self.set("speakers", status="running", message="Checking your token…")
        try:
            import huggingface_hub as hf

            user = hf.whoami(token=token).get("name", "")
            try:
                hf.auth_check(DIARIZATION_MODEL, token=token)
            except Exception as exc:  # noqa: BLE001 - GatedRepoError / RepositoryNotFoundError across versions
                self.set("speakers", status="pending", message="")
                return {"ok": False, "message": "Token works, but the model conditions aren't accepted yet. "
                                                "Open step 1, click “Agree and access repository”, then save again.",
                        "detail": str(exc)[:200]}
            hf.login(token=token, add_to_git_credential=False)
        except Exception as exc:  # noqa: BLE001
            self.set("speakers", status="pending", message="")
            return {"ok": False, "message": f"Hugging Face rejected the token: {str(exc)[:160]}"}
        self.set("speakers", status="done", message=f"Connected as {user}" if user else "Connected")
        return {"ok": True}


# ------------------------------------------------------------------ the local MeetFlow server
class Server:
    def __init__(self):
        self.port = None
        self.server = None

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    @staticmethod
    def _free(port: int) -> bool:
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) != 0

    def start(self) -> str:
        if self.server:
            return self.url()
        port = DEFAULT_PORT
        if not self._free(port):
            try:  # another MeetFlow is already serving: share it
                if http_json(f"http://127.0.0.1:{port}/system/health").get("app") == "MeetFlow":
                    self.port = port
                    return self.url()
            except (OSError, ValueError):
                pass
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
        self.port = port
        os.environ.update({"MI_STORAGE_DIR": str(HOME / "data"), "MI_ENV_FILE": str(ENV_FILE),
                           "MI_ALLOW_PATH_IMPORT": os.environ.get("MI_ALLOW_PATH_IMPORT", "true"),
                           "MI_DESKTOP": "1"})
        sys.path.insert(0, str(APP_DIR))
        import uvicorn

        from backend.main import app

        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
        self.server = uvicorn.Server(config)
        threading.Thread(target=self.server.run, daemon=True, name="meetflow-server").start()
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(0.05)
        log.info("MeetFlow %s serving on %s", VERSION, self.url())
        return self.url()

    def running_jobs(self) -> int:
        if not self.server:
            return 0
        try:
            jobs = json.loads(urllib.request.urlopen(f"{self.url()}jobs?limit=20", timeout=2).read())
            return sum(1 for j in jobs if j.get("status") in ("queued", "running"))
        except (OSError, ValueError):
            return 0


# ------------------------------------------------------------------ JS bridge (window.pywebview.api.*)
class Api:
    def __init__(self, setup: Setup, server: Server):
        self._setup, self._server, self._window = setup, server, None

    # setup assistant
    def status(self):
        self._setup.start()
        return self._setup.snapshot()

    def retry(self, step: str):
        if step == "engine":
            self._setup.started = False
            self._setup.start()
        elif step == "ollama":
            threading.Thread(target=self._setup.prepare_ollama, daemon=True).start()
        elif step == "whisper":
            threading.Thread(target=self._setup.download_whisper, daemon=True).start()
        return True

    def install_ollama(self):
        threading.Thread(target=self._setup.install_ollama, daemon=True).start()
        return True

    def skip(self, step: str):
        if step in ("ollama", "speakers"):
            self._setup.set(step, status="skipped", message="Skipped (you can set this up later in Settings)")
        return True

    def save_hf_token(self, token: str):
        return self._setup.save_hf_token(token)

    def open_url(self, url: str):
        if url.startswith(("https://", "http://127.0.0.1")):
            webbrowser.open(url)
        return True

    def open_app(self):
        if not is_ready():
            return {"ok": False}
        url = self._server.start()
        self._window.load_url(url)
        return {"ok": True}

    # main app
    def save_export(self, url: str):
        """Native “Save as…” for exports (WKWebView has no download manager)."""
        if not self._server.port:
            return {"ok": False}
        full = url if url.startswith("http") else f"{self._server.url().rstrip('/')}{url}"
        try:
            with urllib.request.urlopen(full, timeout=600) as r:
                data = r.read()
                cd = r.headers.get("Content-Disposition", "")
        except (OSError, urllib.error.HTTPError) as exc:
            return {"ok": False, "message": str(exc)}
        m = re.search(r'filename="?([^";]+)"?', cd)
        name = m.group(1) if m else "meetflow-export"
        target = self._window.create_file_dialog(webview.FileDialog.SAVE, directory=str(Path.home() / "Downloads"),
                                                 save_filename=name)
        if not target:
            return {"ok": False, "cancelled": True}
        path = Path(target if isinstance(target, str) else target[0])
        path.write_bytes(data)
        return {"ok": True, "path": str(path)}

    def reveal(self, what: str):
        target = {"data": HOME / "data", "logs": HOME / "logs"}.get(what)
        if target:
            subprocess.run(["open", str(target)], check=False)
        return True


def keep_awake_while_processing(server: Server) -> None:
    """Hold a `caffeinate -i` assertion while recordings are processing, so an idle Mac doesn't sleep mid-job."""
    proc = None
    while True:
        busy = server.running_jobs() > 0
        if busy and proc is None:
            proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            log.info("processing: preventing idle sleep")
        elif not busy and proc is not None:
            proc.terminate()
            proc = None
            log.info("idle: sleep allowed again")
        time.sleep(10)


# ------------------------------------------------------------------ menu actions
def check_updates(window) -> None:
    if not REPO:
        window.create_confirmation_dialog("MeetFlow", f"You're running MeetFlow {VERSION}.")
        return
    try:
        latest = http_json(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=8).get("tag_name", "")
    except (OSError, ValueError):
        latest = ""
    newer = latest and tuple(map(int, re.findall(r"\d+", latest)[:3])) > tuple(map(int, re.findall(r"\d+", VERSION)[:3] or [0]))
    if newer:
        if window.create_confirmation_dialog("Update available",
                                             f"MeetFlow {latest.lstrip('v')} is available (you have {VERSION}). "
                                             "Open the download page?"):
            webbrowser.open(f"https://github.com/{REPO}/releases/latest")
    else:
        window.create_confirmation_dialog("MeetFlow is up to date", f"You're running the latest version ({VERSION}).")


def brand_process() -> None:
    """The window runs inside Python: show MeetFlow's name and icon in the Dock and menu bar."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle

        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "MeetFlow"
        icon = APP_DIR.parent / "MeetFlow.icns"
        if icon.exists():
            NSApplication.sharedApplication().setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(icon)))
    except Exception as exc:  # noqa: BLE001 - cosmetic only
        log.info("could not brand process: %s", exc)


def setup_url() -> str:
    return (APP_DIR / "desktop" / "setup.html").as_uri()


def main() -> None:
    brand_process()
    setup, server = Setup(), Server()
    api = Api(setup, server)
    ready = is_ready()
    start_url = server.start() if ready else setup_url()
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["ALLOW_FILE_URLS"] = True
    window = webview.create_window("MeetFlow", start_url, js_api=api, width=1380, height=900, min_size=(980, 640),
                                   background_color="#08090d", text_select=True)
    api._window = window

    def on_closing():
        busy = server.running_jobs()
        if busy:
            return window.create_confirmation_dialog(
                "Quit MeetFlow?", f"{busy} recording(s) are still being processed. If you quit now, you can retry "
                                  "them from where they stopped next time.")
        if setup.busy():
            return window.create_confirmation_dialog("Quit MeetFlow?", "Setup is still downloading. It will continue "
                                                                       "where it left off next time.")
        return True

    window.events.closing += on_closing
    threading.Thread(target=keep_awake_while_processing, args=(server,), daemon=True).start()

    from webview.menu import Menu, MenuAction, MenuSeparator

    menu = [Menu("MeetFlow", [
        MenuAction("Check for Updates…", lambda: check_updates(window)),
        MenuSeparator(),
        MenuAction("Open Data Folder", lambda: api.reveal("data")),
        MenuAction("Show Logs", lambda: api.reveal("logs")),
        MenuAction("Run Setup Assistant…", lambda: window.load_url(setup_url())),
        MenuSeparator(),
        MenuAction("MeetFlow Website", lambda: webbrowser.open(BUILD_INFO.get("site_url") or f"https://github.com/{REPO}")),
    ])]
    webview.start(private_mode=False, storage_path=str(HOME / "webview"), menu=menu)
    if server.server:
        server.server.should_exit = True


if __name__ == "__main__":
    main()
