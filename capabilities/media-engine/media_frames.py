#!/usr/bin/env python3
"""Still-frame extraction through operating-system decoders, never libav.

Backends (selected deterministically, recorded in every result, no fallback):

* ``windows-media-foundation`` (default on Windows): Windows Media Foundation via
  ``Windows.Media.Editing.MediaComposition.GetThumbnailAsync`` driven by
  ``frames_mf.ps1`` under Windows PowerShell 5.1. Codec coverage is whatever the
  host's Media Foundation installation provides (H.264 in-box; HEVC/VP9/AV1 need
  Microsoft Store extensions).
* ``gstreamer`` (default elsewhere): an explicit ``gst-launch-1.0`` pipeline with
  a named decoder per codec. Every element is checked for its owning plugin and
  the GStreamer ``libav`` plugin is refused, so no libav codec can load indirectly.

Every input is first validated by the bounded pure-Python container engine. For
GStreamer, the engine also cuts out the one group of pictures that contains the
target time, so the decoder never needs to seek inside untrusted media.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
import media_isobmff  # noqa: E402

CONTRACT = "automation.media-frame-extraction/v1"
BACKENDS = ("windows-media-foundation", "gstreamer")
FORBIDDEN_PLUGINS = frozenset({"libav"})
GST_CHAINS = {
    "avc1": ("h264parse", "openh264dec"),
    "avc3": ("h264parse", "openh264dec"),
    "hvc1": ("h265parse", "libde265dec"),
    "hev1": ("h265parse", "libde265dec"),
    "vp09": ("vp9dec",),
    "av01": ("av1parse", "dav1ddec|av1dec"),
}
GST_SUPPORT = ("qtdemux", "videoconvert", "videoscale", "pngenc", "jpegenc", "multifilesink")
MAX_REQUESTS = 64


class FrameError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


class FrameBackendUnavailable(FrameError):
    pass


def _quiet() -> dict:
    if os.name != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def select_backend(env: dict | None = None, platform: str | None = None) -> str:
    env = os.environ if env is None else env
    explicit = env.get("AUTOMATION_FRAME_BACKEND", "").strip()
    if explicit:
        if explicit not in BACKENDS:
            raise FrameBackendUnavailable("UNKNOWN_FRAME_BACKEND")
        return explicit
    return "windows-media-foundation" if (platform or sys.platform) == "win32" else "gstreamer"


# --------------------------------------------------------------------------- gstreamer

@lru_cache(maxsize=64)
def _gst_plugin(element: str) -> str | None:
    """Return the owning plugin name of a GStreamer element, or None if absent."""
    inspect = shutil.which("gst-inspect-1.0")
    if not inspect:
        return None
    try:
        r = subprocess.run([inspect, element], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=20, check=False, text=True, errors="replace", **_quiet())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    section = r.stdout.split("Plugin Details:", 1)
    if len(section) != 2:
        return None
    for line in section[1].splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0] == "Name":
            return parts[1].strip()
    return None


def _gst_element(spec: str) -> str:
    """Resolve ``a|b`` alternatives to the first installed, non-libav element."""
    for name in spec.split("|"):
        plugin = _gst_plugin(name)
        if plugin is None:
            continue
        if plugin in FORBIDDEN_PLUGINS or name.startswith(("avdec_", "avenc_", "avdemux_", "avmux_")):
            raise FrameBackendUnavailable("FORBIDDEN_DECODER_PLUGIN")
        return name
    raise FrameBackendUnavailable("DECODER_UNAVAILABLE_FOR_CODEC")


def _gst_chain(codec: str) -> list[str]:
    if codec not in GST_CHAINS:
        raise FrameBackendUnavailable("CODEC_NOT_SUPPORTED_BY_BACKEND")
    return [_gst_element(spec) for spec in GST_CHAINS[codec]]


def _scaled(width: int, height: int, max_width: int | None) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        raise FrameError("INVALID_VIDEO_DIMENSIONS")
    if max_width and width > max_width:
        return max_width, max(2, round(height * max_width / width / 2) * 2)
    return width, height


def _gst_extract(source: Path, seconds: float, output: Path, max_width: int | None) -> None:
    launcher = shutil.which("gst-launch-1.0")
    if not launcher:
        raise FrameBackendUnavailable("GSTREAMER_UNAVAILABLE")
    for element in GST_SUPPORT:
        _gst_element(element)
    ext = output.suffix.lower().lstrip(".")
    if ext not in ("png", "jpg", "jpeg"):
        raise FrameError("UNSUPPORTED_IMAGE_FORMAT")
    with tempfile.TemporaryDirectory(prefix=".frame-", dir=output.parent) as tmp:
        work = Path(tmp)
        gop = media_isobmff.cut_gop(source, seconds, work / "gop.mp4")
        chain = _gst_chain(gop["codec"])
        width, height = _scaled(gop["width"], gop["height"], max_width)
        encoder = ["pngenc", "snapshot=false"] if ext == "png" else ["jpegenc", "quality=90"]
        argv = [launcher, "-q", "filesrc", "location=gop.mp4", "!", "qtdemux", "!"]
        for element in chain:
            argv += [element, "!"]
        argv += ["videoconvert", "!", "videoscale", "!",
                 f"video/x-raw,width={width},height={height}", "!", *encoder, "!",
                 "multifilesink", f"location=f-%05d.{ext}"]
        try:
            r = subprocess.run(argv, cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=120, check=False, **_quiet())
        except subprocess.TimeoutExpired:
            raise FrameError("DECODER_TIMEOUT") from None
        except OSError:
            raise FrameBackendUnavailable("GSTREAMER_LAUNCH_FAILED") from None
        if r.returncode:
            raise FrameError("DECODER_FAILED")
        frames = sorted(work.glob(f"f-*.{ext}"))
        if len(frames) == gop["samples"]:
            rank = gop["rank_all"]
        elif len(frames) == gop["samples"] - gop["leading"] and gop["rank_without_leading"] is not None:
            rank = gop["rank_without_leading"]
        else:
            # Never guess which picture is which.
            raise FrameError("FRAME_SELECTION_AMBIGUOUS")
        os.replace(frames[rank], output)


# --------------------------------------------------------------------------- media foundation

def _powershell() -> str | None:
    root = os.environ.get("SystemRoot")
    if root:
        candidate = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("powershell.exe") or shutil.which("powershell")


def _mf_extract(source: Path, jobs: list[tuple[float, Path, int, int]]) -> None:
    shell = _powershell()
    if not shell or sys.platform != "win32":
        raise FrameBackendUnavailable("MEDIA_FOUNDATION_UNAVAILABLE")
    script = ENGINE / "frames_mf.ps1"
    with tempfile.TemporaryDirectory(prefix=".frame-mf-", dir=jobs[0][1].parent) as tmp:
        request = Path(tmp) / "request.json"
        request.write_text(json.dumps({
            "source": str(source.resolve()),
            "frames": [{"seconds": s, "output": str(o.resolve()), "width": w, "height": h,
                        "format": "png" if o.suffix.lower() == ".png" else "jpg"} for s, o, w, h in jobs],
        }), encoding="utf-8")
        argv = [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(script), "-Request", str(request)]
        try:
            r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=60 + 30 * len(jobs),
                               check=False, text=True, errors="replace", **_quiet())
        except subprocess.TimeoutExpired:
            raise FrameError("DECODER_TIMEOUT") from None
        except OSError:
            raise FrameBackendUnavailable("MEDIA_FOUNDATION_LAUNCH_FAILED") from None
    try:
        packet = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except ValueError:
        packet = {}
    if r.returncode or packet.get("status") != "FRAMES_WRITTEN":
        failure = packet.get("failure")
        raise FrameError(failure if isinstance(failure, str) and failure.isupper() and len(failure) < 64
                         else "MEDIA_FOUNDATION_FAILED")


# --------------------------------------------------------------------------- public API

def readiness(env: dict | None = None, platform: str | None = None) -> dict:
    try:
        backend = select_backend(env, platform)
    except FrameBackendUnavailable as exc:
        return {"backend": None, "available": False, "status": exc.status}
    if backend == "gstreamer":
        if not shutil.which("gst-launch-1.0"):
            return {"backend": backend, "available": False, "status": "GSTREAMER_UNAVAILABLE"}
        codecs = []
        for codec in ("avc1", "hvc1", "vp09", "av01"):
            try:
                _gst_chain(codec)
                codecs.append(codec)
            except FrameBackendUnavailable:
                pass
        try:
            for element in GST_SUPPORT:
                _gst_element(element)
        except FrameBackendUnavailable as exc:
            return {"backend": backend, "available": False, "status": exc.status, "codecs": codecs}
        return {"backend": backend, "available": bool(codecs),
                "status": "READY" if codecs else "DECODER_UNAVAILABLE_FOR_CODEC", "codecs": codecs}
    shell = _powershell() if (platform or sys.platform) == "win32" else None
    return {"backend": backend, "available": bool(shell),
            "status": "READY_CODECS_PER_HOST_MEDIA_FOUNDATION" if shell else "MEDIA_FOUNDATION_UNAVAILABLE"}


def extract_frames(source: Path, requests: list[tuple[float, Path]], *, max_width: int | None = None) -> dict:
    """Write one still image per (seconds, output path) request."""
    source = Path(source)
    if not requests or len(requests) > MAX_REQUESTS:
        raise FrameError("INVALID_FRAME_REQUEST_COUNT")
    try:
        movie = media_isobmff.parse(source)
    except media_isobmff.MediaFormatError as exc:
        raise FrameError(exc.status) from None
    video = movie.first("video")
    if video is None:
        raise FrameError("NO_VIDEO_TRACK")
    duration = movie.duration / movie.timescale
    for seconds, output in requests:
        if not 0 <= seconds < max(duration, 1e-9) or Path(output).exists():
            raise FrameError("INVALID_FRAME_REQUEST")
    backend = select_backend()
    if backend == "gstreamer":
        for seconds, output in requests:
            try:
                _gst_extract(source, seconds, Path(output), max_width)
            except media_isobmff.MediaFormatError as exc:
                raise FrameError(exc.status) from None
    else:
        width, height = _scaled(video.width, video.height, max_width)
        _mf_extract(source, [(s, Path(o), width, height) for s, o in requests])
    frames = []
    for seconds, output in requests:
        out = Path(output)
        if out.is_symlink() or not out.is_file() or out.stat().st_size == 0:
            raise FrameError("NO_FRAME_DECODED")
        frames.append({"requested_seconds": seconds, "file": out.name, "bytes": out.stat().st_size})
    return {"contract": CONTRACT, "status": "FRAMES_WRITTEN", "backend": backend, "codec": video.codec,
            "frames": frames, "proof_ceiling": "DECODED_BY_HOST_BACKEND_NOT_VISUAL_CORRECTNESS"}


if __name__ == "__main__":
    print(json.dumps(readiness(), indent=2))
