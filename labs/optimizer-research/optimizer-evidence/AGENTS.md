# Optimizer evidence agent guide

Read this module's README and the root AGENTS before editing. Keep this research
package independent of Vela's executable optimizer and of optimizer-scanner.

- Use the installable `vela_optimizer_evidence` namespace. Preserve original typed
  domains and tests; add regression coverage before changing data semantics.
- Keep source roots, output destinations, and optional env files explicit. Never
  add private paths, home/checkout credential discovery, checkout cloning, or
  network calls to the default workflow or ordinary tests.
- Keep source and output separate. Do not commit generated JSON/reports, artifacts,
  caches, builds, credentials, or virtual environments.
- Candidate counts, regex matches, preset hints, LLM interpretations, and verified
  semantic findings are different things. Preserve that distinction in schemas,
  field names, reports, tests, and documentation. Unknown is not false.
- Do not restore the original hardcoded engine narrative/algebra/SQL templates.
  The three compatibility report scripts must remain evidence-only renderers.
- A verifier pass establishes structural completeness only. Never imply it opens
  source or proves an engine claim unless a new tested implementation actually does.
- Use synthetic Java trees and mocked LLM responses with isolated HOME and socket
  denial. External engine tests are explicit opt-in and must report skipped status.
- Run `python -m pytest -q`, `ruff check .`, and `ruff format --check .`. Inherit root
  Ruff policy. Build/install a wheel and run CLI/synthetic scan outside the checkout
  when changing packaging or CLI behavior. Report exact passed/skipped/blocked work.
- Update MIGRATION.md/JSON when changing the retained/excluded upstream mapping.
  Do not assign a new license or publish without explicit owner authorization.
