"""Recover post media from a browser Save Page As HTML + companion _files folder."""
from __future__ import annotations

import html as html_lib
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from core.receipt import ExtractionError, IMAGE_EXT, VIDEO_EXT

OG_IMAGE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
OG_IMAGE_REV = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
    re.IGNORECASE,
)
IMG_SRC = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
# Instagram CDN content filenames commonly end with _n.<ext>
CDN_MEDIA = re.compile(r"(?:^|/)(\d+_[^/\\]+_n\.(?:jpe?g|png|webp))$", re.IGNORECASE)
MAX_HTML_BYTES = 12_000_000


def _companion_dir(html_path: Path) -> Path | None:
    stem = html_path.with_suffix("")
    candidate = Path(str(stem) + "_files")
    if candidate.is_dir():
        return candidate
    # Some browsers use " Name_files" with spaces preserved from the HTML title.
    alt = html_path.parent / f"{html_path.stem}_files"
    return alt if alt.is_dir() else None


def _local_name_from_url(value: str) -> str | None:
    raw = html_lib.unescape(value).strip()
    if not raw or raw.startswith("data:"):
        return None
    path = unquote(urlsplit(raw).path if "://" in raw else raw)
    name = Path(path.replace("\\", "/")).name
    return name or None


def _collect_meta_names(body: str) -> list[str]:
    """Only Open Graph / Twitter Card images — not every page <img> (avatars, related)."""
    names: list[str] = []
    seen: set[str] = set()
    for pattern in (OG_IMAGE, OG_IMAGE_REV):
        for match in pattern.finditer(body):
            local = _local_name_from_url(match.group(1))
            if local and local not in seen:
                seen.add(local)
                names.append(local)
    return names


def _collect_img_names(body: str) -> list[str]:
    names: list[str] = []
    for match in IMG_SRC.finditer(body):
        local = _local_name_from_url(match.group(1))
        if local:
            names.append(local)
    return names


def extract_from_saved_html(html_path: Path) -> list[tuple[Path, str]]:
    """Return ordered (file, source_hint) media candidates from a saved page."""
    path = html_path.expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in {".html", ".htm"}:
        raise ExtractionError("INVALID_SAVED_PAGE")
    if path.stat().st_size <= 0 or path.stat().st_size > MAX_HTML_BYTES:
        raise ExtractionError("INVALID_SAVED_PAGE")

    files_dir = _companion_dir(path)
    if files_dir is None:
        raise ExtractionError("INVALID_SAVED_PAGE")

    try:
        body = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        raise ExtractionError("INVALID_SAVED_PAGE") from exc

    preferred = _collect_meta_names(body)
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    def add(candidate: Path, hint: str, *, min_bytes: int) -> None:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.is_file() or resolved.is_symlink():
            return
        if resolved.suffix.lower() not in IMAGE_EXT | VIDEO_EXT:
            return
        size = resolved.stat().st_size
        if size <= 0 or size < min_bytes:
            return
        seen.add(resolved)
        found.append((resolved, hint))

    # Primary post media from Open Graph / Twitter Card references.
    for index, name in enumerate(preferred):
        hint = "og:image" if index == 0 else "meta_image"
        add(files_dir / name, hint, min_bytes=1)

    primary_bytes = max((p.stat().st_size for p, _ in found), default=0)
    # Carousel / alternate post assets are usually near primary size. Sidebar
    # "related" thumbnails on a saved Instagram page are much smaller.
    cdn_floor = 40_000 if primary_bytes == 0 else max(200_000, primary_bytes // 2)

    for child in sorted(
        files_dir.iterdir(),
        key=lambda p: (-p.stat().st_size if p.is_file() else 0, p.name),
    ):
        if CDN_MEDIA.search(child.name.replace("\\", "/")):
            add(child, "cdn_filename", min_bytes=cdn_floor)

    # Fallback only when meta/CDN recovery found nothing useful.
    if not found:
        for name in _collect_img_names(body):
            add(files_dir / name, "html_img", min_bytes=40_000)
        media = [
            p for p in files_dir.iterdir()
            if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_EXT | VIDEO_EXT
            and p.stat().st_size >= 40_000
        ]
        media.sort(key=lambda p: p.stat().st_size, reverse=True)
        for child in media[:12]:
            add(child, "largest_media", min_bytes=40_000)

    if not found:
        raise ExtractionError("NO_MEDIA_FOUND")
    return found
