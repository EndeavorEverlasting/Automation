# Android playback continuity

**Contract:** automation.android-playback-continuity/v1
**Owner:** Automation reusable playback transition and evidence mechanism; Android/YouTube own player behavior, eligibility and settings.
**Status:** source implementation; synthetic core checks exercised; native device certification pending. Production/use path UNDECLARED until host enrollment. Node 20+ and an already authorized Android Debug Bridge (ADB) device are required for device commands.

## User outcomes

| Mode | Supported route | Proof |
| --- | --- | --- |
| pip | Official app with PiP enabled and eligible content; Home | Visible floating video plus continuing media |
| hidden | Official background playback enabled; Home if PiP disabled, otherwise dismiss PiP in the official UI | No visible player, continuing audio |
| screen-off | Official background playback enabled; lock/sleep (not power down) | Dark display, continuing audio |

YouTube controls content, region, account and subscription eligibility. Background playback and screen-off playback are documented Premium benefits. PiP eligibility is separate. The app's official settings are the operator's choice. This capability neither purchases anything nor changes provider/account settings. Do not use modified clients, private hooks, hidden iframes, stream extraction, ad suppression, entitlement spoofing or automatic permission approvals. Independently authorized local media may later use Android Media3 MediaSessionService; do not route unavailable YouTube features to a different extractor.

## Consumer interface

From a trusted host with Node and ADB installed, select an already authorized device using `adb devices`. Do not enable debugging automatically; do not publish serials or observations. Commands below run from this capability directory:

    node playback.mjs plan --mode pip --pip enabled
    node playback.mjs observe --serial DEVICE
    node playback.mjs open --serial DEVICE --video VIDEO_ID --official-app-confirmed --apply
    node playback.mjs transition --serial DEVICE --mode pip --pip enabled --expected-version OBSERVED_VERSION --official-app-confirmed --apply
    node playback.mjs transition --serial DEVICE --mode hidden --pip disabled --background enabled --expected-version OBSERVED_VERSION --official-app-confirmed --apply
    node playback.mjs transition --serial DEVICE --mode screen-off --background enabled --expected-version OBSERVED_VERSION --official-app-confirmed --apply

Replace placeholders with actual local values. The capability flags are explicit operator observations for that content/account/app version, not entitlement detection. Device actions require explicit --apply, --official-app-confirmed (operator attestation, not signature verification), and an explicit device; transition additionally requires an observed app version, an unambiguous active playing YouTube session and foreground app. A launch request is not playback proof. Start the video in the app if needed. The service never changes settings or uses screen coordinates. When hidden mode is requested while PiP is enabled or unknown, the supported fallback is to go Home if YouTube is foregrounded, then dismiss PiP if visible and verify audio; not an automatic tap.

Save observations privately before/after any manual transition:

    node playback.mjs observe --serial DEVICE > before.json
    node playback.mjs observe --serial DEVICE > after.json
    node playback.mjs verify --mode hidden --before before.json --after after.json --visual hidden

Only supply --visual MODE after personally confirming the matching visual state AND audible continuation; omit otherwise. Verification requires same device, chronological samples no more than ten minutes apart, same observed app version, playing media-session reports, and advancing position. A receipt is user-observed corroboration, not independent audio or media identity proof. Some providers do not publish fresh positions; such samples stay unverified. No raw dumps, titles, accounts, or URLs are stored by the capability. The device digest is local pseudonymous data, not public evidence. Do not commit observation JSON.

## Playback Desk (desktop UI)

Run `python desk.py` from this capability directory with Python Tk installed, Node 20+, and ADB available on the host. The desk does not start a server, change provider settings, or require a browser. Enter the exact authorized device serial, Observe, confirm the official app and current content eligibility, choose a mode, and Check readiness. Apply mode sends the supported device action only when requested. If the controller requires a manual transition, follow its instructions on the phone, attest visual/audio continuation and Verify playback. No account settings or device pairing are changed. Native on-phone UI remains a separate host gate. The [P04 host certification packet](../../docs/handoffs/ANDROID_PLAYBACK_HOST_CERTIFICATION.json) defines the successor matrix and exact proof requirements.

Automatic transition verification (save output privately; use actual local values):

    node playback.mjs transition --serial DEVICE --mode screen-off --background enabled --expected-version OBSERVED_VERSION --official-app-confirmed --apply > transition.json
    node playback.mjs verify --mode screen-off --transition-file transition.json --visual screen-off

Only attest after actually seeing and hearing the requested outcome. If the transition reports TRANSITION_EFFECT_UNKNOWN, inspect the device and observe again before issuing another action; the key event may already have taken effect. Package-name presence does not authenticate the app signer. Confirm the original app via trusted device installation provenance; cryptographic verification remains unimplemented.

## Adaptation and feedback loop

The portable core exposes mode planning, state normalization and receipt classification; the CLI owns Android ADB transport and device actions. YouTube policy and official settings remain outside the implementation. Runtime change detection: compare fresh version with the version of the operator's capability observations; on drift return REPROBE_REQUIRED before any transition. Unknown or ambiguous dump shapes remain UNKNOWN; no guess, no retry loop, no speculative mutation. Report the failing gate, then refresh the documented capability and parser fixtures; independently test candidate adapters and rerun the device matrix before promotion. This is version-aware revalidation, not a claim that arbitrary future UI changes can be automatically solved.

Host acceptance matrix: for each of PiP, hidden and screen-off, record sanitized OS/app version, eligibility confirmation, source playing, user-requested transition, before/after position, visual state, audible continuation for at least 30 seconds, resume/stop behavior and failure reason. Also test app update (reprobe), denied eligibility, unknown parser, multiple sessions, disconnected device, phone call/audio focus, user pause, and power-off versus screen lock. Do not turn on USB debugging, install anything, change battery optimization, or modify device/account settings as a side effect. The local device operator owns enablement and confirmation.

## Validation and seam

    node --test tests/core.test.mjs

Core rules have no runtime dependencies. The consumer knows mode, observed capabilities, a local device locator and receipt schema; no private repository or YouTube implementation topology. Existing media-capture-experience owns acquisition/queue and its Android share target; this capability owns playback transition and observation, not downloading or transcription. Reuse the official provider instead of duplicating the player. A native on-device UI or an existing share-target integration is a follow-on only after host certification; this is a host CLI, not an installed phone service.

Official upstreams (reference/adapt documented behavior, not private internals):
- https://support.google.com/youtube/answer/7552722 — PiP controls and dismissal.
- https://support.google.com/youtube/answer/6308116 — official background and screen-off benefits.
- https://developers.google.com/youtube/terms/developer-policies — API player integrity restrictions.
- https://developer.android.com/media/media3/session/background-playback — future user-authorized native media service seam.
- https://developer.android.com/tools/adb — host transport.
