# HIKARI guided launcher design

## Intent

Provide a double-click entry point for Windows and macOS so a local scientist can start
the HIKARI workbench without remembering terminal commands. The launcher should make
prerequisite installation and authentication visible while preserving experimental
reproducibility.

## Goals

- Add a Windows `.bat` launcher and a macOS `.command` launcher at the repository root.
- Resolve the repository root relative to the launcher rather than the current directory.
- Install `uv` from Astral's official installer when it is missing.
- Install Codex CLI from OpenAI's official installer when it is missing.
- Verify Codex authentication and invoke the interactive login flow when needed.
- Display the installed Codex version and ask before running `codex update`.
- Synchronize the Python 3.12 HIKARI environment through `uv sync`.
- Start the Streamlit workbench on localhost and open the default browser.
- Fail visibly with actionable guidance instead of silently continuing after a required
  prerequisite or authentication failure.
- Allow noninteractive deterministic testing without downloading software, updating tools,
  opening a browser, or starting a persistent server.

## Non-goals

- Producing a signed Windows installer, macOS application bundle, or system service.
- Silently accepting licenses, credentials, or external-transfer authorization.
- Automatically upgrading Codex without user confirmation.
- Exposing the Streamlit server beyond localhost.
- Replacing the existing CLI and documented manual startup path.

## Approaches considered

1. **Guided launcher — selected.** Install missing prerequisites automatically, verify
   authentication, ask before updating an existing Codex installation, then launch HIKARI.
   This balances accessibility and reproducibility.
2. **Unconditional update on every launch.** Simpler, but it can change the experimental
   reasoning runtime without a deliberate user decision and may introduce compatibility
   failures immediately before a run.
3. **Strictly pinned Codex version.** Maximizes reproducibility, but creates avoidable friction
   for ordinary users and requires HIKARI releases to manage every CLI upgrade.

## Implementation

The root launchers delegate to platform-specific scripts under `scripts/launchers/` so the
double-click files remain small. Each platform script follows the same ordered state machine:

1. Resolve and enter the repository root.
2. Locate `uv`; if absent, run the official platform installer and refresh the expected
   user-local path.
3. Locate `codex`; if absent, run the official platform installer and refresh the expected
   path.
4. Run `codex login status`; if unauthenticated, run `codex login` and verify again.
5. Print `codex --version`; unless updates are explicitly skipped, ask whether to run
   `codex update`, defaulting to yes. Print the resulting version.
6. Run `uv sync --python 3.12 --extra dev`.
7. Select the configured localhost port, start Streamlit, and open the browser.

Environment flags support deterministic tests and advanced operation:

- `HIKARI_LAUNCHER_DRY_RUN=1` prints actions without executing installers, updates, login,
  browser launch, dependency synchronization, or Streamlit.
- `HIKARI_SKIP_CODEX_UPDATE=1` bypasses the update prompt.
- `HIKARI_SKIP_BROWSER=1` starts the workbench without opening a browser.
- `HIKARI_WORKBENCH_PORT` overrides the default port `8501`.

The scripts do not store credentials. Authentication remains owned by Codex CLI. They do not
set HIKARI external-transfer authorization; operators must still approve transfers per run.

## Verification

- Static tests inspect both platform launchers for official installer endpoints, localhost
  binding, update confirmation, authentication checks, root-relative execution, and safe
  quoting.
- Dry-run tests execute the Windows PowerShell implementation on Windows and verify that no
  network installer, updater, browser, or server is started.
- Shell syntax checking is performed for the macOS launcher when a compatible shell is
  available; otherwise static contract tests cover it and macOS execution remains explicitly
  unverified.
- Existing CLI and workbench tests remain unchanged and the full repository suite must pass.

## Known boundary

Windows behavior can be verified in the current environment. The macOS script can be designed
and statically tested here, but official macOS compatibility requires execution on a real Mac.
