# Automation Media Engine — complete FFmpeg supply-chain exit

**Canonical owner:** Automation's reusable media-processing capability. **Decision:** FFmpeg, FFprobe and libav* are not production dependencies. No consumer in this repository invokes, links or imports them.

Machine-readable contract: `harness/contracts/media-ffmpeg-exit.v1.json`.

## What replaced FFmpeg

| Former FFmpeg/FFprobe use | Replacement | Decodes media? |
|---|---|---|
| `ffprobe` duration/size metadata | `media_isobmff.probe` (pure Python) | No |
| yt-dlp `bv*+ba` merge | `media_isobmff.mux`: progressive or fragmented (DASH) MP4 → progressive MP4 | No, samples copied byte-for-byte |
| `-x --audio-format mp3`, hybrid MP3 extraction | `media_isobmff.extract_audio`: AAC track → progressive M4A | No, samples copied byte-for-byte |
| Frame at timestamp, preview sampling | `media_frames.extract_frames`: Windows Media Foundation, or GStreamer with explicit non-libav decoders | Yes, by the OS decoder only |
| yt-dlp fixups / implicit tool discovery | `--fixup never`, native downloader, empty tool directory on every call | — |
| Offline ASR (decoded through a bundled libav binding) | **Retired** with typed status `ASR_ADAPTER_RETIRED_LIBAV_DEPENDENCY` | — |

### Container engine (`media_isobmff.py`)

A bounded ISO-BMFF reader/writer: box count, depth, table size, sample count and track limits; every sample range is checked against the file length; encrypted and multi-description tracks are refused with typed statuses; outputs are written to a temporary name and promoted only when complete, never over an existing file. It parses `stbl` sample tables (stsz/stz2, stco/co64, stsc, stts, ctts v0/v1, stss) and fragments (`trex`, `tfhd` with moof-relative or explicit bases, `trun` with all optional fields). The writer emits moov-first progressive MP4 with interleaved chunks and preserves edit lists (rescaled to the new movie timescale).

```console
python capabilities/media-engine/media_isobmff.py probe --input clip.mp4
python capabilities/media-engine/media_isobmff.py mux --video video-only.mp4 --audio audio.m4a --output out.mp4
python capabilities/media-engine/media_isobmff.py extract-audio --input clip.mp4 --output audio.m4a
```

### Frame backend (`media_frames.py`, `frames_mf.ps1`)

Backend is chosen deterministically (`windows-media-foundation` on Windows, `gstreamer` elsewhere, or `AUTOMATION_FRAME_BACKEND`) and recorded in every result; there is no fallback between backends. The container is validated first. For GStreamer, the engine writes only the one group of pictures containing the target time, decodes it with a named decoder (`openh264dec`, `libde265dec`, `vp9dec`, `dav1ddec`/`av1dec`), and selects the frame by presentation order; the run fails (`FRAME_SELECTION_AMBIGUOUS`) rather than guess. Every element's owning plugin is checked and the GStreamer `libav` plugin is refused. Media Foundation codec coverage is what the host provides (H.264 in-box; HEVC/VP9/AV1 need Microsoft extensions).

### Why not a vendored MP4Box.js fork

The earlier plan selected GPAC MP4Box.js (BSD-3-Clause) as a source fork. Every consumer here is Python, so a JavaScript fork would add a Node runtime and its package tree to the media supply chain without a caller. The container work these consumers need (parse, mux, defragment, extract, GOP cut) is implemented directly in ~700 auditable lines with no third-party dependency. `fork_source.py` remains as a pinned, opt-in importer if a JavaScript consumer appears; MP4Box.js is a reference implementation for differential testing, not a runtime dependency.

## Host remediation (`host_remediation.py`)

```console
python capabilities/media-engine/host_remediation.py inventory [--deep "C:\Program Files"]
python capabilities/media-engine/host_remediation.py retire --owner winget --package-id Gyan.FFmpeg.Essentials
python capabilities/media-engine/host_remediation.py retire --owner winget --package-id Gyan.FFmpeg.Essentials --apply
```

`inventory` is read-only and never executes a found binary: WinGet packages and links, Chocolatey, Scoop, the Uninstall registry, PATH, and optional bounded scans for copies bundled inside other applications. `retire` uninstalls only an exact package that inventory just attributed to a package manager, through that package manager, refuses while a legacy process is running, and re-inventories to verify. Bundled copies are reported, never deleted. Receipts contain private paths: keep them out of Git.

## Verification

```console
python capabilities/media-engine/security.py audit --repo-root .
python -m unittest discover -s tests -p "test_media_engine_*.py" -v
```

`audit` fails on any tracked source reference to FFmpeg/FFprobe/libav and on any dependency manifest naming a package that ships or loads libav. A line may name them only to disable or reject them, and must carry a `media-exit-guard:` marker; such lines are listed under `guarded_references`, never silently dropped. Live decode tests run against `tests/fixtures/media-engine/testsrc-h264-aac.mp4`, a 3-second synthetic test pattern.

## Proof ceilings

Unit and Linux GStreamer tests prove container correctness and libav-free decoding on Linux. They do not prove Windows Media Foundation behaviour on a given host, provider reachability, or that a host has no remaining bundled copy. The remaining live dimensions are tracked in the contract and in host certification issue #48: Windows MF live frame test, host process-tree trace showing no legacy process, retirement receipt, and a fresh NordVPN scan with the finding cleared.
