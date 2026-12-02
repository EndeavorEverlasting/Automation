"""Strict source normalization. Provider recognition is not live access proof."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

PLATFORMS = {
    "instagram.com": "instagram",
    "www.instagram.com": "instagram",
    "youtube.com": "youtube",
    "www.youtube.com": "youtube",
    "m.youtube.com": "youtube",
    "youtu.be": "youtube",
    "tiktok.com": "tiktok",
    "www.tiktok.com": "tiktok",
    "vm.tiktok.com": "tiktok",
    "www.facebook.com": "facebook",
    "facebook.com": "facebook",
    "fb.watch": "facebook",
    "x.com": "x",
    "www.x.com": "x",
    "twitter.com": "x",
    "www.twitter.com": "x",
    "reddit.com": "reddit",
    "www.reddit.com": "reddit",
    "vimeo.com": "vimeo",
    "www.vimeo.com": "vimeo",
    "linkedin.com": "linkedin",
    "www.linkedin.com": "linkedin",
}

INSTAGRAM_POST = re.compile(r"^/(?:reel|p|tv)/[A-Za-z0-9_-]+/?$")


class NormalizeError(Exception):
    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


def classify_https_source(url: str) -> tuple[str, str]:
    """Return (provider, normalized_url). Fail closed on weak or credentialed URLs."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port:
            raise ValueError()
    except ValueError as exc:
        raise NormalizeError("UNSUPPORTED_OR_INVALID_SOURCE") from exc

    host = parts.hostname.lower()
    provider = PLATFORMS.get(host)
    if not provider or not parts.path.startswith("/") or "\\" in parts.path:
        raise NormalizeError("UNSUPPORTED_OR_INVALID_SOURCE")
    if not re.fullmatch(r"/[\w.\-/%@+~=!$&'()*,:;]*/?", parts.path):
        raise NormalizeError("UNSUPPORTED_OR_INVALID_SOURCE")

    if provider == "instagram":
        return normalize_instagram_url(host, parts.path)

    # Keep YouTube watch IDs; strip tracking elsewhere.
    if provider == "youtube" and parts.path == "/watch":
        from urllib.parse import parse_qs

        values = parse_qs(parts.query).get("v", [])
        if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{11}", values[0]):
            raise NormalizeError("UNSUPPORTED_OR_INVALID_SOURCE")
        return provider, urlunsplit(("https", host, "/watch", f"v={values[0]}", ""))

    return provider, urlunsplit(("https", host, parts.path.rstrip("/") or "/", "", ""))


def normalize_instagram_url(host: str, path: str) -> tuple[str, str]:
    if not INSTAGRAM_POST.fullmatch(path):
        raise NormalizeError("UNSUPPORTED_SOURCE_TYPE")
    clean = path.rstrip("/") + "/"
    return "instagram", urlunsplit(("https", host, clean, "", ""))
