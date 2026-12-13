# datus-lab

Read the repository root `AGENTS.md` and `RULES.md` first. Keep this lab self-contained and isolated from sibling language trees and other labs.

- Keep all rendered configs, workspaces, exported CSVs, Datus state, and verification evidence under gitignored `.local/`. Never commit `.local/` artifacts or generated databases.
- Reuse the external Datus checkout (`$DATUS_REPO`, default `$HOME/work/Datus-agent`) and its `.venv` in place. Never deep-copy `Datus-agent` or duplicate its Python virtualenv into `xlab`.
- Never hardcode absolute user home paths in tracked files; resolve paths from environment variables or `$HOME`.
- Never write API keys, tokens, URLs from `$HOME/.env`, or credentials into rendered configs, logs, fixtures, or commits. Always keep `${LLM_*}` / `${ENV_VAR}` placeholders in YAML and inject only the `LLM_*` allowlist (`datus_lab.env_loader`) into child processes in memory.
- When `LLM_BASE_URL` targets a remote HTTPS endpoint, never feed private Cygnus prose, notes, or paths into Datus; enforce the 9-column governance allowlist in `datus_lab.cygnus_export` (or use `--synthetic` / a local loopback model).
- Keep `datus-lab` itself stdlib-only so `make test` runs offline without external dependencies.
- Never start, stop, or kill external processes implicitly; OTLP receivers (such as Jaeger on `:4318`) are managed explicitly by the user.
