# Automation Media Engine — complete FFmpeg supply-chain exit

**Canonical owner:** Automation's reusable media-processing capability. **Decision:** FFmpeg, FFprobe and libav* cannot remain production dependencies for the successor engine. The earlier optional-FFmpeg route is not parent acceptance.

Machine-readable contract: `harness/contracts/media-ffmpeg-exit.v1.json`.

## Adopted upstream source / downstream fork

Selected source: [GPAC MP4Box.js](https://github.com/gpac/mp4box.js), BSD-3-Clause, Git commit `ba75abc9138d2dcb1e7759aeff1a55bc060ad54e`, upstream package `2.6.0`. Its MP4 parser, track/sample extraction and segmentation provide the container-processing foundation. It does not supply every audio/video codec, encoding or image frame decoder.

Build and own an in-repository source fork under `capabilities/media-engine/vendor/mp4boxjs`. Keep the upstream source and BSD license intact and attributed; write Automation adapters alongside it. Do not fetch an unpinned CDN module during normal operation.

Local agent, in an isolated worktree with reviewed upstream access:

```console
python capabilities/media-engine/fork_source.py
python capabilities/media-engine/fork_source.py --apply
```

The first command is read-only. The second imports exactly the pinned source without running npm scripts or installing anything. It does not create a separate GitHub fork repository; an **in-repository vendored source fork** is the intended ownership model. Imported != built, tested, deployed or host-certified. Run dependency/license audit, isolated reproducible install with scripts disabled, build and source tests before integration.

## Implemented first slice

```console
python capabilities/media-engine/security.py audit --repo-root .
python capabilities/media-engine/security.py inventory
python capabilities/media-engine/security.py inspect --input /private/clip.mp4
python -m unittest discover -s tests -p test_media_engine_security.py -v
```

`audit` inspects tracked executable-source references, returns nonzero while FFmpeg references remain, and emits typed metadata. It is not a proven SBOM or runtime trace. `inventory` locates and hashes PATH-resolved FFmpeg/FFprobe executables without changing the host; it does not find every bundled copy. The bounded ISO-BMFF inspector parses only top-level container headers without invoking a media executable or decoding codecs. It is not a media safety certification and it does not replace MP4Box.js.

## Canonical migration order

1. **Security incident:** operator screenshot identifies NordVPN vulnerability detection of FFmpeg 9.0.2, critical label. CVE, exact install path and owning package are UNKNOWN. Do not run vulnerable codec processes on untrusted media. Do not dismiss scanner findings.
2. **Fork:** import, audit, build and test pinned MP4Box.js source within Automation. Preserve license, full provenance and upstream monitoring. Reject symlinks, unreviewed install scripts and unexpected transitive FFmpeg requirements.
3. **Container backend:** implement MP4 mux/remux, demux/sample extraction, metadata and fragmentation on the fork; test malformed sizes, decompression bombs, streams, and content-hash receipts. No silent fallback.
4. **Codec backend:** evaluate non-FFmpeg codecs and platform-native APIs for MP3 conversion, audio extraction, video frame decoding, thumbnails and caption workflows. Windows Media Foundation is a candidate, not proof of Linux parity. Do not substitute PyAV or GStreamer-libav as hidden FFmpeg.
5. **Consumer adoption:** migrate `media-transcript-acquisition/adapters/ffmpeg_files.py`, `inspect_local_video.py`, `social_insights.py`, `deliver_artifact.py`, `host_app.py`, `media-capture-experience/capture.py`, installer/setup logic and tests. Coordinate with open PRs #50 and #52; do not overwrite their writers. PR #64 owns the current dependency-reduction layer.
6. **Uninstall only by verified ownership:** local agent inventories the exact 9.0.2 executable path, package ID, installer manifest, executable hash and dependent applications. After parity and rollback are established, stop dependent processes, uninstall by the owning package manager where applicable, locate bundled copies, and verify process tree and file integrity. Do not delete arbitrary executables, disable malware defenses or alter unrelated applications.
7. **Certification:** require exact-head tests and review, dependency/SBOM audit, zero ffmpeg/ffprobe invocation or linked libav libraries, Windows + Linux Mint live capability parity and private evidence, merged mainline readback, deployed host state and a fresh NordVPN scan showing finding resolved. Host certification issue #48 remains authoritative for live machine acceptance.

## Proof ceilings

Repo source and unit-test proof are not fork-import proof. A clean source audit is not a complete transitive dependency audit. A missing PATH executable is not removal of a bundled installation. Passing GitHub Actions does not certify Windows. A vulnerable application warning is not proof of infection. All outstanding dimensions remain NOT_PROVED until separately observed.

## Host runtime boundary

Actual host removal and user desktop tests require local runtime access. Agent should perform all discoverable work autonomously under the user's instruction, preserving workstation usability and existing applications, and return a redacted, checkable receipt. Never publish full Windows paths, private media URLs, user data or raw scan results.
