# Operator quickstart — link media extraction

## Paste an Instagram post link

```powershell
python capabilities/link-media-extraction/extract_media.py `
  --url "https://www.instagram.com/p/<shortcode>/" `
  --output-dir "$env:LOCALAPPDATA\Automation\LinkMedia"
```

Tracking query parameters such as `evlk` are stripped before fetch. Exit `0` means `MEDIA_EXTRACTED` with files under a new `media-<id>/` folder plus `receipt.json`.

## Offline Save Page As

```powershell
python capabilities/link-media-extraction/extract_media.py `
  --saved-html "C:\path\to\post.html" `
  --strategy offline `
  --output-dir "$env:LOCALAPPDATA\Automation\LinkMedia"
```

## Quality ceiling (public, no login)

Instagram `og:image` URLs are often cropped/resized CDN previews (`stp=c…`). Signed CDN URLs reject uncropping without the original signature. Saved-page offline recovery can yield fuller assets when the browser already downloaded them.

Do not commit downloaded media or private receipts into public Git.
