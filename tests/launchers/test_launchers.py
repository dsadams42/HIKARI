from __future__ import annotations

import os
import importlib.util
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
LAUNCHER_PATH = ROOT / "scripts" / "launchers" / "launch_hikari.py"
SPEC = importlib.util.spec_from_file_location("hikari_launcher", LAUNCHER_PATH)
assert SPEC is not None and SPEC.loader is not None
LAUNCHER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = LAUNCHER
SPEC.loader.exec_module(LAUNCHER)

CommandResult = LAUNCHER.CommandResult
LauncherConfig = LAUNCHER.LauncherConfig
LauncherDependencies = LAUNCHER.LauncherDependencies
codex_installer_url = LAUNCHER.codex_installer_url
run_launcher = LAUNCHER.run_launcher


class RecordingRuntime:
    def __init__(
        self,
        *,
        codex_present: bool = True,
        login_statuses: list[int] | None = None,
        update_status: int = 0,
        prompt_response: str = "n",
        versions: list[str] | None = None,
    ) -> None:
        self.codex_present = codex_present
        self.login_statuses = list(login_statuses or [0])
        self.update_status = update_status
        self.prompt_response = prompt_response
        self.versions = list(versions or ["codex-cli test-version"])
        self.commands: list[tuple[str, ...]] = []
        self.messages: list[str] = []
        self.installs: list[str] = []

    def which(self, name: str) -> str | None:
        if name == "uv":
            return "/tools/uv"
        if name == "codex" and self.codex_present:
            return "/tools/codex"
        return None

    def run(self, command: Sequence[str]) -> CommandResult:
        normalized = tuple(command)
        self.commands.append(normalized)
        if normalized[1:] == ("login", "status"):
            status = self.login_statuses.pop(0) if self.login_statuses else 0
            return CommandResult(status, "logged in" if status == 0 else "")
        if normalized[1:] == ("update",):
            return CommandResult(self.update_status, "")
        if normalized[1:] == ("--version",):
            version = self.versions.pop(0) if len(self.versions) > 1 else self.versions[0]
            return CommandResult(0, version)
        return CommandResult(0, "")

    def prompt(self, message: str) -> str:
        self.messages.append(message)
        return self.prompt_response

    def output(self, message: str) -> None:
        self.messages.append(message)

    def install_codex(self, platform_name: str) -> None:
        self.installs.append(platform_name)
        self.codex_present = True

    def dependencies(self) -> LauncherDependencies:
        return LauncherDependencies(
            which=self.which,
            run=self.run,
            prompt=self.prompt,
            output=self.output,
            install_codex=self.install_codex,
        )


def test_missing_codex_is_installed_before_authentication_and_launch() -> None:
    runtime = RecordingRuntime(codex_present=False)

    result = run_launcher(
        LauncherConfig(port=8501, skip_update=True, skip_browser=True),
        runtime.dependencies(),
        platform_name="win32",
        project_root=ROOT,
    )

    assert result == 0
    assert runtime.installs == ["win32"]
    assert runtime.commands[0] == ("/tools/codex", "login", "status")
    assert runtime.commands[-1] == (
        "/tools/uv",
        "run",
        "python",
        "-m",
        "hikari.workbench.browser.server",
        "--port",
        "8501",
        "--no-browser",
    )
    assert (
        "/tools/uv",
        "sync",
        "--python",
        "3.12",
        "--extra",
        "dev",
        "--extra",
        "translation",
        "--extra",
        "documents",
    ) in runtime.commands
    assert "ocr" not in runtime.commands[-2]
    assert not any("models" in command for command in runtime.commands)


def test_legacy_workbench_remains_available() -> None:
    runtime = RecordingRuntime()
    result = run_launcher(
        LauncherConfig.from_environment({"HIKARI_LEGACY_WORKBENCH": "1", "HIKARI_SKIP_CODEX_UPDATE": "1"}),
        runtime.dependencies(), platform_name="darwin", project_root=ROOT,
    )
    assert result == 0
    assert runtime.commands[-1][2:4] == ("streamlit", "run")


def test_unauthenticated_codex_runs_login_and_verifies_again() -> None:
    runtime = RecordingRuntime(login_statuses=[1, 0])

    result = run_launcher(
        LauncherConfig(port=8501, skip_update=True, skip_browser=True),
        runtime.dependencies(),
        platform_name="darwin",
        project_root=ROOT,
    )

    assert result == 0
    assert runtime.commands[:3] == [
        ("/tools/codex", "login", "status"),
        ("/tools/codex", "login"),
        ("/tools/codex", "login", "status"),
    ]


