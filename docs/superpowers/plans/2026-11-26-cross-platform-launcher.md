# Cross-platform HIKARI launcher implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add double-click Windows and macOS launchers that bootstrap required tools, verify Codex authentication, offer a deliberate Codex update, synchronize HIKARI, and open the localhost workbench.

**Architecture:** Tiny root entry points delegate to focused PowerShell and POSIX shell implementations under `scripts/launchers/`. The scripts use official HTTPS installers only when a prerequisite is missing, keep authentication in Codex CLI, and expose dry-run/skip flags for safe verification and advanced operation.

**Tech Stack:** Windows batch and PowerShell, POSIX shell, uv, Codex CLI, Streamlit, pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-cross-platform-launcher-design.md`

## Global constraints

- Bind Streamlit to `127.0.0.1` and default to port `8501`.
- Install only from `https://astral.sh/uv/` and `https://chatgpt.com/codex/` official installer endpoints.
- Never read, copy, print, or store Codex credentials.
- Existing Codex installations update only after an affirmative user response.
- An update failure may continue only when the existing Codex executable remains usable.
- `HIKARI_LAUNCHER_DRY_RUN=1` must not download, install, authenticate, update, synchronize, open a browser, or start Streamlit.
- Preserve existing manual CLI and Streamlit startup paths.

## Review focus

- Repository paths containing spaces must remain correctly quoted on both platforms.
- A failed install or failed post-login status must stop before Streamlit starts.
- An offline update failure with an already usable Codex installation must warn and continue.
- Invalid `HIKARI_WORKBENCH_PORT` values must fail visibly rather than reaching Streamlit.
- Dry-run mode must be side-effect free even when prerequisites are absent.

---

### Task 1: Launcher contract tests

**Files:**
- Create: `tests/launchers/test_launchers.py`

**Interfaces:**
- Consumes: root launcher files and platform scripts as text; PowerShell dry-run process.
- Produces: assertions defining entry-point delegation, official installer sources, authentication/update behavior, loopback binding, port validation, and dry-run safety.

- [ ] **Step 1: Write failing static and Windows dry-run tests**

  Add tests named `test_windows_entrypoint_delegates_relative_to_itself`,
  `test_macos_entrypoint_delegates_relative_to_itself`,
  `test_platform_launchers_share_guided_contract`, and
  `test_windows_launcher_dry_run_is_side_effect_free`. Assert the exact official URLs,
  `codex login status`, `codex update`, affirmative confirmation, `uv sync --python 3.12
  --extra dev`, `127.0.0.1`, default port `8501`, and the documented environment flags.

- [ ] **Step 2: Run the tests to verify they fail**

  Run: `uv run pytest tests/launchers/test_launchers.py -q`
  Expected: FAIL because launcher files do not exist.

- [ ] **Step 3: Commit the red tests with the implementation tasks**

  Keep the tests uncommitted until Tasks 2 and 3 reach green so the branch remains usable.

### Task 2: Windows guided launcher

**Files:**
- Create: `Launch HIKARI.bat`
- Create: `scripts/launchers/launch_hikari.ps1`
- Test: `tests/launchers/test_launchers.py`

**Interfaces:**
- Consumes: `HIKARI_LAUNCHER_DRY_RUN`, `HIKARI_SKIP_CODEX_UPDATE`,
  `HIKARI_SKIP_BROWSER`, and `HIKARI_WORKBENCH_PORT`.
- Produces: a double-click batch entry point and an exit-code-preserving PowerShell launcher.

- [ ] **Step 1: Implement root-relative batch delegation**

  `Launch HIKARI.bat` calls `%~dp0scripts\launchers\launch_hikari.ps1` with PowerShell,
  preserves the exit code, and pauses only on failure so errors remain visible.

- [ ] **Step 2: Implement the PowerShell launcher state machine**

  Add functions for dry-run-aware command execution, PATH refresh, command discovery,
  official installer download/execution, authentication verification, update confirmation,
  port validation, environment synchronization, and foreground Streamlit launch.

- [ ] **Step 3: Run Windows launcher tests**

  Run: `uv run pytest tests/launchers/test_launchers.py -q`
  Expected: Windows assertions pass; macOS assertions may still fail because its files are absent.

### Task 3: macOS guided launcher

**Files:**
- Create: `Launch HIKARI.command`
- Create: `scripts/launchers/launch_hikari.sh`
- Test: `tests/launchers/test_launchers.py`

**Interfaces:**
- Consumes: the same four environment variables as the Windows launcher.
- Produces: a Finder-double-clickable command file and POSIX shell launcher with behavior equivalent to Windows.

- [ ] **Step 1: Implement root-relative command delegation**

  `Launch HIKARI.command` resolves its own directory and executes
  `scripts/launchers/launch_hikari.sh` with all arguments.

- [ ] **Step 2: Implement the POSIX shell state machine**

  Use `set -eu`, safe quoting, temporary installer files with cleanup traps, expected
  user-local PATH candidates, interactive authentication, confirmed updates, validated port,
  `uv sync`, and foreground Streamlit launch.

- [ ] **Step 3: Mark macOS launch scripts executable and run launcher tests**

  Run: `git update-index --chmod=+x "Launch HIKARI.command" scripts/launchers/launch_hikari.sh`
  Run: `uv run pytest tests/launchers/test_launchers.py -q`
  Expected: all launcher tests pass.

- [ ] **Step 4: Run shell syntax verification when available**

  Run: `bash -n "Launch HIKARI.command" scripts/launchers/launch_hikari.sh`
  Expected: exit 0, or record Bash as unavailable in the Windows verification environment.

### Task 4: Operator documentation and full verification

**Files:**
- Modify: `README.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/development_log.md`
- Modify: `docs/limitations.md`
- Modify: `PLANS.md`
- Test: `tests/launchers/test_launchers.py`

**Interfaces:**
- Consumes: implemented launchers and their flags.
- Produces: accurate double-click startup, recovery, security, update, and platform-verification instructions.

- [ ] **Step 1: Document normal and advanced launcher use**

  Make double-click launch the primary local-workbench path, retain manual commands, document
  authentication and update prompts, list all four environment flags, and state that Windows
  is executed while macOS remains statically verified until run on a Mac.

- [ ] **Step 2: Run focused and full verification**

  Run: `uv run pytest tests/launchers/test_launchers.py -q`
  Run: `uv run pytest -q`
  Run: `uvx ty check src`
  Run: `powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1`
  Run: `git diff --check`
  Expected: all applicable commands exit 0; opt-in live tests remain explicitly skipped.

- [ ] **Step 3: Commit the completed launcher**

  Run: `git add "Launch HIKARI.bat" "Launch HIKARI.command" scripts/launchers tests/launchers README.md docs/operator_runbook.md docs/development_log.md docs/limitations.md PLANS.md docs/superpowers/specs/2026-11-26-cross-platform-launcher-design.md docs/superpowers/plans/2026-11-26-cross-platform-launcher.md`
  Run: `git commit -m "Add guided HIKARI launchers"`
