# Local social-media media artifact delivery

Contract: **automation.media-artifact-delivery/v1**. Owner: **capabilities/media-transcript-acquisition/**.
Purpose: user-authorized, accessible HTTPS social video URLs → private host video, M4A (AAC) audio, or both plus a SHA-256 JSON receipt.

## CLI on the host

Install Python 3.11+ and a current trusted yt-dlp. No FFmpeg is needed or used by any mode. Clone does not install or start anything.

    python capabilities/media-transcript-acquisition/deliver_artifact.py --url "https://www.youtube.com/shorts/pl0EltNU5p0" --mode video --output-dir "$env:LOCALAPPDATA\Automation\MediaDelivery"
    python capabilities/media-transcript-acquisition/deliver_artifact.py --url "https://www.youtube.com/shorts/pl0EltNU5p0" --mode hybrid --output-dir "$env:LOCALAPPDATA\Automation\MediaDelivery"

Modes: video = MP4 (split DASH video/audio streams muxed by the built-in container engine), audio = the provider AAC stream copied into a progressive M4A, hybrid = the MP4 plus its audio track copied into M4A. No mode re-encodes or decodes media; samples are copied byte-for-byte. Each successful run creates a unique private media-* folder with receipt.json and one or two role-named files. Each file has relative filename, byte count and SHA-256 in the receipt. CLI exit 0 = DELIVERED; exit 2 = BLOCKED. Blocked runs leave failed-*.receipt.json, but no promoted media folder.

## Boundary and failure behavior

- HTTPS origin validation and provider normalization reuse social_insights.normalize_source (YouTube, Instagram, TikTok, Facebook, X, Reddit, Vimeo, LinkedIn). Provider recognition is NOT live extractor certification.
- The downloader uses yt-dlp with ignore-config, no playlist, no remote components, bounded retries, socket timeout, file size cap, and no cookies/browsers/auth flows. No DRM/CAPTCHA/paywall bypass or account scraping. Only access and reuse material you are authorized to download; honor platform terms.
- Output must be outside Git. A private staging directory is promoted only after valid nonempty file and SHA-256 verification. Failed staging is deleted. External process stdout/stderr is suppressed; no secrets or provider errors are persisted.
- No shell, hidden Windows child process flags, closed stdin, no scheduler installation, no upload, no proxy, no provider token, no cross-boundary transport. Scheduled/fullscreen silence requires separate local certification.
- --max-mb default 500, allowed 1–2048; --timeout default 300 seconds, allowed 10–900. The size cap is checked after download too; an in-progress failed download can still consume temporary disk.
- Every yt-dlp call uses the native downloader, `--fixup never` and an empty tool directory, so yt-dlp can never resolve a host media tool. Best/small select MP4-family streams over HTTP(S)/DASH only (no HLS/TS or WebM). If the chosen video stream has no audio, a second MP4/M4A audio stream is downloaded and muxed; if none exists the run fails with AUDIO_STREAM_UNAVAILABLE rather than silently delivering silent video. Direct mode still promotes one already-muxed HTTPS MP4 byte-for-byte. Format changes from earlier versions: audio is M4A (AAC) instead of MP3, and best quality is capped by what providers offer in MP4 (e.g. VP9-only 4K WebM is not selected). No guarantee of universal access, archival quality, or safe media bytes.
- Statuses include YTDLP_UNAVAILABLE, PROVIDER_OR_PROCESS_ERROR, PROCESS_TIMEOUT, MEDIA_NOT_PRODUCED, CONTAINER_REJECTED, NO_VIDEO_TRACK, AUDIO_STREAM_UNAVAILABLE, MUX_FAILED, ARTIFACT_TOO_LARGE, EMPTY_ARTIFACT, AUDIO_EXTRACTION_FAILED, OUTPUT_INSIDE_REPOSITORY and invalid-source/limit states.

## P97 prior-art and solved-base disposition

- ADOPT: [yt-dlp](https://github.com/yt-dlp/yt-dlp) extractor (download only, no postprocessing), already used by Automation's social insights and transcript adapters. No rewrite of scraping mechanics.
- ADAPT: [Instaloader](https://github.com/instaloader/instaloader/blob/master/instaloader/__main__.py) for potential Instagram profile/post/image extensions; its login and session behavior are out of this authorized public URL slice.
- DEFER: [Cobalt](https://github.com/imputnet/cobalt) as a server-based alternative; no new service, proxy, API, network deployment or license obligation is warranted for local host file delivery.
- ALREADY SOLVED INTERNALLY: source URL normalization, transcripts, social-media evidence/ASR/vision, Windows silent scheduling. PROJECT-SPECIFIC GAP addressed: user-facing selected video/audio/hybrid artifact files plus stable receipt.
- EVIDENCE GAP: actual accessible YouTube/Instagram media, provider-format coverage, real Windows host codec/silence proof.

## P141 / P08 / P82 / P07 / P04

P141 competing theses: (1) reusable host artifact output SURVIVES (direct user pull + existing analysis-only adapter); (2) building provider-specific scraping engine WEAKENED (yt-dlp already solves transport); (3) a new scheduler REJECTED (Automation already owns one); (4) expanding ML inference DEFERRED (different downstream capability). Selected thesis is the missing local artifact-delivery seam. P82 falsifier: failed normal/blocked/oversize synthetic tests or isolated consumer CLI test. P08 live provider and host observation remain unproved. P07 owns implementation/verification, P04 owns the structured handoff.

## Verification and host acceptance

    python -m unittest discover -s capabilities/media-transcript-acquisition/tests -p 'test_*.py' -v

Existing media CI executes on Python 3.11/3.12. Synthetic consumer canary invokes the advertised CLI using a fake external downloader: no network/real provider certification.

To certify locally, record interpreter and yt-dlp versions and confirm `host_remediation.py inventory` reports no legacy media tools; run one authorized accessible YouTube URL and Instagram Reel separately in each desired mode, check output plays, inspect codecs/durations/hashes and directory permission; record typed access denial when blocked. Compare hash against receipt and confirm child process/window behavior when unattended. Do not upload private media or receipts to public Git. Opt-in Windows Task Scheduler only after separate explicit operator approval and silent full-chain certification.

## Seam review

Owner: Automation media-transcript-acquisition. Consumer knows only URL, mode, a private output directory, installed optional binaries and the versioned receipt. It does not depend on TokenCorridor internals, private topology or provider credentials. Existing acquire.py/social_insights.py and scheduler remain canonical and unchanged. Proof ceiling: source-level implementation and offline CI only until provider/host observed.

## FFmpeg exit status (2026-12-03)

FFmpeg, FFprobe and libav* are no longer used by any delivery mode, the host app, the capture experience, the video inspector or social frame sampling. Container work runs in `capabilities/media-engine` (pure Python, bounded, byte-copying); still frames use the OS decoder. See `capabilities/media-engine/README.md` and `harness/contracts/media-ffmpeg-exit.v1.json` for the remaining proof dimensions (live Windows Media Foundation certification, NordVPN rescan, process-tree trace on the host). Never suppress a security scanner finding to satisfy a readiness gate. A successful receipt is not proof of media safety; do not open untrusted media merely because its hash matches.
