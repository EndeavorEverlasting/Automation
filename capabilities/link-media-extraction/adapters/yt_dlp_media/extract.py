"""Optional yt-dlp adapter for video/media posts. No cookies or login."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from core.receipt import ExtractionError, IMAGE_EXT, VIDEO_EXT, AUDIO_EXT


def download_with_ytdlp(url: str, staging_dir: Path, timeout: int = 180) -> list[tuple[Path, str]]:
    binary = shutil.which("yt-dlp")
    if not binary:
        raise ExtractionError("ADAPTER_UNAVAILABLE")
    staging_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(staging_dir / "ytdlp.%(ext)s")
    command = [
        binary,
        "--ignore-config",
        "--no-playlist",
        "--no-progress",
        "--no-warnings",
        "--retries", "1",
        "--fragment-retries", "1",
        "--socket-timeout", "15",
        "--max-filesize", "250M",
        "-f", "b[height<=1080]/best",
        "-o", out_template,
        url,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR") from exc
    except OSError as exc:
        raise ExtractionError("ADAPTER_UNAVAILABLE") from exc
    if result.returncode != 0:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR")

    allowed = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT
    matches = [
        p for p in sorted(staging_dir.glob("ytdlp.*"))
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in allowed and p.stat().st_size > 0
    ]
    if not matches:
        raise ExtractionError("NO_MEDIA_FOUND")
    return [(p, "yt_dlp") for p in matches]