def test_confirmed_update_failure_warns_and_uses_working_existing_codex() -> None:
    runtime = RecordingRuntime(update_status=1, prompt_response="y")

    result = run_launcher(
        LauncherConfig(port=8501, skip_browser=True),
        runtime.dependencies(),
        platform_name="win32",
        project_root=ROOT,
    )

    assert result == 0
    assert ("/tools/codex", "update") in runtime.commands
    assert runtime.commands.count(("/tools/codex", "--version")) == 2
    assert any("update failed" in message.lower() for message in runtime.messages)


def test_confirmed_update_displays_the_resulting_codex_version() -> None:
    runtime = RecordingRuntime(
        prompt_response="y",
        versions=["codex-cli old-version", "codex-cli new-version"],
    )

    result = run_launcher(
        LauncherConfig(port=8501, skip_browser=True),
        runtime.dependencies(),
        platform_name="win32",
        project_root=ROOT,
    )

    assert result == 0
    assert any("codex-cli new-version" in message for message in runtime.messages)


@pytest.mark.parametrize("value", ["0", "1023", "65536", "not-a-port"])
def test_environment_rejects_invalid_workbench_port(value: str) -> None:
    with pytest.raises(ValueError, match="HIKARI_WORKBENCH_PORT"):
        LauncherConfig.from_environment({"HIKARI_WORKBENCH_PORT": value})


def test_dry_run_has_no_external_side_effects() -> None:
    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("dry run invoked an external dependency")

    messages: list[str] = []
    dependencies = LauncherDependencies(
        which=forbidden,
        run=forbidden,
        prompt=forbidden,
        output=messages.append,
        install_codex=forbidden,
    )

    result = run_launcher(
        LauncherConfig(port=8501, dry_run=True),
        dependencies,
        platform_name="darwin",
        project_root=ROOT,
    )

    assert result == 0
    assert any("DRY RUN" in message for message in messages)
    assert any("Codex authentication" in message for message in messages)
    assert any("127.0.0.1:8501" in message for message in messages)


def test_official_codex_installer_urls_are_platform_specific() -> None:
    assert codex_installer_url("win32") == "https://chatgpt.com/codex/install.ps1"
    assert codex_installer_url("darwin") == "https://chatgpt.com/codex/install.sh"


def test_root_launchers_delegate_relative_to_their_own_location() -> None:
    windows = (ROOT / "Launch HIKARI.bat").read_text(encoding="utf-8")
    macos = (ROOT / "Launch HIKARI.command").read_text(encoding="utf-8")

    assert '%~dp0scripts\\launchers\\launch_hikari.ps1' in windows
    assert 'SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"' in macos
    assert 'exec "$SCRIPT_DIR/scripts/launchers/launch_hikari.sh" "$@"' in macos


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell dry run is Windows-only")
def test_windows_wrapper_dry_run_is_side_effect_free(tmp_path: Path) -> None:
    powershell = os.environ.get("SystemRoot", r"C:\Windows") + (
        r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    )
    environment = dict(os.environ)
    environment["PATH"] = str(tmp_path)
    environment["HOME"] = str(tmp_path)
    environment["USERPROFILE"] = str(tmp_path)
    environment["LOCALAPPDATA"] = str(tmp_path / "local")
    environment["APPDATA"] = str(tmp_path / "roaming")
    environment["HIKARI_LAUNCHER_DRY_RUN"] = "1"

    completed = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "launchers" / "launch_hikari.ps1"),
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "DRY RUN" in completed.stdout
    assert "install uv" in completed.stdout
    assert "start HIKARI" in completed.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell dry run is Windows-only")
def test_windows_dry_run_never_invokes_an_existing_uv(tmp_path: Path) -> None:
    powershell = os.environ.get("SystemRoot", r"C:\Windows") + (
        r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    )
    sentinel = tmp_path / "uv-was-invoked.txt"
    fake_uv = tmp_path / "uv.cmd"
    fake_uv.write_text(
        f'@echo invoked>"{sentinel}"\r\n@exit /b 0\r\n',
        encoding="utf-8",
    )
    environment = dict(os.environ)
    environment["PATH"] = str(tmp_path)
    environment["HOME"] = str(tmp_path)
    environment["USERPROFILE"] = str(tmp_path)
    environment["LOCALAPPDATA"] = str(tmp_path / "local")
    environment["APPDATA"] = str(tmp_path / "roaming")
    environment["HIKARI_LAUNCHER_DRY_RUN"] = "1"

    completed = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "launchers" / "launch_hikari.ps1"),
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert not sentinel.exists()
    assert "DRY RUN" in completed.stdout
