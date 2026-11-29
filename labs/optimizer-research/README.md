# Optimizer source research

These independent tools inspect optimizer source and organize research evidence.
The [teaching planner](../query-optimizer/README.md) lives in a separate topic.

| Tool | Python namespace | Origin | Purpose |
| --- | --- | --- | --- |
| [Optimizer evidence](optimizer-evidence/README.md) | `vela_optimizer_evidence` | xlab `py-optimizer1` | Typed evidence, lifecycle, rules, properties, statistics/cost, verification and comparison |
| [Optimizer scanner](optimizer-scanner/README.md) | `vela_optimizer_scanner` | xlab `py-optimizer2` | Configured Java/C/C++/Optgen source enumeration and analysis task queues |

Install each project independently using its `pyproject.toml`. Their namespaces
are intentionally separate: similarity of project names is not evidence that
the schemas or task protocols are compatible. No common interface has been
invented. Read each README before selecting a tool.

## Safety and evidence

- Supply engine source roots explicitly. Never scan private checkouts by default.
- Local environment files are opt-in; no automatic home-directory `.env` discovery.
- Source snippets sent to an LLM leave the machine. Use only authorized sources
  and endpoints; offline tests use synthetic inputs and mocked clients.
- Generated research, task queues, reports, caches and credentials stay outside
  Git. No historical engine results were imported.
- A scanner match is a candidate, not proof of optimizer capability. Claims must
  identify input provenance and distinguish inference from source evidence.

See [migration evidence](https://github.com/LiShuMing/vela/blob/8209b73480508977911c5463d080b3cf825e323e/docs/optimizer-research-migration.md) for source hashes,
transformations, exclusions, and validation boundaries. No license grant has
been added; the existing repository licensing caveat still applies.

Run `python tools/check_research_manifest.py` in this lab to verify imported files. Python 3.10+ is required.

Imported from Vela revision `8209b73480508977911c5463d080b3cf825e323e` (original directory `research`).
