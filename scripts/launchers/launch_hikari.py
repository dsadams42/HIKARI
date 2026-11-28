"""Guided, cross-platform startup coordinator for the HIKARI workbench."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


TRUTHY = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""


@dataclass(frozen=True)
class LauncherConfig:
    port: int = 8501
    dry_run: bool = False
    skip_update: bool = False
    skip_browser: bool = False
    legacy_workbench: bool = False

    @classmethod
    def from_environment(cls, environment: Mapping[str, str]) -> LauncherConfig:
        raw_port = environment.get("HIKARI_WORKBENCH_PORT", "8501")
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ValueError(
                "HIKARI_WORKBENCH_PORT must be an integer from 1024 through 65535"
            ) from exc
        if not 1024 <= port <= 65535:
            raise ValueError(
                "HIKARI_WORKBENCH_PORT must be an integer from 1024 through 65535"
            )
        return cls(
            port=port,
            dry_run=_enabled(environment.get("HIKARI_LAUNCHER_DRY_RUN")),
            skip_update=_enabled(environment.get("HIKARI_SKIP_CODEX_UPDATE")),
            skip_browser=_enabled(environment.get("HIKARI_SKIP_BROWSER")),
            legacy_workbench=_enabled(environment.get("HIKARI_LEGACY_WORKBENCH")),
        )


@dataclass(frozen=True)
class LauncherDependencies:
    which: Callable[[str], str | None]
    run: Callable[[Sequence[str]], CommandResult]
    prompt: Callable[[str], str]
    output: Callable[[str], None]
    install_codex: Callable[[str], None]


class LauncherError(RuntimeError):
    """Raised when a required launcher step cannot complete safely."""


def _enabled(value: str | None) -> bool:
    return bool(value and value.strip().lower() in TRUTHY)


def codex_installer_url(platform_name: str) -> str:
    if platform_name == "win32":
        return "https://chatgpt.com/codex/install.ps1"
    if platform_name == "darwin":
        return "https://chatgpt.com/codex/install.sh"
    raise LauncherError(
        f"The guided launcher supports Windows and macOS, not {platform_name!r}. "
        "Use the documented manual startup command on this platform."
    )


def run_launcher(
    config: LauncherConfig,
    dependencies: LauncherDependencies,
    *,
    platform_name: str,
    project_root: Path,
) -> int:
    if config.dry_run:
        dependencies.output("DRY RUN: no installers, updates, login, or server will run.")
        dependencies.output("DRY RUN: would verify Codex authentication and version.")
        dependencies.output("DRY RUN: would offer a user-confirmed Codex update.")
        dependencies.output("DRY RUN: would synchronize the Python 3.12 environment.")
        dependencies.output(
            f"DRY RUN: would start HIKARI at http://127.0.0.1:{config.port}."
        )
        return 0

    uv = dependencies.which("uv")
    if uv is None:
        raise LauncherError("uv was not available after launcher bootstrap")

    codex = dependencies.which("codex")
    if codex is None:
        dependencies.output("Codex CLI is not installed; installing from OpenAI.")
        dependencies.install_codex(platform_name)
        codex = dependencies.which("codex")
        if codex is None:
            raise LauncherError("Codex CLI installation completed but codex is not on PATH")

    status = dependencies.run((codex, "login", "status"))
    if status.returncode != 0:
        dependencies.output("Codex is not authenticated; starting the login flow.")
        login = dependencies.run((codex, "login"))
        if login.returncode != 0:
            raise LauncherError("Codex login did not complete successfully")
        status = dependencies.run((codex, "login", "status"))
        if status.returncode != 0:
            raise LauncherError("Codex still reports an unauthenticated session")

    version = dependencies.run((codex, "--version"))
    if version.returncode != 0:
        raise LauncherError("Codex is installed but its version check failed")
    if version.stdout.strip():
        dependencies.output(f"Using {version.stdout.strip()}.")

    if not config.skip_update:
        response = dependencies.prompt("Check for and install a Codex CLI update? [Y/n] ")
        if response.strip().lower() in {"", "y", "yes"}:
            update = dependencies.run((codex, "update"))
            if update.returncode != 0:
                dependencies.output(
                    "WARNING: Codex update failed; checking whether the existing CLI remains usable."
                )
                fallback = dependencies.run((codex, "--version"))
                if fallback.returncode != 0:
                    raise LauncherError(
                        "Codex update failed and the existing installation is unusable"
                    )
            else:
                updated_version = dependencies.run((codex, "--version"))
                if updated_version.returncode != 0:
                    raise LauncherError(
                        "Codex updated but the resulting version check failed"
                    )
                if updated_version.stdout.strip():
                    dependencies.output(f"Using {updated_version.stdout.strip()}.")

    dependencies.output("Synchronizing the HIKARI Python environment.")
    sync = dependencies.run(
        (
            uv,
            "sync",
            "--python",
            "3.12",
            "--extra",
            "dev",
            "--extra",
            "translation",
            "--extra",
            "documents",
        )
    )
    if sync.returncode != 0:
        raise LauncherError("HIKARI dependency synchronization failed")

    dependencies.output(f"Starting HIKARI at http://127.0.0.1:{config.port}.")
    if config.legacy_workbench:
        headless = "true" if config.skip_browser else "false"
        command = (
            uv, "run", "streamlit", "run",
            str(project_root / "src" / "hikari" / "workbench" / "app.py"),
            "--server.address=127.0.0.1",
            f"--server.port={config.port}",
            f"--server.headless={headless}",
        )
    else:
        command = (
            uv, "run", "python", "-m", "hikari.workbench.browser.server",
            "--port", str(config.port),
        )
        if config.skip_browser:
            command += ("--no-browser",)
    return dependencies.run(command).returncode


def _refresh_path(platform_name: str) -> None:
    candidates: list[Path]
    if platform_name == "win32":
        candidates = [
            Path.home() / ".local" / "bin",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Codex",
            Path(os.environ.get("APPDATA", "")) / "npm",
        ]
    else:
        candidates = [
            Path.home() / ".local" / "bin",
            Path.home() / ".cargo" / "bin",
            Path("/opt/homebrew/bin"),
            Path("/usr/local/bin"),
        ]
    existing = os.environ.get("PATH", "")
    os.environ["PATH"] = os.pathsep.join(
        [*(str(path) for path in candidates if str(path)), existing]
    )


def _install_codex(platform_name: str) -> None:
    url = codex_installer_url(platform_name)
    suffix = ".ps1" if platform_name == "win32" else ".sh"
    with tempfile.TemporaryDirectory(prefix="hikari-codex-install-") as directory:
        installer = Path(directory) / f"install{suffix}"
        urllib.request.urlretrieve(url, installer)  # noqa: S310 - fixed official HTTPS URL
        if platform_name == "win32":
            powershell = shutil.which("powershell") or shutil.which("pwsh")
            if powershell is None:
                raise LauncherError("PowerShell is required to install Codex on Windows")
            completed = subprocess.run(
                [
                    powershell,
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(installer),
                ],
                check=False,
            )
        else:
            completed = subprocess.run(["/bin/sh", str(installer)], check=False)
        if completed.returncode != 0:
            raise LauncherError("The official Codex installer failed")
    _refresh_path(platform_name)


def _run_command(command: Sequence[str]) -> CommandResult:
    capture = len(command) == 2 and command[1] == "--version"
    completed = subprocess.run(
        list(command),
        check=False,
        text=True,
        capture_output=capture,
    )
    return CommandResult(completed.returncode, completed.stdout if capture else "")


def _default_dependencies() -> LauncherDependencies:
    return LauncherDependencies(
        which=shutil.which,
        run=_run_command,
        prompt=input,
        output=print,
        install_codex=_install_codex,
    )


def main() -> int:
    try:
        config = LauncherConfig.from_environment(os.environ)
        project_root = Path(__file__).resolve().parents[2]
        return run_launcher(
            config,
            _default_dependencies(),
            platform_name=sys.platform,
            project_root=project_root,
        )
    except (LauncherError, OSError, ValueError) as exc:
        print(f"HIKARI launcher error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
