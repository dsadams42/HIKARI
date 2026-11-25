# ADR 0002: Use bounded Codex CLI processes as the initial live reasoning backend

- **Status:** Accepted for the research prototype
- **Date:** 2026-11-25

## Context

HIKARI needs a programmatic reasoning boundary while local model infrastructure is unavailable. The installed Codex CLI 0.147.0 is authenticated through ChatGPT and exposes noninteractive JSONL execution, output schemas, and final-message files. Experimental app-server interfaces would add protocol and lifecycle complexity during the first sprint.

## Decision

Use one fresh `codex exec` subprocess for each bounded reasoning request. Invocation requires an explicit external-transfer authorization flag. Run without a shell, in an isolated temporary directory, with an ephemeral session and read-only sandbox. Disable native shell, code-host, browser, computer-use, app, plugin, hook, image, and goal feature surfaces. Supply the prompt over standard input, a unique JSON Schema file through `--output-schema`, and a unique result path through `--output-last-message`.

Accept a result only when all of the following hold:

1. The process exits with status zero.
2. JSONL events include `turn.completed`.
3. The final-message file exists and contains a JSON object.
4. The object passes local Draft 2020-12 JSON Schema validation.

The execution engine independently validates the returned object against its pre-invocation schema snapshot. Record observable events, a hash/count fingerprint instead of raw stderr, reported usage, CLI version, and backend configuration. Do not claim or require hidden chain-of-thought. Keep credentials outside configuration, prompts, logs, and repository files.

## Consequences

- Existing authenticated Codex access can be used without introducing an API-key dependency.
- Process startup overhead is accepted for isolation and reproducibility.
- CLI version behavior is an experimental dependency and must be recorded.
- The backend remains replaceable because project logic depends only on `ReasoningBackend`.
- Live execution is opt-in in the normal test suite; deterministic tests use an injected process runner.

## Alternatives considered

- **Codex app-server:** potentially useful later for persistent sessions, but currently experimental and unnecessarily complex for a bounded first backend.
- **OpenAI API/SDK:** not selected because no API integration or API key is required for this initial environment.
- **Interactive Codex prompts:** rejected as the runtime architecture because they do not provide a reproducible application-owned execution boundary.
