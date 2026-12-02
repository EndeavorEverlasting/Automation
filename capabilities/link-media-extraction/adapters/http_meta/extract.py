"""Fetch public HTTPS pages and recover Open Graph / Twitter Card images."""
from __future__ import annotations

import html as html_lib
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from core.receipt import ExtractionError

OG_IMAGE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
OG_IMAGE_REV = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
    re.IGNORECASE,
)
MAX_PAGE_BYTES = 2_000_000
MAX_IMAGE_BYTES = 25_000_000
USER_AGENT = "AutomationLinkMediaExtraction/1.0 (+local; respectful; no login)"


def extract_meta_image_urls(body: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for pattern in (OG_IMAGE, OG_IMAGE_REV):
        for match in pattern.finditer(body):
            value = html_lib.unescape(match.group(1)).strip()
            if value.startswith("https://") and value not in seen:
                seen.add(value)
                urls.append(value)
    return urls


def source_hint_for_image_url(url: str) -> str:
    """Label cropped/resized Instagram CDN previews without mutating the signed URL."""
    lowered = url.lower()
    if "stp=" in lowered and ("c" in lowered.split("stp=", 1)[-1][:8] or "s640x640" in lowered):
        return "og:image_preview"
    return "og:image"


def _download(url: str, dest: Path, timeout: int) -> Path:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - HTTPS only enforced by caller
            scheme = urlsplit_scheme(response.geturl())
            if scheme != "https":
                raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR")
            data = response.read(MAX_IMAGE_BYTES + 1)
    except HTTPError as exc:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR") from exc
    except URLError as exc:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR") from exc
    except TimeoutError as exc:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR") from exc
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ExtractionError("NO_MEDIA_FOUND")
    dest.write_bytes(data)
    return dest


def urlsplit_scheme(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(url).scheme or "").lower()


def fetch_url_media(url: str, staging_dir: Path, timeout: int = 30) -> list[tuple[Path, str]]:
    """Network adapter: page HTML → og/twitter images → local files."""
    if urlsplit_scheme(url) != "https":
        raise ExtractionError("UNSUPPORTED_OR_INVALID_SOURCE")
    staging_dir.mkdir(parents=True, exist_ok=True)
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310
            if urlsplit_scheme(response.geturl()) != "https":
                raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR")
            body = response.read(MAX_PAGE_BYTES + 1).decode("utf-8", errors="ignore")
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR") from exc
    if not body or len(body.encode("utf-8", errors="ignore")) > MAX_PAGE_BYTES:
        # Oversize pages are treated as blocked/unusable rather than partially scraped.
        raise ExtractionError("PROVIDER_BLOCKED_OR_ERROR")

    image_urls = extract_meta_image_urls(body)
    if not image_urls:
        raise ExtractionError("NO_MEDIA_FOUND")

    results: list[tuple[Path, str]] = []
    for index, image_url in enumerate(image_urls[:8], start=1):
        suffix = Path(image_url.split("?", 1)[0]).suffix.lower() or ".jpg"
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            suffix = ".jpg"
        dest = staging_dir / f"meta-{index:02d}{suffix}"
        try:
            _download(image_url, dest, timeout=timeout)
        except ExtractionError:
            continue
        results.append((dest, source_hint_for_image_url(image_url)))
    if not results:
        raise ExtractionError("NO_MEDIA_FOUND")
    return results
