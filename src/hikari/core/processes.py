"""Run provider commands inside the lifetime of an owning workbench, when present."""

from __future__ import annotations

import os
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock


class ProcessScope:
    def __init__(self) -> None:
        self._lock = Lock()
        self._stopping = False
        self._processes: set[subprocess.Popen[str]] = set()

    @contextmanager
    def bind(self) -> Iterator[None]:
        token = _ACTIVE_SCOPE.set(self)
        try:
            yield
        finally:
            _ACTIVE_SCOPE.reset(token)

    def run(self, args: list[str], input_text: str | None, timeout: float) -> subprocess.CompletedProcess[str]:
        with self._lock:
            if self._stopping:
                raise InterruptedError("HIKARI is shutting down.")
            process = subprocess.Popen(
                args, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                start_new_session=os.name != "nt",
            )
            self._processes.add(process)
        try:
            stdout, stderr = process.communicate(input_text, timeout=timeout)
            return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            self._terminate(process)
            process.communicate()
            raise
        finally:
            with self._lock:
                self._processes.discard(process)

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            for process in self._processes:
                self._terminate(process)

    @staticmethod
    def _terminate(process: subprocess.Popen[str]) -> None:
        try:
            if os.name != "nt":
                os.killpg(process.pid, signal.SIGKILL)
            elif process.poll() is None:
                taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
                try:
                    subprocess.run(
                        [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=2, check=True,
                    )
                except (OSError, subprocess.SubprocessError):
                    process.kill()
        except ProcessLookupError:
            pass


_ACTIVE_SCOPE: ContextVar[ProcessScope | None] = ContextVar("active_process_scope", default=None)


def run_process(args: list[str], input_text: str | None, timeout: float) -> subprocess.CompletedProcess[str]:
    scope = _ACTIVE_SCOPE.get()
    if scope is not None:
        return scope.run(args, input_text, timeout)
    return subprocess.run(
        args, input=input_text, text=True, encoding="utf-8", capture_output=True,
        timeout=timeout, check=False, shell=False,
    )
