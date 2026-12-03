#!/usr/bin/env python3
"""Human-facing acquisition queue over Automation's existing, separate media engines.

The queue and token live in a private host folder. No installs, credentials,
schedulers, network listeners, or clipboard polling happen on import.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import importlib.util
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
LINK = ROOT / "capabilities" / "link-media-extraction"
VIDEO = ROOT / "capabilities" / "media-transcript-acquisition"
sys.path.insert(0, str(LINK))
from core.normalize import NormalizeError, classify_https_source

CONTRACT = "automation.media-capture-experience/v1"
MODES = ("video", "audio", "hybrid", "photos")
QUALITIES = ("best", "small")
MAX_ATTEMPTS = 2
MAX_BATCH_URLS = 500
MAX_BATCH_BYTES = 256_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, url TEXT NOT NULL, provider TEXT NOT NULL,
 mode TEXT NOT NULL, quality TEXT NOT NULL DEFAULT 'best', state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 receipt TEXT, failure TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, created_at);
"""
SAFE_ID = re.compile(r"^[0-9a-f]{32}$")


class CaptureError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


def default_root() -> Path:
    return Path.home() / "Downloads" / "Automation-Media"


def checked_root(path: Path) -> Path:
    target = path.expanduser().resolve()
    repo = ROOT.resolve()
    if target == repo or target.is_relative_to(repo):
        raise CaptureError("OUTPUT_INSIDE_REPOSITORY")
    if target.exists() and (not target.is_dir() or target.is_symlink()):
        raise CaptureError("INVALID_OUTPUT_DIRECTORY")
    return target


def private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)


