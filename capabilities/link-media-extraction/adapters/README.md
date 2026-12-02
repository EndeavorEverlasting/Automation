# Link media extraction adapters

Provider and offline adapters feed staged files into the reusable core. They do not redefine receipt shape or private-output rules.

| Adapter | Mode | Role |
| --- | --- | --- |
| `saved_page` | offline | Recover post media from browser Save Page As HTML + `_files` |
| `http_meta` | network | Fetch public HTTPS page and download `og:image` / `twitter:image` |
| `yt_dlp_media` | network optional | Optional `yt-dlp` download when installed |

Cookies, browser profiles, CAPTCHA/DRM bypass, and login flows stay out of scope.
