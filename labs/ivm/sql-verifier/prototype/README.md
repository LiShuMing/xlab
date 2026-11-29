# Historical prototype

These modules are the incremental-operator prototype supplied at task start, kept
with their original blob identities and relocation map in [`provenance.json`](../provenance.json).
They are not DuckDB/Iceberg acceptance evidence; current results live in
[design 0005](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0005-dbsp-iceberg-e2e.md) and [design 0013](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0013-dbsp-module-layout.md).

The prototype imports its dependencies as flat modules (`from ivm import Circuit`),
because unittest discovery puts this directory on `sys.path`. `ivm.py`,
`relational.py`, `backend.py` and `optimizer.py` here are aliases only: they
re-export the live implementations from `vela_dbsp.core`, `vela_dbsp.engine` and
`vela_dbsp.planner`, so the preserved tests still exercise the current code.

From the verifier directory:

```sh
python -m unittest discover -s prototype -p 'test_*.py' -v
python prototype/optimizer_experiment.py --seeds 7,19 --output /tmp/prototype-results
```

`test_run_sql.py` moved to `tests/` because it exercises the current
`run_sql.py` entry point rather than the prototype. This directory is not
part of the built wheel; it holds no packaging metadata of its own.
