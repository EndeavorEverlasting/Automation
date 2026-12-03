"""File-only video operations on Automation's own media engine.

Container metadata comes from the bounded pure-Python ISO-BMFF engine; still
frames come from the host operating system's decoder (Media Foundation on
Windows, GStreamer without its libav plugin elsewhere). Outputs are image
files only: no playback program or audio device is ever selected.
"""
from __future__ import annotations

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "media-engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import media_frames  # noqa: E402
import media_isobmff  # noqa: E402

PREVIEW_INTERVAL_SECONDS = 8
PREVIEW_MAX_WIDTH = 640


class VideoToolError(ValueError):
    """A file-processing operation could not complete. ``status`` is path-free."""

    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


class VideoToolUnavailable(VideoToolError):
    """The host has no usable frame backend for this media."""


def probe_video(media: Path) -> dict:
    try:
        movie = media_isobmff.parse(Path(media))
    except media_isobmff.MediaFormatError as exc:
        raise VideoToolError(exc.status) from None
    except OSError:
        raise VideoToolError("SOURCE_UNREADABLE") from None
    video = movie.first("video")
    if video is None:
        raise VideoToolError("NO_VIDEO_TRACK")
    return {"duration_seconds": movie.duration / movie.timescale, "width": video.width,
            "height": video.height, "codec": video.codec, "engine": media_isobmff.CONTRACT}


def _frames(media: Path, requests: list[tuple[float, Path]], max_width: int | None) -> dict:
    try:
        return media_frames.extract_frames(Path(media), requests, max_width=max_width)
    except media_frames.FrameBackendUnavailable as exc:
        raise VideoToolUnavailable(exc.status) from None
    except media_frames.FrameError as exc:
        raise VideoToolError(exc.status) from None
    except OSError:
        raise VideoToolError("FRAME_OUTPUT_FAILED") from None


def extract_frame(media: Path, output: Path, seconds: float) -> dict:
    return _frames(media, [(seconds, Path(output))], None)


def sample_preview_frames(media: Path, directory: Path, limit: int) -> dict:
    duration = probe_video(media)["duration_seconds"]
    times = [i * PREVIEW_INTERVAL_SECONDS for i in range(max(0, limit))
             if i * PREVIEW_INTERVAL_SECONDS < duration]
    if not times:
        raise VideoToolError("NO_PREVIEW_TIMES")
    requests = [(t, Path(directory) / f"frame-{i:03d}.jpg") for i, t in enumerate(times, 1)]
    return _frames(media, requests, PREVIEW_MAX_WIDTH)


def backend_readiness() -> dict:
    return media_frames.readiness()