def connect(root: Path) -> sqlite3.Connection:
    base = checked_root(root)
    private_dir(base)
    private_dir(base / ".capture")
    db = sqlite3.connect(base / ".capture" / "queue.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    # Non-destructive migration for private queues created by earlier releases.
    with db:
        if "quality" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
            db.execute("ALTER TABLE jobs ADD COLUMN quality TEXT NOT NULL DEFAULT 'best'")
    return db


def normalize(url: str) -> tuple[str, str]:
    if not isinstance(url, str) or len(url) > 2048:
        raise CaptureError("INVALID_SOURCE")
    try:
        provider, canonical = classify_https_source(url)
    except (NormalizeError, ValueError):
        raise CaptureError("INVALID_SOURCE") from None
    return provider, canonical


def verified_previous_capture(root: Path, mode: str, receipt_name: str | None) -> bool:
    """A historical COMPLETE row is not proof after files are moved or tampered.

    Inspect the engine receipt again, using the same trusted SHA-256 verification
    that gates an initially completed capture. Never return untrusted raw errors.
    """
    if not isinstance(receipt_name, str) or not receipt_name:
        return False
    try:
        candidate = Path(receipt_name)
        if candidate.is_symlink() or not candidate.is_file():
            return False
        receipt = candidate.resolve()
        if not receipt.is_relative_to(checked_root(root)) or receipt.name != "receipt.json":
            return False
        if mode == "photos":
            packet = json.loads(receipt.read_text(encoding="utf-8"))
            if not isinstance(packet, dict):
                return False
            verify_photos(packet, checked_root(root))
            return True
        opts = {}
        if os.name == "nt":
            opts["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        result = subprocess.run(
            [sys.executable, str(VIDEO / "host_app.py"), "verify", "--receipt", str(receipt)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            shell=False, check=False, timeout=35, **opts
        )
        if result.returncode or len(result.stdout) > 64_000:
            return False
        checked = json.loads(result.stdout)
        return isinstance(checked, dict) and checked.get("status") == "VERIFIED"
    except (CaptureError, OSError, UnicodeError, ValueError, TypeError, subprocess.TimeoutExpired):
        return False


def _enqueue_on_db(db: sqlite3.Connection, root: Path, provider: str,
                   canonical: str, mode: str, quality: str,
                   force: bool, now: int) -> dict:
    """Caller owns one BEGIN IMMEDIATE transaction, including each batch row."""
    if not force:
        existing = db.execute(
            "SELECT * FROM jobs WHERE url=? AND mode=? AND quality=? "
            "AND state IN ('queued','running','complete') "
            "ORDER BY created_at DESC,rowid DESC LIMIT 1",
            (canonical, mode, quality)
        ).fetchone()
        if existing:
            if existing["state"] != "complete" or verified_previous_capture(
                root, mode, existing["receipt"]
            ):
                return {"contract": CONTRACT, "job_id": existing["id"],
                        "state": existing["state"], "deduplicated": True}
            db.execute(
                "UPDATE jobs SET state='blocked',failure='RECEIPT_INTEGRITY_CHANGED',"
                "updated_at=? WHERE id=?",
                (now, existing["id"])
            )
    job_id = uuid.uuid4().hex
    db.execute(
        "INSERT INTO jobs(id,url,provider,mode,quality,state,created_at,updated_at) "
        "VALUES (?,?,?,?,?,'queued',?,?)",
        (job_id, canonical, provider, mode, quality, now, now)
    )
    return {"contract": CONTRACT, "job_id": job_id,
            "state": "queued", "deduplicated": False}


def enqueue(root: Path, url: str, mode: str = "video", force: bool = False,
            quality: str = "best") -> dict:
    if mode not in MODES:
        raise CaptureError("INVALID_MODE")
    if quality not in QUALITIES or (quality != "best" and mode in {"audio", "photos"}):
        raise CaptureError("INVALID_QUALITY")
    provider, canonical = normalize(url)
    db = connect(root)
    try:
        db.execute("BEGIN IMMEDIATE")
        result = _enqueue_on_db(db, root, provider, canonical,
                                mode, quality, force, int(time.time()))
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def jobs(root: Path, limit: int = 30) -> list[dict]:
    db = connect(root)
    try:
        rows = db.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (max(1, min(limit, 100)),)
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        db.close()



def enqueue_batch(root: Path, source_file: Path, mode: str = "video",
                  quality: str = "best") -> dict:
    """All-or-nothing queue admission for a validated UTF-8 URL list."""
    if mode not in MODES:
        raise CaptureError("INVALID_MODE")
    if quality not in QUALITIES or (quality != "best" and mode in {"audio", "photos"}):
        raise CaptureError("INVALID_QUALITY")
    if source_file.is_symlink() or not source_file.is_file():
        raise CaptureError("INVALID_BATCH_FILE")
    if source_file.stat().st_size > MAX_BATCH_BYTES:
        raise CaptureError("BATCH_TOO_LARGE")
    try:
        content = source_file.read_text(encoding="utf-8-sig")
    except (UnicodeError, OSError):
        raise CaptureError("INVALID_BATCH_FILE") from None
    lines = [line.strip() for line in content.splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not lines or len(lines) > MAX_BATCH_URLS:
        raise CaptureError("INVALID_BATCH_COUNT")
    # Validate EVERY source before opening a write transaction; a failure
    # during insertion rolls the whole batch back, including invalidations.
    normalized = [normalize(line) for line in lines]
    db = connect(root)
    try:
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        results = [_enqueue_on_db(db, root, provider, canonical, mode,
                                  quality, False, now)
                   for provider, canonical in normalized]
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {"contract": CONTRACT, "status": "QUEUED",
            "total": len(results),
            "new": sum(not item["deduplicated"] for item in results),
            "deduplicated": sum(item["deduplicated"] for item in results),
            "job_ids": [item["job_id"] for item in results]}

def search_history(root: Path, query: str, limit: int = 100) -> list[dict]:
    """Search the complete local queue index, not merely the latest 30 jobs."""
    if not isinstance(query, str) or len(query) > 250:
        raise CaptureError("INVALID_SEARCH")
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    db = connect(root)
    try:
        rows = db.execute(
            "SELECT * FROM jobs WHERE url LIKE ? ESCAPE '\\' "
            "ORDER BY created_at DESC,rowid DESC LIMIT ?",
            ("%" + escaped + "%", max(1, min(limit, 500)))
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        db.close()

def claim(root: Path) -> dict | None:
    db = connect(root)
    try:
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        # A stopped host must not strand all subsequent jobs.
        db.execute(
            "UPDATE jobs SET state='queued',updated_at=? "
            "WHERE state='running' AND updated_at<? AND attempts<?",
            (now, now - 1200, MAX_ATTEMPTS)
        )
        db.execute(
            "UPDATE jobs SET state='blocked',failure='STALE_RETRY_EXHAUSTED',updated_at=? "
            "WHERE state='running' AND updated_at<? AND attempts>=?",
            (now, now - 1200, MAX_ATTEMPTS)
        )
        row = db.execute(
            "SELECT * FROM jobs WHERE state='queued' "
            "ORDER BY created_at,rowid LIMIT 1"
        ).fetchone()
        if row:
            db.execute(
                "UPDATE jobs SET state='running',attempts=attempts+1,updated_at=? WHERE id=?",
                (now, row["id"])
            )
        db.commit()
        return dict(row) if row else None
    finally:
        db.close()


def finish(root: Path, job_id: str, state: str,
           receipt: str | None, failure: str | None) -> None:
    if state not in {"complete", "blocked", "queued"} or not SAFE_ID.fullmatch(job_id):
        raise CaptureError("INVALID_STATE")
    db = connect(root)
    try:
        with db:
            db.execute(
                "UPDATE jobs SET state=?,receipt=?,failure=?,updated_at=? WHERE id=?",
                (state, receipt, failure, int(time.time()), job_id)
            )
    finally:
        db.close()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_photos(packet: dict, output_root: Path) -> Path:
    if packet.get("status") != "MEDIA_EXTRACTED":
        raise CaptureError("SOURCE_UNAVAILABLE")
    directory = Path(packet.get("output_dir") or "").resolve()
    if not directory.is_relative_to(output_root.resolve()):
        raise CaptureError("UNTRUSTED_RECEIPT_PATH")
    receipt = directory / "receipt.json"
    if not receipt.is_file() or receipt.is_symlink():
        raise CaptureError("RECEIPT_MISSING")
    on_disk = json.loads(receipt.read_text(encoding="utf-8"))
    if on_disk != packet:
        raise CaptureError("RECEIPT_MISMATCH")
    items = packet.get("artifacts")
    if not isinstance(items, list) or not items:
        raise CaptureError("ARTIFACT_MISSING")
    for item in items:
        name = item.get("file")
        if not isinstance(name, str) or Path(name).name != name or name in {".", ".."}:
            raise CaptureError("INVALID_ARTIFACT")
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != item.get("bytes"):
            raise CaptureError("ARTIFACT_MISMATCH")
        if sha256_file(path) != item.get("sha256"):
            raise CaptureError("ARTIFACT_MISMATCH")
    return receipt


def execute(job: dict, root: Path) -> Path:
    directory = checked_root(root)
    # Existing engines enforce their own media, URL and output constraints.
    if job["mode"] == "photos":
        command = [sys.executable, str(LINK / "extract_media.py"),
                   "--url", job["url"], "--output-dir", str(directory), "--timeout", "90"]
    else:
        command = [sys.executable, str(VIDEO / "deliver_artifact.py"),
                   "--url", job["url"], "--mode", job["mode"],
                   "--output-dir", str(directory), "--timeout", "300",
                   "--quality", job.get("quality", "best")]
    options = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True,
                                shell=False, timeout=420, check=False, **options)
    except subprocess.TimeoutExpired:
        raise CaptureError("PROCESS_TIMEOUT") from None
    except OSError:
        raise CaptureError("PROCESS_LAUNCH_FAILED") from None
    if len(result.stdout) > 500_000:
        raise CaptureError("INVALID_ENGINE_RESPONSE")
    try:
        packet = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise CaptureError("INVALID_ENGINE_RESPONSE") from None
    if not isinstance(packet, dict):
        raise CaptureError("INVALID_ENGINE_RESPONSE")
    if result.returncode or packet.get("status") not in {"DELIVERED", "MEDIA_EXTRACTED"}:
        # Do not persist arbitrary provider stderr, source URLs or error text.
        failure = packet.get("failure") if isinstance(packet, dict) else None
        raise CaptureError(failure if failure in {
            "YTDLP_UNAVAILABLE", "FFMPEG_UNAVAILABLE", "PROCESS_TIMEOUT",
            "PROVIDER_OR_PROCESS_ERROR", "SOURCE_UNAVAILABLE", "MEDIA_NOT_PRODUCED",
        } else "SOURCE_UNAVAILABLE")
    if job["mode"] == "photos":
        return verify_photos(packet, directory)
    receipt = Path(packet.get("receipt", ""))
    if not receipt.resolve().is_relative_to(directory.resolve()):
        raise CaptureError("UNTRUSTED_RECEIPT_PATH")
    try:
        probe = subprocess.run(
            [sys.executable, str(VIDEO / "host_app.py"), "verify", "--receipt", str(receipt)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
            check=False, shell=False, **options
        )
    except subprocess.TimeoutExpired:
        raise CaptureError("RECEIPT_VERIFICATION_TIMEOUT") from None
    except OSError:
        raise CaptureError("RECEIPT_VERIFICATION_UNAVAILABLE") from None
    if len(probe.stdout) > 64_000:
        raise CaptureError("INVALID_VERIFICATION")
    try:
        verified = json.loads(probe.stdout)
    except ValueError:
        raise CaptureError("INVALID_VERIFICATION") from None
    if not isinstance(verified, dict):
        raise CaptureError("INVALID_VERIFICATION")
    if probe.returncode or verified.get("status") != "VERIFIED":
        raise CaptureError("ARTIFACT_MISMATCH")
    return receipt


def work_once(root: Path) -> dict | None:
    job = claim(root)
    if not job:
        return None
    try:
        receipt = execute(job, root)
        finish(root, job["id"], "complete", str(receipt), None)
        return {"job_id": job["id"], "state": "complete", "receipt": str(receipt)}
    except (CaptureError, OSError, ValueError) as exc:
        failure = exc.status if isinstance(exc, CaptureError) else "LOCAL_IO_ERROR"
        retry = failure in {"PROCESS_TIMEOUT", "PROCESS_LAUNCH_FAILED"} and job["attempts"] + 1 < MAX_ATTEMPTS
        state = "queued" if retry else "blocked"
        finish(root, job["id"], state, None, failure)
        return {"job_id": job["id"], "state": state, "failure": failure}


def work_all(root: Path) -> list[dict]:
    finished = []
    while True:
        result = work_once(root)
        if result is None:
            return finished
        finished.append(result)


def token(root: Path) -> str:
    place = checked_root(root) / ".capture"
    private_dir(place)
    file = place / "bridge.token"
    if not file.is_file():
        # Exclusive creation protects the secret from a concurrent process.
        try:
            fd = os.open(str(file), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(secrets.token_urlsafe(32))
        except FileExistsError:
            pass
    if file.is_symlink():
        raise CaptureError("INVALID_TOKEN_FILE")
    value = file.read_text(encoding="utf-8").strip()
    if len(value) < 40:
        raise CaptureError("INVALID_TOKEN_FILE")
    return value


class Bridge(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address: tuple[str, int], root: Path):
        self.root = checked_root(root)
        self.worker_lock = threading.Lock()
        self.secret = token(self.root)
        super().__init__(address, Handler)

    def start_worker(self) -> None:
        if not self.worker_lock.acquire(blocking=False):
            return
        def run():
            try:
                work_all(self.root)
            finally:
                self.worker_lock.release()
        threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server: Bridge
    def log_message(self, *_args) -> None:
        pass

    def reply(self, code: int, packet: dict) -> None:
        body = json.dumps(packet).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "")
        if origin.startswith(("chrome-extension://", "moz-extension://")):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self) -> bool:
        origin = self.headers.get("Origin", "")
        if origin and not origin.startswith(("chrome-extension://", "moz-extension://")):
            return False
        supplied = self.headers.get("Authorization", "")
        return hmac.compare_digest(supplied, "Bearer " + self.server.secret)

    def do_OPTIONS(self) -> None:
        origin = self.headers.get("Origin", "")
        if not origin.startswith(("chrome-extension://", "moz-extension://")):
            self.reply(403, {"status": "FORBIDDEN"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Max-Age", "300")
        self.end_headers()

    def do_POST(self) -> None:
        if self.path != "/enqueue" or not self.authorized():
            self.reply(403, {"status": "FORBIDDEN"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise CaptureError("INVALID_REQUEST")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or set(body) - {"url", "mode", "quality"}:
                raise CaptureError("INVALID_REQUEST")
            packet = enqueue(self.server.root, body.get("url"), body.get("mode", "video"),
                             quality=body.get("quality", "best"))
        except (CaptureError, ValueError, TypeError) as exc:
            self.reply(400, {"status": getattr(exc, "status", "INVALID_REQUEST")})
            return
        self.reply(202, packet)
        self.server.start_worker()

    def do_GET(self) -> None:
        if self.path != "/history" or not self.authorized():
            self.reply(403, {"status": "FORBIDDEN"})
            return
        # No raw user media is served. Authenticated metadata only.
        recent = [{"job_id": job["id"], "state": job["state"],
                   "mode": job["mode"], "quality": job["quality"],
                   "failure": job["failure"]}
                  for job in jobs(self.server.root, 30)]
        self.reply(200, {"contract": CONTRACT, "jobs": recent})


def server(root: Path, host: str, port: int, cert: str | None, key: str | None) -> Bridge:
    if host not in {"127.0.0.1", "::1", "localhost"} and not (cert and key):
        raise CaptureError("TLS_REQUIRED_FOR_REMOTE_BRIDGE")
    if not 1 <= port <= 65535:
        raise CaptureError("INVALID_PORT")
    listener = Bridge((host, port), root)
    if cert and key:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        listener.socket = ctx.wrap_socket(listener.socket, server_side=True)
    return listener


def _version(binary: str | None, flag: str) -> str | None:
    """Bounded local binary health check; mere PATH presence is not readiness."""
    if not binary:
        return None
    options = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        result = subprocess.run(
            [binary, flag], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False, timeout=8,
            check=False, **options
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode or not result.stdout or len(result.stdout) > 4096:
        return None
    version = result.stdout.decode("utf-8", errors="replace").splitlines()[0].strip()
    return version[:160] if version else None


def doctor() -> dict:
    yt_version = _version(shutil.which("yt-dlp"), "--version")
    ff_version = _version(shutil.which("ffmpeg"), "-version")
    supported = sys.version_info >= (3, 11)
    return {
        "contract": CONTRACT,
        "python_supported": supported,
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "yt_dlp": bool(yt_version),
        "yt_dlp_version": yt_version,
        "ffmpeg": bool(ff_version),
        "ffmpeg_version": ff_version,
        "media_ready": supported and bool(yt_version and ff_version),
        "tkinter": importlib.util.find_spec("tkinter") is not None,
        "access": "USER_LAUNCHED_ONLY",
        "network_default": "LOOPBACK_ONLY",
        "proof_ceiling": "LOCAL_BINARY_PREFLIGHT_NOT_MEDIA_OR_HOST_UI_CERTIFICATION",
    }

def gui(root: Path, port: int = 8765) -> int:
    import tkinter as tk
    from tkinter import messagebox, ttk
    from tkinter import filedialog
    root = checked_root(root)
    app = tk.Tk()
    app.title("Automation Media Capture")
    app.geometry("650x500")
    text = tk.StringVar()
    mode = tk.StringVar(value="video")
    quality = tk.StringVar(value="best")
    watch = tk.BooleanVar(value=False)
    status = tk.StringVar(value="Paste an authorized link to begin.")
    latest_clipboard = [""]
    ttk.Label(app, text="Save authorized media from a link", font=("TkDefaultFont", 13, "bold")).pack(pady=12)
    ttk.Entry(app, textvariable=text, width=72).pack(padx=18, fill="x")
    modes = ttk.Frame(app)
    modes.pack(pady=8)
    for name in MODES:
        ttk.Radiobutton(modes, text=name.title(), variable=mode, value=name).pack(side="left", padx=7)
    qualities = ttk.Frame(app)
    qualities.pack(pady=2)
    ttk.Label(qualities, text="Video quality:").pack(side="left")
    ttk.Radiobutton(qualities, text="Best available", variable=quality, value="best").pack(side="left", padx=5)
    ttk.Radiobutton(qualities, text="Smaller (480p preferred)", variable=quality, value="small").pack(side="left", padx=5)
    search_text = tk.StringVar()
    ttk.Label(app, text="Search saved sources and queue history").pack()
    ttk.Entry(app, textvariable=search_text, width=72).pack(padx=18, fill="x")
    listing = tk.Listbox(app, height=11)
    listing.pack(fill="both", expand=True, padx=18, pady=7)
    def refresh():
        listing.delete(0, "end")
        matches = search_history(root, search_text.get(), 25) if search_text.get() else jobs(root, 25)
        for item in matches:
            listing.insert("end", "{} | {} | {}".format(
                item["state"].upper(), item["mode"], item["url"][:78]))
        app.after(2500, refresh)
    def process():
        threading.Thread(target=work_all, args=(root,), daemon=True).start()
        status.set("Processing queued captures. Results appear below.")
    def add():
        try:
            packet = enqueue(root, text.get(), mode.get(), quality=quality.get())
        except CaptureError as exc:
            messagebox.showerror("Cannot capture", exc.status)
            return
        status.set("Queued " + packet["job_id"][:8] + (" (existing)" if packet["deduplicated"] else ""))
        process()
    def clipboard_check():
        if watch.get():
            try:
                value = app.clipboard_get().strip()
                if value != latest_clipboard[0]:
                    latest_clipboard[0] = value
                    normalize(value)
                    text.set(value)
                    status.set("Link copied. Select Save to enqueue it.")
            except (tk.TclError, CaptureError):
                pass
        app.after(1400, clipboard_check)
    buttons = ttk.Frame(app)
    buttons.pack(pady=4)
    ttk.Button(buttons, text="Save link", command=add).pack(side="left", padx=4)
    ttk.Button(buttons, text="Process queue", command=process).pack(side="left", padx=4)
    ttk.Button(buttons, text="Open downloads", command=lambda: (
        __import__("webbrowser").open(checked_root(root).as_uri()))).pack(side="left", padx=4)
    ttk.Checkbutton(app, text="Suggest copied links (never auto-download)", variable=watch).pack()
    ttk.Label(app, textvariable=status, wraplength=590).pack(pady=3)
    try:
        bridge = server(root, "127.0.0.1", port, None, None)
        threading.Thread(target=bridge.serve_forever, daemon=True).start()
        status.set("Local browser bridge ready on 127.0.0.1:" + str(port))
    except OSError:
        status.set("Desktop capture ready; local browser bridge unavailable.")
        bridge = None
    app.after(100, refresh)
    app.after(1400, clipboard_check)
    app.mainloop()
    if bridge:
        bridge.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=default_root())
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("enqueue")
    cmd.add_argument("--url", required=True)
    cmd.add_argument("--mode", choices=MODES, default="video")
    cmd.add_argument("--quality", choices=QUALITIES, default="best")
    cmd.add_argument("--force", action="store_true")
    sub.add_parser("run")
    sub.add_parser("history")
    lookup = sub.add_parser("search")
    lookup.add_argument("--query", required=True)
    batch = sub.add_parser("batch")
    batch.add_argument("--file", required=True, type=Path)
    batch.add_argument("--mode", choices=MODES, default="video")
    batch.add_argument("--quality", choices=QUALITIES, default="best")
    sub.add_parser("doctor")
    sub.add_parser("pair-token")
    ui = sub.add_parser("gui")
    ui.add_argument("--port", type=int, default=8765)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--tls-cert")
    serve.add_argument("--tls-key")
    args = parser.parse_args(argv)
    try:
        if args.command == "enqueue":
            packet = enqueue(args.output_dir, args.url, args.mode, args.force, args.quality)
        elif args.command == "run":
            results = work_all(args.output_dir)
            packet = {"contract": CONTRACT, "status": (
                "COMPLETED" if all(r["state"] == "complete" for r in results)
                else "BLOCKED"
            ), "results": results}
        elif args.command == "history":
            packet = {"contract": CONTRACT, "jobs": jobs(args.output_dir)}
        elif args.command == "search":
            packet = {"contract": CONTRACT, "jobs": search_history(args.output_dir, args.query)}
        elif args.command == "batch":
            packet = enqueue_batch(args.output_dir, args.file, args.mode, args.quality)
        elif args.command == "doctor":
            packet = doctor()
        elif args.command == "pair-token":
            packet = {"contract": CONTRACT, "token": token(args.output_dir),
                      "warning": "Keep this pairing secret private; never paste it in public logs."}
        elif args.command == "gui":
            return gui(args.output_dir, args.port)
        else:
            service = server(args.output_dir, args.host, args.port,
                             args.tls_cert, args.tls_key)
            print(json.dumps({"contract": CONTRACT, "status": "LISTENING",
                              "host": args.host, "port": args.port,
                              "tls": bool(args.tls_cert)}), flush=True)
            service.serve_forever()
            return 0
    except (CaptureError, OSError) as exc:
        packet = {"contract": CONTRACT, "status": "BLOCKED",
                  "failure": getattr(exc, "status", "LOCAL_IO_ERROR")}
        print(json.dumps(packet))
        return 2
    print(json.dumps(packet, indent=2))
    return (2 if args.command == "run" and packet["status"] == "BLOCKED" else 0)


if __name__ == "__main__":
    raise SystemExit(main())
