"""Promote staged media into a private output directory with a receipt."""
from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

from .receipt import ExtractionError, media_kind_for, sha256_file


def checked_output_root(path: Path, repo_root: Path) -> Path:
    resolved = path.expanduser().resolve()
    repo = repo_root.resolve()
    if resolved == repo or resolved.is_relative_to(repo):
        raise ExtractionError("OUTPUT_INSIDE_REPOSITORY")
    if resolved.exists() and not resolved.is_dir():
        raise ExtractionError("INVALID_OUTPUT_DIRECTORY")
    return resolved


def _private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            path.chmod(0o700)
        except OSError:
            pass


def write_receipt(path: Path, packet: dict) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(packet, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def promote_artifacts(
    staged_files: list[tuple[Path, str | None]],
    output_root: Path,
) -> tuple[Path, list[dict]]:
    """Copy unique staged files into media-<uuid>/ and describe them."""
    if not staged_files:
        raise ExtractionError("NO_MEDIA_FOUND")

    run_dir = output_root / f"media-{uuid.uuid4().hex}"
    _private_directory(run_dir)

    seen: set[str] = set()
    artifacts: list[dict] = []
    index = 0
    try:
        for src, hint in staged_files:
            if not src.is_file() or src.is_symlink():
                continue
            size = src.stat().st_size
            if size <= 0:
                continue
            digest = sha256_file(src)
            if digest in seen:
                continue
            seen.add(digest)
            index += 1
            ext = src.suffix.lower() or ".bin"
            dest_name = f"media-{index:02d}{ext}"
            dest = run_dir / dest_name
            shutil.copy2(src, dest)
            artifacts.append(
                {
                    "role": f"media_{index:02d}",
                    "file": dest_name,
                    "bytes": dest.stat().st_size,
                    "sha256": digest,
                    "media_kind": media_kind_for(dest),
                    "source_hint": hint,
                }
            )
    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise

    if not artifacts:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise ExtractionError("NO_MEDIA_FOUND")
    return run_dir, artifacts
