# Current implementation

`vela_optimizer_evidence` preserves the upstream typed schemas, scanners, prompts,
agent lifecycle, rule/property/statistics/cost/observability miners, structural
verifier, registry, and comparison APIs.

`cli.py` adds a versioned, explicit-input run envelope and file fingerprints.
`evidence_report.py` renders its recorded lexical observations. `config.py` has no
implicit file lookup or environment mutation. See the [README](../README.md) for
unknown-value semantics and the limitations of heuristic or LLM-produced data.

The original architecture/design plans remain as historical material under
`superpowers/` and in `DESIGN.md`. They do not establish implemented behavior or
successful live-engine validation. See [MIGRATION.md](../MIGRATION.md) for the
precise transformation record.
