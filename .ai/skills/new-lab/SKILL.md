---
name: new-lab
description: Scaffold a new self-contained mechanism lab under labs/<topic>/ that complies with xlab tier contracts, isolation rules, and all repository indexes.
---

# Creating a New `xlab` Lab

Follow this workflow whenever adding a new directory under `labs/<topic>/`.

## 1. Confirm Placement & Reuse First

1. Verify the topic belongs in `labs/<topic>/` (survives rewriting in another language; not a
   single-language syntax drill or pure prose note).
2. Choose a lowercase kebab-case name (`a-z`, `0-9`, `-`) with **no language name at topic level**.
3. Pick engineering language from primary defaults: **Python, Rust, Go, TypeScript** (avoid C++
   unless low-level/hardware mechanism explicitly requires it).
4. Check reuse before writing code:
   - LLM client / SQLite / vector / retrieval / redaction / URL / circuit breaker -> depend on `norma`.
   - Offline benchmark JSON envelope & HTML report -> reuse `labs/libs/` and `labs/lab-viewer/`.
   - Zero-dependency hand-rolling is valid only when teaching the mechanism itself is the goal.

## 2. Create Minimum Required Structure

Create `labs/<topic>/` with:
- `README.md`: top-level prerequisites (OS/kernel/GPU/language version), architecture overview, and exact run commands.
- `AGENTS.md` (**<= 150 lines**): 6 concise sections — (1) 定位与 Non-Goals, (2) 内部架构与依赖方向, (3) 硬性不变量, (4) 权威验证命令, (5) 复用边界, (6) 已知陷阱（Pitfalls）. Keep roadmaps in `ROADMAP.md`, not `AGENTS.md`.
- `Makefile` (recommended): expose `help`, `doctor`, `test`, `clean`; write all runtime artifacts to `.local/`.
- Offline test suite (`tests/` or language-native tests): deterministic, loopback-only, zero network/credentials by default.

## 3. Register in Every Single Source of Truth

Update all required manifests in the same change:
1. `labs/README.md` — add one table row in `labs/` index.
2. `PROJECTS.md` — add one row in `主题实验室（labs/）` (and task routing if helpful).
3. `tools/modules.toml` — add `[labs.<topic>]` with `tier`, `langs`, `network_policy`, `offline_test` (Tier 1/2) and/or `doctor` (Tier 3), `ruff_paths` (+ `ruff_format = true` for new Python labs), optional `allowed_deps` / `layers` / `forbidden_imports`.
4. `tools/ci_scope.py` — wire CI scope if adding a new offline test suite.

## 4. Verify Before Committing

```bash
python3 tools/lab.py info <topic>
python3 tools/lab.py test <topic>      # or `doctor` for Tier 3
python3 tools/lab.py lint <topic>
python3 -B -m unittest discover -s tools -p 'test_*.py' -v
python3 tools/check_formatting.py
python3 tools/check_repo_hygiene.py
bash tools/healthcheck.sh --fast
```
