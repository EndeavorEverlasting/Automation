# Provider-neutral agent media evidence bridge

**Owner:** Automation / `media-transcript-acquisition` (additive; no competing downloader/transcriber).
**Contract:** `automation.agent-media-evidence-bundle/v1`.
**Implementation:** `agent_evidence_bridge.py` (Python 3.11+, standard library only).
**Proof:** Offline deterministic compilation and isolated subprocess tests; actual media, Gemini capability, audiovisual accuracy, and live consumer deployment are **not certified**.

## Why

A human or Gemini/Claude/OpenCode/local vision model may research a video, but it must not become the source of record for transcripts, ingredients, procedures, or private edits. Automation independently owns media provenance, evidence ID validation, acceptance of *proposals*, and portable review-only artifacts. The consumer (recipe spreadsheet, website, knowledge base, document) owns its domain rules and publication authority.

## Existing prerequisites and canonical owner

Prefer `acquire.py` for actual timestamped captions or an externally supplied timestamped VTT/SRT. If the source also requires image/video frames, use `social_insights.py` and file-only processing constraints. The open research transcript PR #50 offers `automation.research-transcript/v1` if independently integrated; it is **not** assumed merged or host-certified. Do not fork its exporter, the downloader, or ASR. For silent video processing use `VIDEO_PROCESSING.md`; no audio playback in hidden jobs.

### Two-pass agent workflow (Gemini optional, not privileged)

1. Give the agent the source URL and ask it to inspect the video and transcript. When no source captions exist, it may produce a timestamped **VTT/SRT** transcription with uncertainty marked; never present guessed speech as source captions.
2. Normalize that transcript with the existing CLI, or reuse an existing verified evidence receipt:

   ```powershell
   python capabilities/media-transcript-acquisition/acquire.py --url 'https://youtu.be/mCnYfVQvHhA' --captions-file 'C:\private\moussaka.vtt' --strategy offline --out 'C:\private\moussaka-evidence.json'
   ```

   If captions are directly accessible on the host, omit `--captions-file` and `--strategy offline`. Provider access is not guaranteed. Outputs remain outside Git.
3. Supply the normalized evidence packet with its `c0001` cues and optional `f0001` frames to Gemini (or another agent). Request strict `automation.agent-media-report/v1` JSON: timestamped sections, measurements, ingredients, steps, techniques, unresolved questions, findings tied **only** to real evidence IDs. Separate moussaka and Greek salad. Never put private operator tweaks in source claims.
4. Compile locally without a Gemini SDK/API call, cloud upload, Google Docs account, website publication or spreadsheet mutation:

   ```powershell
   python capabilities/media-transcript-acquisition/agent_evidence_bridge.py --evidence 'C:\private\moussaka-evidence.json' --agent-report 'C:\private\gemini-report.json' --out-dir 'C:\private\moussaka-review-bundle'
   ```

   Omit `--agent-report` for a transcript-only initial bundle. Optional separate edit proposals: `--operator-changes 'C:\private\changes.json'`. Such proposals never become independently authenticated approval.

## Input contracts

Evidence: `automation.media-transcript-evidence/v1`, `automation.social-media-insights/v1`, or, after PR #50 integration, `automation.research-transcript/v1`. Recognized YouTube ID and evidence-present status required. Creates `c0001` IDs for unnumbered cues, preserves present IDs; every frame has a SHA-256 hash. Input hashes prove local bytes, **not** audiovisual correctness.

Agent report: real section windows, source video ID, observed model ID, structured findings and evidence references. **The following is synthetic syntax only, not extracted video content:**

```json
{
  "contract": "automation.agent-media-report/v1",
  "source": {"provider": "youtube", "video_id": "mCnYfVQvHhA"},
  "agent": {"provider": "gemini", "model": "observed-model-id"},
  "sections": [
    {"id": "main-dish", "title": "Moussaka", "start_ms": 0, "end_ms": 10000},
    {"id": "side-dish", "title": "Greek salad", "start_ms": 10000, "end_ms": 20000}
  ],
  "findings": [
    {"id": "item-1", "section_id": "main-dish", "kind": "observation", "label": "Synthetic example", "value": "Not a statement about source", "unit": "", "evidence_ids": ["c0001"]}
  ]
}
```

Replace example section timing, content and references with the actually observed evidence packet. Permitted kinds: `ingredient`, `instruction`, `measurement`, `timing`, `technique`, `observation`, `evaluation`. Invalid, nonexistent, or out-of-section evidence references fail closed. A valid reference only establishes that a claim **points at** a cue/frame; it does not prove that the claim is entailed by the evidence.

Personal adjustments are a **separate input**, never a source rewrite:

```json
{"contract":"automation.operator-change-proposals/v1","changes":[{"finding_id":"item-1","proposed_change":"Placeholder: actual operator tweak only after supplied"}]}
```

## Outputs (private, generated, review-only)

| File | Consumer role |
|---|---|
| `transcript.md` | Time-linked normalized cue text; audiovisual accuracy not verified |
| `analysis.md` | Section-separated agent proposals with evidence links and operator changes segregated |
| `spreadsheet-import.csv` | Portable rows with formula-injection protection; **not** a workbook update |
| `website-draft.json` | Structured findings; `publishable: false` until independent review |
| `manifest.json` | Input/output SHA-256 hashes, counts, status, proof ceiling, no-publication receipt |

Success returns `BUNDLE_COMPILED_REVIEW_REQUIRED` and exit 0, not completed or published recipe. Invalid inputs return `BLOCKED` and a typed reason (exit 2). No existing output directory is overwritten. Output under the Automation repository is rejected. Never commit source video, private transcript, image, model response, or personal changes.

## Tests and seam review

```sh
python -m unittest discover -s capabilities/media-transcript-acquisition/tests -p 'test_agent_evidence_bridge.py' -v
```

Owner: existing Automation media evidence capability. Normal consumer needs only evidence packet, optional agent report and separate changes, output directory and versioned contracts; no Gemini SDK, MoonWake registry, donor checkout or Google credential. Tests cover isolated CLI consumer, normal, blocked, mismatched-source, citation, section-contamination, immutable-output and CSV formula cases. **Real video and host observation are not proven.**

For the requested video see `examples/MOUSSAKA_SOURCE_HANDOFF.md`. It is a public consumer example, not a claim that the actual recipe has been transcribed or the operator's changes are known.
