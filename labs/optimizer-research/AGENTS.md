# Research agent guide

Read the xlab root AGENTS.md and the selected project's README/AGENTS.md first.
Keep optimizer-evidence and optimizer-scanner separate packages; the tools run independently of the teaching planner, TinyKV and Vela.

Use synthetic fixtures and mocked LLM clients for tests. Run with a temporary
HOME and XDG_CONFIG_HOME, and never read private engine trees or live credentials.
Do not transmit source snippets without the user's appropriate authorization.
Missing input, missing credentials and unsupported extraction must fail clearly;
never silently replace evidence with plausible fabricated analysis.

Do not commit generated output, JSONL queues, engine research reports, secrets,
or absolute private source paths. Preserve migration source hashes and record
transformations/exclusions in the manifest. No source cleanup or merge is implied
by a destination copy. Run scoped pytest, wheel/CLI smoke, Ruff check and format,
plus the root validation before publication. Disclose never-run integration tests.
