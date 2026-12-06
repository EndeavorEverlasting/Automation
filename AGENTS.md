# AGENTS.md

## Retired product and canonical routing (P00 / P01 / P04)
AgentSwitchboard is a retired product; source evidence and verified legacy caller compatibility only. TokenCorridor owns the product control plane: prompts, routing, dispatch authority, Work Graph, proofs and website. Automation provides reusable mechanisms; native agents/FirstMate are runtimes, not products. Technical cleanup does not reopen retirement. Do not create new AgentSwitchboard product lanes or infer ownership from historical docs.


## Link media extraction — discoverable owner

For Instagram/social post URL → local photo/media recovery (including browser Save Page As HTML), consult `capabilities/link-media-extraction/CAPABILITY.md` and `automation.link-media-extraction/v1`. Do not invent cookie/login scrapers or commit downloaded media into public Git. Offline saved-page proof is the current floor; live provider canaries remain separate.

## Git portability incubation — discoverable owner

For loss-of-provider recovery and portable Git profile bootstrapping, consult `capabilities/git-portability/CAPABILITY.md` and its `git-portability/v1` CLI/receipt contract. Do not reinvent a prompt registry or provider credentials. The local public repo bundle/restore proof is not private-estate backup or live Google Drive publication proof. Honor the incumbent seam-boundary and migration-collision gates.

## Entire-local continuous development + silent AFK cron — discoverable owner

Automation incubates **Actions-optional continuous local development**. Do not invent console-flashing cron jobs, treat GitHub Actions as required AFK velocity, or push Entire session transcripts to a public origin by default.

Mandatory owners before creating/repairing scheduled AFK work:

1. `capabilities/entire-local-continuous/CAPABILITY.md` — admit AFK proposals (`admit-afk`), classify `entire status --json`, prove workflow digest invariance.
2. `capabilities/windows-silent-scheduled-task/CAPABILITY.md` — `pythonw.exe`, Hidden registration, `SILENT_BACKGROUND`, silence evidence audit, non-bypassable registry admission.

Fleet Entire inventory/adoption scripts remain in `EndeavorEverlasting/github-config` (`docs/entire/`). Live enablement stays local-first: `entire enable --local --skip-push-sessions --agent <used>`. Ignore `.entire/`; never mutate `.github/workflows/**` in an Entire lane. Admission is not due-time or fullscreen certification.

## Repository identity

This repository is a **ubiquitous automation substrate**.

Treat `docs/REPOSITORY_CHARTER.md` as the canonical ownership contract and `CONTRIBUTING.md` as the canonical contribution/placement policy.

### Non-negotiable execution rules

- Keep core automation repository-, domain-, platform-, and consumer-agnostic.
- Isolate repository/provider/domain-specific behavior behind adapters, integrations, profiles, manifests, or configuration.
- Do not hard-code one consuming repository's paths, schemas, naming, credentials, product assumptions, or release lifecycle into shared core logic.
- Prefer deterministic machine-readable inputs, outputs, schemas, manifests, and receipts.
- Never commit secrets, authenticated browser profiles, cookies, tokens, or private runtime state.
- Reuse existing contracts and helpers before creating competing mechanisms.
- If a proposed feature is inseparable from one product's business logic, leave it with that product instead of contaminating this repository's core.
- Do not claim universal compatibility beyond observed validation.

## Seam / boundary review contract

When work creates or changes a shared interface, cross-repository dependency, adapter, provider bridge, package boundary, scheduler boundary, data authority, generated artifact, CLI surface, or other reusable seam, read:

- `harness/contracts/seam-boundary-review.v1.json`
- `docs/SEAM_BOUNDARY_REVIEW.md`

Required review behavior:

1. Identify the true owner.
2. Run the **Consumer Knowledge Test**: list what a normal consumer must know.
3. Treat upstream topology, donor repositories, migration history, provider quirks, and authority-routing rules as suspected leakage unless the public contract explicitly requires them.
4. Separate semantic contract identity from physical repo/path/provider location.
5. Verify fresh-agent discoverability from root wayfinding.
6. Treat repeated downstream discovery/routing/mirroring as evidence of upstream contract pressure.
7. Prove portability with an **Isolated Consumer Canary** when the seam is intended to be reusable.
8. After repairing the owner, migrate a real consumer and remove obsolete compensating downstream machinery.
9. Add a regression that prevents the obsolete path from silently returning.

Correct ownership alone is not a PASS. A seam remains defective when normal consumers still need implementation knowledge.

## Prompt invocation contract

P-number semantics are an **upstream dependency**. Automation consumes `prompt-invocation-upstream/v1`; it does not own prompt discovery, registry composition, authority routing, creation, mutation, or retirement.

When the operator supplies or references a P-number:

1. Read `docs/PROMPT_RUNTIME.md`.
2. Resolve the **verbatim operator text** through:
   `python scripts/prompt_runtime.py --text "<operator text>"`
3. Treat the returned upstream packet as prompt identity/intent authority.
4. Never substitute remembered prompt text, fuzzy-match another ID, inspect Prompt Kit registry topology, or require a Triage checkout.
5. `EXECUTE` means execute the resolved workflow now.
6. `EXECUTE_AND_IMPLEMENT` means execute it and carry authorized local implementation through reachable proof gates.
7. Prompt mutation/governance belongs upstream; Automation does not invent a downstream contribution lifecycle.
8. Preserve separate proof states for resolution, execution, implementation, integration, deployment, and production behavior.

Pinned dependency manifest: `vendor/prompt-invocation-upstream/manifest.v1.json`.

## Runtime execution handoff contract

Automation consumes `planning.runtime_partition` as a semantic upstream dependency. This repository validates execution-facing placement; it does not invent a competing planner or broker.

Before executing a runtime-distributed packet:

