# Environment Capability Report

**Observed:** 2026-11-25
**Scope:** Read-only inspection plus one bounded synthetic Codex invocation. No credentials were read or printed.

## Repository

- Independent local Git repository at `C:\Users\doped\light\HIKARI`.
- Development branch: `feat/initial-substrate`, based on clean local `main` at `8a6f5a6`.
- No remote is configured.

## Python

- Global Windows aliases for `python`, `python3`, and `py` do not resolve to a usable Store installation.
- Anaconda Python 3.9.12 exists at `C:\Users\doped\anaconda3\python.exe`.
- Invoking that binary outside Conda activation fails to load `_ssl` because `Library\bin` is absent from the process DLL search path. `conda run -n base` restores SSL and pytest successfully.
- `uv` is installed and already manages CPython 3.12.13, 3.13.14, and 3.14.6. HIKARI selects Python 3.12.13 for conservative dependency compatibility.
- Global pytest is 7.1.2. Pydantic is not installed globally. HIKARI now uses an isolated `.venv`, Python 3.12.13, and the committed `uv.lock` dependency lock.

## Codex

- Installed CLI: `codex-cli 0.147.0` at `C:\Users\doped\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe`.
- Authentication: ChatGPT login is configured. No stored OpenAI API key was reported by the redacted doctor command.
- `codex exec` exposes stdin prompts, JSONL traces, JSON Schema output constraints, separate final-message output, read-only sandboxing, ephemeral sessions, and user-config isolation.
- `app-server` and `exec-server` are experimental. `exec-server` is an execution-environment service rather than a reasoning API. The installed `mcp-server` command is already deprecated/removed in newer Codex releases and will not be used.
- A bounded nested probe completed in 4.7 seconds with exit code 0 and returned `{"message":"hikari-runtime-ok","value":1}`. The JSONL trace contained `thread.started`, `turn.started`, `item.completed`, and `turn.completed` plus usage.
- The implemented `CodexCliBackend` subsequently passed its opt-in integration test with a schema-constrained `{"status":"ok"}` result after native execution/browser/app/plugin surfaces were disabled. Its ordinary failure-mode tests use an injected process runner and make no external call. Live transfer is blocked unless the caller explicitly authorizes it.
- Probe usage was 15,844 input tokens (10,496 cached) and 16 output tokens, demonstrating that even trivial Codex-harness calls carry substantial context overhead.
- The probe emitted a model-cache compatibility error and PowerShell shell-snapshot warning despite successful completion. The backend must treat stderr as diagnostic data and gate success on exit status, completion event, nonempty result, and local schema validation.
- `codex doctor --json` reported provider reachability and WebSocket handshake success. Its overall status was `fail` because the noninteractive terminal uses `TERM=dumb`; rollout/state inventory inconsistencies were warnings. Neither blocked the probe.
- The installed CLI reports a newer version available. HIKARI pins observed behavior to 0.147.0, detects and records the invoked CLI version, and does not update it during this session. When no model is explicitly configured, the run records that the CLI default is unpinned rather than implying a fixed model.

## Credentials and external services

- `OPENAI_API_KEY` was not present in the process environment or repository env files. HIKARI does not require it for the selected local CLI integration.
- `FIRECRAWL_API_KEY` was not present in the process environment or repository env files.
- No Firecrawl call or external evidence transfer was attempted. The first acquisition implementation will remain provider-neutral until credential handling and data-transfer authorization are explicitly established.

## Initial conclusion

The local environment supports the implemented Python 3.12 substrate and bounded authenticated Codex subprocess execution. Live Codex use is feasible but expensive enough that deterministic tests and the mock backend remain the default development path.
