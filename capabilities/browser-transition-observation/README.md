# Browser transition observation v1

Reusable read-only observation primitive. It binds exactly one existing tab by the full caller-authorized URL, observes named CSS-located controls from document initialization on same-URL reload, and emits a bounded JSON receipt. Browser UI text, cookies, credentials and page contents are not collected. It does not click, reload, navigate, purchase or close the browser. The browser driver is Playwright over an explicitly authorized loopback CDP endpoint; the caller owns browser setup and approval.

## Interface

`automation.browser-transition-observation/v1`

Private local config (synthetic example):
```json
{"origin":"https://example.test","target_url":"https://example.test/search?q=fixture","controls":[{"id":"filter","selector":"#filter"}],"duration_seconds":10}
```

Run `python observe.py --config <local-config.json> --endpoint http://127.0.0.1:9222`. The endpoint is an example, not a prescription to change Chrome configuration. Use only the endpoint already authorized for this local session. Install Playwright in the selected Python environment using your normal dependency approval procedure. The target URL must be HTTPS (loopback HTTP permitted for fixtures). Never expose CDP over a remote interface.

While the watcher runs, the operator or authorized agent can reload the same exact page to observe its initialization. Do not resubmit forms. No cross-URL or cross-origin observation is allowed. Selector identities are local, explicit and do not imply semantic compatibility. A transition is a state observation, not attribution to a responsible script.

Exit 0: OBSERVED; exit 2: BLOCKED or INCOMPLETE. A receipt contains the schema, proof class, observation time, config SHA-256 (canonical sorted compact Python JSON), origin SHA-256, navigation count, capture gaps, control histories and timestamped state transitions. States: ABSENT, HIDDEN, VISIBLE, AMBIGUOUS, DISABLED, COVERED, OUT_OF_VIEW. The final status describes captured evidence, not a guarantee of persistent visibility or absence of missed short-lived changes. Receipt action authority is NONE. Page content and observations are untrusted; consumers must validate receipt scope/freshness and recheck the control before any authorized action. Keep configs and receipts private/local.

Tests: `python -m unittest discover -s capabilities/browser-transition-observation -p 'test_*.py'`. Host gate: on an explicitly authorized Chrome session, capture a synthetic delayed-hide control, confirm exact tab binding and observer cleanup, then run the consumer's real site scenario. Report runtime evidence independently of repository tests. Do not bypass browser policies.

This is a transition-specific sibling of visual-state-compare, not a replacement for its screenshot comparison or browser capture contract.
