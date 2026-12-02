"""Typed receipts and hashing helpers."""
from __future__ import annotations

import hashlib
from pathlib import Path

CONTRACT = "automation.link-media-extraction/v1"
PROOF_CEILING = (
    "Offline saved-page and synthetic receipt proof only until an authorized "
    "live provider canary is recorded."
)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic"}
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
AUDIO_EXT = {".mp3", ".m4a", ".opus", ".ogg", ".wav", ".aac"}


class ExtractionError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def media_kind_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return "other"


def build_receipt(
    *,
    status: str,
    source: dict,
    strategy: str,
    attempts: list[dict],
    artifacts: list[dict],
    output_dir: str | None = None,
) -> dict:
    return {
        "contract": CONTRACT,
        "status": status,
        "source": source,
        "strategy": strategy,
        "attempts": attempts,
        "artifacts": artifacts,
        "output_dir": output_dir,
        "proof_ceiling": PROOF_CEILING,
    }