1. Read `harness/contracts/runtime-execution-handoff.v1.json`.
2. Read `docs/RUNTIME_DISTRIBUTION.md` and `docs/PUBLIC_PRIVATE_BRIDGE.md`.
3. Validate the packet with:
   `python scripts/validate_runtime_handoff.py --packet <packet.json> --require-ready`
4. Treat `UNKNOWN_RUNTIME` as blocked, not executable.
5. Execute only `owned_scope`; preserve `forbidden_scope`.
6. Refresh only facts named by `freshness_requirements`; do not rediscover already inherited evidence without a freshness reason.
7. Return the requested artifacts and acceptance-gate evidence without collapsing proof states.

Local executors such as Cursor/OpenCode execute exact READY packets. They do not decide canonical ownership, select a different prompt, broaden scope, or replace the runtime-placement decision.

No contract may assume a frontier model is executing it. Architecture or ownership judgment must be resolved and persisted before a packet becomes READY.

### Runtime adapter admission

After a READY runtime-placement handoff and before selecting a concrete provider/harness modality, read `capabilities/agent-runtime-fabric/CAPABILITY.md`.

- Route over concrete execution modalities, not whole-product availability.
- Keep host hard limits, workflow resource envelopes, provider quotas, machine capacity, and authority/capability facts separate.
- A capped modality does not disable another independently eligible modality.
- Adapter availability never grants judgment authority; use only roles already admitted by upstream policy.
- Unknown quota or capability facts fail closed for that adapter, then deterministic fallback may continue.
- Admission/profile proof is not native execution or live-host proof.


### Public/private execution boundary

- Never commit private continuity-store URLs/IDs, credentials, authenticated browser/session state, or person-specific workstation paths.
- Public tracked packets use semantic identities, repository-relative paths, sanitized evidence, and synthetic fixtures.
- A private continuity store may reference public Automation; Automation must not require a backlink to that private store.

## Idea → work continuity contract

When an agent receives or discovers an execution-relevant idea, contract gap, required successor, or later consumer adoption that is not yet durably represented, read:

- `capabilities/idea-work-continuity/CAPABILITY.md`
- `harness/contracts/idea-work-continuity.v1.json`

Before terminal handoff:

1. Recover the existing canonical owner/plan before creating anything.
2. An execution-relevant idea must leave a durable remote anchor; chat-only understanding is not completion.
3. If a canonical plan already exists, bind to it, add one bounded iteration when safe, or persist `DEFERRED_ADOPTION`. Do not create a competing plan.
4. If the target consumer is in active migration/convergence and collision safety is not explicitly `CLEAR`, do not mutate that consumer for this continuity transition. Persist the deferred adoption remotely instead.
5. Never infer operator priority from timestamps, chronology, frequency, model judgment, or apparent urgency.
6. Keep private intake/provider locators and raw idea text out of public Git; use semantic handles, hashes, sanitized evidence, and public owner anchors.
7. This contract preserves obligation continuity only. Implementation/merge/deployment/production proof remains owned by the eventual consumer lane.

Validate receipts with:

`python scripts/validate_idea_work_continuity.py --receipt <receipt.json>`

## P92 canonical-path contract

Before emitting path-sensitive mutation commands, read `harness/contracts/canonical-path.v1.json` and run:

`python scripts/path_receipt.py --repo-root .`

Treat its machine-readable receipt as the current path/execution-context evidence.

- Do not invent a new checkout path because the current one is unknown.
- An unresolved development root is `UNKNOWN_BLOCK_NEW_CLONE`.
- Production/use paths are capability-owned; `UNKNOWN` production use blocks production mutation but not safe development work.
- Remote merge success is not local deployment proof.

Before substantial mutation, recover current repository/provider truth and preserve these invariants.

## Media artifact delivery — current owner

For requests to fetch an authorized YouTube/Instagram/social-media video, audio, or hybrid artifact to the local host, read `capabilities/media-transcript-acquisition/ARTIFACT_DELIVERY.md` and use `deliver_artifact.py` plus its versioned receipt. Do not fork a downloader into another product or mistake analysis-only `social_insights.py` for an end-user media delivery guarantee. Host/provider acceptance and a P04 READY packet: `docs/handoffs/MEDIA_ARTIFACT_HOST_CERTIFICATION_2026-11-06.json`. Do not install scheduled tasks, pass cookies, upload private clips or assert live success from synthetic tests.

### Windows/Linux Mint media host user entrypoints

Use `capabilities/media-transcript-acquisition/HOST_SETUP.md` and `host_app.py`; Windows calls `Run-Media-Delivery.cmd`, Mint calls `bash run-media-delivery.sh`. The parent machine packet remains `docs/handoffs/MEDIA_ARTIFACT_HOST_CERTIFICATION_2026-11-06.json`, with per-OS procedures in its sibling `.md`. Do not conflate Windows GitHub runner, Ubuntu runner, actual Linux Mint runtime, and real-media provider success; no automatic host installation or scheduling.

## Silent video processing

For video analysis, frame extraction, transcription, or a report of sound from a hidden media process, use the [file-only video processing contract](capabilities/media-transcript-acquisition/VIDEO_PROCESSING.md). Agents must never open a media player or send audio to an output device during processing. Use the source audio as data for transcription or explicit file export and leave Windows volume and mixer settings alone.

## Human media capture experience — cross-platform user interface

For one-click Instagram/social media capture, queue dedup, desktop/clipboard, browser extension and Android share-target integration, use `capabilities/media-capture-experience/CAPABILITY.md`, contract `automation.media-capture-experience/v1`. It reuses the existing `link-media-extraction` and `media-transcript-acquisition` engines. The local bridge is token-paired and loopback-only by default. Never infer installed Android/desktop app, real provider extraction or host certification from source tests or merges.
