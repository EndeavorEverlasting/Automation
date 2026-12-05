# Media transcript acquisition — capability contract

**Identity:** `automation.media-transcript-evidence/v1`
**Ownership:** Automation reusable content evidence core; provider-specific retrieval is optional. TokenCorridor decides interpretation, source corroboration, planning, prompting and action authority.
**Status:** candidate implementation; synthetic and CI gates required. Live provider availability is NOT proven.

## Motivation
Video citations should be grounded in the actual source text, not a title, synthesized interpretation, a previous chat summary or a failed-fetch assumption. The consumer must not depend on one ChatGPT runtime, premium API, web tool, or locally installed utility. Fallbacks are *qualified options*, not universal guarantees.

## API
Run the standalone Python 3.11+ script using only the standard library for offline caption ingestion:

```shell
python capabilities/media-transcript-acquisition/acquire.py --url https://www.youtube.com/shorts/pl0EltNU5p0 --captions-file /private/transcript.vtt --strategy offline --out /private/transcript-evidence.json
```

For network acquisition, default `--strategy auto` tries optional `youtube-transcript-api` (current API `YouTubeTranscriptApi().fetch(video_id)`) followed by the existing proven `yt-dlp` subtitle command machinery. It does not install these dependencies, attach browser cookies, select proxies, defeat provider access restrictions, download video media, or silently call a paid service. Provider access can be denied or captions genuinely unavailable.

Receipt: `contract`, `status`, `source.provider` + `source.video_id` for valid sources, `method`, `attempts`, `cues[{start_ms,end_ms,text}]`, optional `input_sha256`, `proof_ceiling`.
- `TRANSCRIPT_ACQUIRED`: text was obtained (this does not prove speaker identity, factual accuracy or video frame contents); exit 0.
- `UNRESOLVED_SOURCE_ACCESS`: available adapters exhausted; do NOT infer captions don't exist; exit 2.
- `SOURCE_NOT_ATTACHED`, `INVALID_CAPTIONS`, `INVALID_SOURCE`: explicit prerequisites failed; exit 2.
- Per-adapter typed outcomes: `ADAPTER_UNAVAILABLE`, `PROVIDER_BLOCKED`, `PROVIDER_TIMEOUT`, `CAPTIONS_UNAVAILABLE`, `PROVIDER_ERROR`. The final unresolved state takes precedence unless externally certified otherwise.

Writes only the specified local JSON file; it contains transcript text and is potentially sensitive. **Never commit raw/private transcripts, receipts, cookies, sessions or local paths to public Git.** No network in CI. The core does not authorize provider access, data publication, user impersonation, audio capture, or mutation.

## Runtime independence
Observed current chat environment may expose GitHub and public search but lack YouTube multimedia reachability. A local agent with an approved network stack can run exactly the same CLI and report its typed receipt to TokenCorridor. When neither caption provider works, a human-supplied export can be normalized locally; in a later independently authorized extension, an owned local audio file could run a pinned, licensed offline ASR model.

**Unavoidable boundary:** A URL alone cannot guarantee a transcript. A private/restricted/deleted video or a source with no accessible captions/media may require user authorization or input. Do not claim that a workflow is robust when it silently fabricates text.

## P97 prior-art dispositions
- Internal playlist-link-extraction / yt-dlp-json: **ADAPT** transport/fixture/provenance discipline; transcript is separate operation and schema.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp): **ADOPT** bounded subtitle options; no internal downloader rewrite.
- [youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api): **ADAPT** optional first adapter with blocked/IP-limited outcome.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper): **DEFER** local ASR benchmark and explicit model/audio permissions.
- Unverified paid scraping services, cookie injection, fabricated transcript: **REJECT**.

## P82 measured prototype
Hypothesis: the standalone CLI parses timestamped SRT/VTT from a known local fixture and routes upstream failures without needing the caller's ChatGPT toolset. Falsifier: failure to run with Python-only environment, failure to preserve caption timestamps, accidental leakage of paths/exception text, or false `CAPTIONS_UNAVAILABLE` when access was blocked.
Run `python -m unittest discover -s capabilities/media-transcript-acquisition/tests -v`. A successful synthetic test is not proof of real YouTube access.
**Current production/use path:** `UNDECLARED`. **First real-provider gate:** authorized host/source, observed successful direct caption call, provenance + version recorded, and replay test. **Next optional gate:** local audio-to-text ASR, separately measured.


