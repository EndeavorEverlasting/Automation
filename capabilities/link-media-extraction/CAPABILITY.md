# Link media extraction (incubating)

**Capability ID:** `link-media-extraction`  
**Contract:** `automation.link-media-extraction/v1`  
**Status:** `INCUBATING_OFFLINE_CORE_LIVE_ADAPTERS_PENDING`  
**Owner:** `capabilities/link-media-extraction/`

Accept an Instagram (or peer social) post link — or a browser **Save Page As** HTML snapshot — and extract the related photos/media into a private host directory with a SHA-256 receipt.

This is not meme-only. Carousel photos, cover images, and downloadable video/audio are in scope when an adapter can recover them without login or cookie theft.

## Why Automation owns this

The operation is reusable across products and workflows: operator pastes a public post URL (or drops a saved page), Automation writes local media + a typed receipt. Product UIs, chat bots, and research lanes can consume the receipt without owning scraping logic.

Related but distinct owners:

| Owner | Still owns |
| --- | --- |
| `media-transcript-acquisition` / `social_insights.py` | captions, ASR, frame sampling, multimodal insights |
| `deliver_artifact.py` | video/audio/hybrid yt-dlp delivery modes |
| This capability | **photo-first / media recovery from post links and saved pages** |

## Operator entrypoints

Private output must stay **outside** the Git working tree (for example `%LOCALAPPDATA%\Automation\LinkMedia`).

### Send an Instagram (HTTPS) link

```powershell
python capabilities/link-media-extraction/extract_media.py `
  --url "https://www.instagram.com/p/<shortcode>/" `
  --output-dir "$env:LOCALAPPDATA\Automation\LinkMedia"
```

`--strategy auto` (default) tries:

1. `http_meta` — fetch the public page and download `og:image` / `twitter:image`
2. `yt_dlp_media` — optional `yt-dlp` on PATH for video/media posts

Live Instagram access is **not** certified. Typed blocked receipts are success of the fail-closed contract, not proof that media is absent.

### Offline path (Save Page As)

```powershell
python capabilities/link-media-extraction/extract_media.py `
  --saved-html "C:\path\to\saved-post.html" `
  --strategy offline `
  --output-dir "$env:LOCALAPPDATA\Automation\LinkMedia"
```

Requires the companion `*_files` folder Chrome/Edge creates. Prefers `og:image`, then Instagram-style `*_n.jpg` CDN filenames, then largest media assets.

## Receipt statuses

Exit `0` only for `MEDIA_EXTRACTED`. Exit `2` for blocked/fail-closed states.

Notable statuses: `UNRESOLVED_SOURCE_ACCESS`, `NO_MEDIA_FOUND`, `UNSUPPORTED_SOURCE_TYPE`, `INVALID_SAVED_PAGE`, `OUTPUT_INSIDE_REPOSITORY`, `ADAPTER_UNAVAILABLE`, `PROVIDER_BLOCKED_OR_ERROR`.

## Boundaries

- No cookies, browser profiles, CAPTCHA/DRM/paywall bypass, or account scraping.
- No commit of downloaded media, private receipts, or person-specific workstation paths into public Git.
- Provider recognition ≠ live extractor certification.
- Instaloader login/session flows remain out of this public-URL/saved-page slice (see media artifact delivery prior-art note).

## Validation

```powershell
python -m unittest discover -s capabilities/link-media-extraction/tests -p 'test_*.py' -v
```

## Proof ceiling / next gate

**Proved:**
- synthetic offline saved-page recovery + URL normalization + private output promotion
- live `http_meta` canary for public Instagram post `DgBUX6wir9n` → `MEDIA_EXTRACTED` (og:image preview; no cookies/login)
- Instagram tracking query strip (`evlk`) in source normalization

**Observed limit:** Instagram CDN `og:image` often includes crop/resize `stp=` parameters; removing them without a matching signature returns HTTP 403. Fuller assets remain best recovered via Save Page As / authorized higher-quality adapters.

**Open:** yt-dlp host canary; carousel multi-image live coverage; production/use path declaration.
