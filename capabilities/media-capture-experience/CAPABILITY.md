# Human-facing media capture — implementation and certification

**Contract:** automation.media-capture-experience/v1
**Owner:** Automation reusable acquisition-queue interface
**Inputs:** HTTPS social-post URL, explicit mode (video, audio, hybrid, photos)
**Outputs:** private host queue, verified existing-engine receipt, typed job state
**Authority:** users only capture content they are permitted to access. No private Instagram login/session scraping or bypass of provider restrictions.

## 1 — Human entrypoints

- **Windows:** double-click Run-Media-Capture.cmd to open a Tkinter desktop application, or pass a subcommand. Clipboard suggestions are opt-in, and a copied URL never triggers a download without another click.
- **Linux:** run sh run-media-capture.sh for the same desktop interface.
- **Browser:** load browser/ as an unpacked Chrome-compatible Manifest V3 extension. Use its popup or page/link context menu. Start the desktop application (or serve command) and pair once using pair-token. Its bridge accepts requests on 127.0.0.1:8765 by default.
- **Android:** import android/ into Android Studio. It registers an ACTION_SEND text/plain share target and optional Instagram VIEW handler. It requires an explicit user tap, a paired host endpoint reachable via trusted HTTPS, and a token. Android source has not yet been compiled or field-certified.
- **CLI:** python capture.py enqueue --url "https://www.instagram.com/reel/SHORTCODE/" --mode video; then python capture.py run. Existing engine launchers remain supported. Photos mode uses the existing link-media engine.

This is hosted orchestration, not a replacement for link-media-extraction or media-transcript-acquisition. Users do not need to know either engine's internal paths. Compatible Python and underlying media tools are required for real downloads.

## 2 — Human workflow and intelligent defaults

Default mode is video; users may request audio, hybrid or photos. Video/hybrid quality can be `best` or `small` (480p-preferred), subject to available source formats. Audio/photos always use `best` as a neutral default. Supported URL normalization strips Instagram tracking parameters. Repeated canonical URLs with the same mode deduplicate queued, running or still-present completed receipts. Original engine receipts and hashes remain authoritative. History presents recent queue states, search queries the indexed queue, batch validates up to 500 URLs before enqueueing, doctor executes bounded, network-free yt-dlp version probes (the media engine is built in; no FFmpeg) and distinguishes binary readiness from installed-path presence; run drains pending jobs and returns a failure code if any capture is blocked. Media stays in the user's private Downloads/Automation-Media root.

Image previews extracted from Open Graph metadata may be cropped. A MEDIA_EXTRACTED receipt is not a guarantee that an entire carousel has been recovered.

## 3 — Queue and reliability

SQLite stores a durable queue. Batch admission validates every URL before a single write transaction and rolls all insertions back on failure. Atomic claims prevent duplicate local workers from taking the same queued item; a running job abandoned over 20 minutes is recovered up to two attempts. Errors are typed. A job becomes complete only after the existing video/audio receipt passes SHA-256 verification or a link-media receipt and its artifacts pass separate hash verification. Provider failures are not mislabeled as missing media. Local queues and secrets never enter source control.

## 4 — Secure provider and bridge boundaries

The browser bridge listens on loopback only unless a trusted TLS certificate and key are explicitly supplied. All mutating requests require a random pairing token, and ordinary website Origins are rejected. Remote Android sharing requires manually provisioned trusted HTTPS and host reachability; neither port exposure nor installation is automatic. The token is written only to the user's private host directory and must not be uploaded to Git or pasted into logs.

There is no attempt to bypass authentication, HTTP 403, cookies, MFA, CAPTCHA, DRM, or paywalls. Existing engines handle their own provider and output boundaries. Public Meta API integrations require separate authorization and scope.

## 5 — Ownership, seam review and Sixth Gear closure

- Existing photo owner: link-media-extraction, automation.link-media-extraction/v1.
- Existing video/audio owner: media-transcript-acquisition/deliver_artifact.py, automation.media-artifact-delivery/v1.
- This layer owns UX, Android/browser bridge, queue history, dedup and recovery; it does not duplicate scraping.
- Normal consumer inputs: URL, mode, local install/bridge endpoint and user-owned pairing token; stable contract automation.media-capture-experience/v1 states.
- Seam review: SB01–SB08 addressed by a single semantic queue and private receipts; SB09 still needs isolated host certification; SB10 is conditional on identifying real duplicate downstream adapters.
- Prompt registry governance stays with MoonWake/TokenCorridor. Git merge does not mean the host runner deployed or executed Sixth Gear.

### Commands

    python capabilities/media-capture-experience/capture.py doctor
    python capabilities/media-capture-experience/capture.py gui
    python capabilities/media-capture-experience/capture.py pair-token
    python capabilities/media-capture-experience/capture.py serve
    python capabilities/media-capture-experience/capture.py enqueue --url "https://www.instagram.com/reel/SHORTCODE/" --mode video
    python capabilities/media-capture-experience/capture.py run
    python capabilities/media-capture-experience/capture.py history
    python capabilities/media-capture-experience/capture.py search --query "instagram.com/reel/"
    python capabilities/media-capture-experience/capture.py batch --file urls.txt --mode video --quality small
    python -m unittest discover -s capabilities/media-capture-experience/tests -v

The bridge has no media-serving route. Only authenticated job metadata can be read. Remote service binding is blocked without certificate/key; Android additionally requires a certificate trusted by Android's system trust store. Browser pairing needs the token displayed by the user-launched pair-token command. The token should be rotated by deleting it only when the bridge is stopped and re-pairing the extension.

### Proof ceiling and remaining acceptance gates

Source, offline tests, PR, merge, deployment, desktop GUI observation, Android APK build, provider retrieval and live end-to-end certification are independent states. Offline tests use synthetic data and mocked execution. A real host certification must check current main, run doctor, capture a user-authorized URL, verify its engine receipt, and observe browser/Windows/Android paths independently.

Still open: full carousel coverage; independently measured quality and exact output dimensions; original creator metadata and naming; searchable indexed history beyond queue states; more capable batch UX; one-click installer; polished Windows tray controls; live Android APK; voice/Voxium dispatch; multi-host HTTPS pairing. These are pending features, not claimed capabilities. Keep their implementation on the same canonical ownership path rather than forking a separate downloader.