## Cross-platform social-media extension (incubating)

The existing `acquire.py` YouTube-only contract and its receipts remain unchanged. The additive `social_insights.py` entrypoint introduces `automation.social-media-insights/v1`: HTTPS provider classification, optional `yt-dlp` retrieval, existing SRT/VTT normalization, local frame evidence from the FFmpeg-free media engine (OS decoder), offline ASR (retired until a libav-free decoder path is certified) and local Ollama multimodal technical-claim extraction. Every emitted model claim must reference real cue/frame IDs and remains externally unverified. The local output and media sidecars stay private.

See [SOCIAL_MEDIA_INSIGHTS.md](SOCIAL_MEDIA_INSIGHTS.md) for CLI usage, dependencies, cross-provider caveats, receipt statuses, seam review and the live-provider acceptance gate. Validation: `python -m unittest discover -s capabilities/media-transcript-acquisition/tests -v`. This addition has **no independently certified live Instagram extraction** and does not imply universal social-platform access.

## Local media artifact delivery (additive host file contract)

`deliver_artifact.py` supplies `automation.media-artifact-delivery/v1` for user-authorized accessible social media sources. It writes video, MP3 audio, or hybrid video+audio to a host-private output directory outside Git, with a hash-verifiable JSON manifest and typed blocked receipts. This is separate from `acquire.py` captions and `social_insights.py` evidence/analysis; neither existing contract is replaced.

Read [ARTIFACT_DELIVERY.md](ARTIFACT_DELIVERY.md) for command, modes, dependencies, risk limits, P97/P141 dispositions, P82 offline canaries, P08 host certification, and the P04 machine-readable handoff. Offline CI is not provider/host certification. Do not automatically schedule or upload media.

## Cross-platform media host entrypoints

The additive `automation.media-host/v1` interface provides `host_app.py` doctor/capture/verify/interactive, with thin Windows `Run-Media-Delivery.cmd` and Linux Mint `run-media-delivery.sh` wrappers. No FFmpeg dependency: split streams are muxed by the built-in container engine in `capabilities/media-engine`. Read `HOST_SETUP.md` and `docs/handoffs/MEDIA_ARTIFACT_HOST_CERTIFICATION_2026-11-06.md`. CI cannot certify real host provider access or local desktop behavior.

For a private local recording, [file-only video processing](VIDEO_PROCESSING.md) provides `inspect_local_video.py` for a source fingerprint and timestamped frames. Social frame sampling uses the same file-only media-engine adapter (`adapters/media_files.py`).

## Agent evidence bridge (review-only consumer interface)

For a human, Gemini or any other model's timecoded source analysis, use
[`AGENT_EVIDENCE_BRIDGE.md`](AGENT_EVIDENCE_BRIDGE.md) and
`agent_evidence_bridge.py`. It consumes this capability's existing caption
receipt or `social_insights.py` evidence, with optional future
`automation.research-transcript/v1` receipt integration. It validates real
cue/frame IDs, section boundaries, model proposals and separately declared
operator changes; it produces a private timestamp-linked transcript,
review-only analysis, CSV, website-draft JSON and hash manifest.

**Contract:** `automation.agent-media-evidence-bundle/v1`. **CLI:**
`python capabilities/media-transcript-acquisition/agent_evidence_bridge.py --evidence <private.json> --agent-report <agent.json> --out-dir <new-private-folder>`.
**Proof ceiling:** offline structural evidence checks only; no real source
transcript, model correctness, downstream publication or host certification
is implied. The first public consumer example is
[`examples/MOUSSAKA_SOURCE_HANDOFF.md`](examples/MOUSSAKA_SOURCE_HANDOFF.md).
No Gemini account/API is required by the compiler; do not create another
acquisition engine.
