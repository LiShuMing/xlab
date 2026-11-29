# Planner agent guide

Follow ../../AGENTS.md and README.md. Preserve the `vela-optimizer` distribution
and CLI, and the `optimizer`, `volcano`, and `cascades` imports. This is a
planning simulator independent of both SQL execution engines and research tools.

Preserve predicates, relation identity, aliases, aggregate functions, and memo
equivalence. Reject SQL outside the algebra's supported scope. Costs remain
illustrative unless calibrated by recorded measurements. Start new rules with
semantic counterexamples and run nonempty unittest discovery plus Ruff.
