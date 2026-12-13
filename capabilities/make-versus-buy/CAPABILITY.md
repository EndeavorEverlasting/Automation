# Make-versus-buy decision component

Contract `automation.make-versus-buy/v1`. Automation owns the pure model; consumers own currency, sources, actual pricing, domain assumptions, saved state, and decisions. New operation distinct from existing document/media/dispatch capabilities. No private input or runtime data belongs in Git.

Import `evaluate` from `core.mjs`; pass exactly five string fields documented in `capability.v1.json`. Both linear costs are calculated using BigInt in 1/10000 currency units. Output includes copied inputs, exact costs, comparison, rational crossing (including negative/zero), and earliest nonnegative integer at which each alternative is strictly cheaper, if any. This earliest quantity is not a claim that the alternative remains cheaper forever. Equal lines and parallel lines have no unique crossing. A fractional crossing is not an integer equality. No rounding or floating-point arithmetic enters the model.

Use a consistent currency; label it in the consumer UI. This model assumes linear nonnegative costs. Actual printing may require a distinct batch/tier/waste adapter. No purchasing, network calls, account changes, or provider access. Production path UNDECLARED.

Run `node capabilities/make-versus-buy/test.mjs`. For the optional static browser adapter, serve the capability directory using any local static server (e.g. `python -m http.server --bind 127.0.0.1` from the capability root), then open `/adapters/browser/`. No backend application or cloud hosting required. Direct file URLs may block ES modules. Browser interaction, consumer integration and deployment require independent proof. The manifest is the minimal discovery/context seam; no consumer needs a donor path, identity or prompt history. Synthetic examples only.
