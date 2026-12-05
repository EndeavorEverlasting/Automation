# Moussaka source — example consumer handoff (public source only)

- User-designated canonical source: https://youtu.be/mCnYfVQvHhA
- Video ID: `mCnYfVQvHhA`
- Publicly indexed video title: **Authentic Greek Moussaka & Greek Salad | Akis Petretzikis**
- Two distinct subjects: moussaka and Greek salad. Do not attribute salad instructions to the main dish.
- Operator's personal recipe modifications: **KNOWN_TO_EXIST, DETAILS_NOT_YET_SUPPLIED**. Never reconstruct or mark them as video evidence.
- Transcript text, actual ingredient amounts, steps, segment boundaries and evaluations: **NOT_INGESTED** in this example.

## Dispatch instructions for Gemini (or an equivalent agent)

**Pass A — acquire audiovisual evidence.** Inspect the actual video and available provider captions. Produce a faithful timecoded VTT/SRT transcript (mark inaudible or disputed speech), and separately record video-only observations with exact approximate timestamps. Distinguish observations from conjectures and avoid fabricating inaccessible passages. Do not reveal private account/session data.

**Pass B — source-linked interpretation.** Automation first normalizes VTT/SRT through `acquire.py` or existing `social_insights.py`, yielding a JSON evidence receipt with `c0001` cue IDs and possibly `f0001` frame IDs. Given that actual receipt, generate `automation.agent-media-report/v1` using the schema/example in [AGENT_EVIDENCE_BRIDGE.md](../AGENT_EVIDENCE_BRIDGE.md). Use real section boundaries, cite only existing IDs, separate the two dishes, label ingredient quantities, temperature, duration, order, assembly, uncertainty, and disagreements. Do not infer the operator's substitutions.

**Pass C — compile and review.** Run `agent_evidence_bridge.py` to produce a linked transcript, analysis, spreadsheet-import CSV, website-draft JSON and a hash manifest, all in a new private directory outside Git. Validate findings against source evidence, explicitly incorporate operator-approved modifications only at the owning recipe consumer, and obtain publication authorization before changing the recipe spreadsheet or website. Source-linked agent output is still a proposal pending audiovisual review.

This public **consumer example** does not introduce recipe business logic to the provider-neutral Automation core. Gemini is an optional interpreter, not the owner of source truth, the contract, or downstream publication.
