"""Run-local, inspectable and crash-resistant execution records."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hikari.core.contracts import IDENTIFIER_PATTERN


class RunCollisionError(RuntimeError):
    """Raised when a new execution would reuse an existing run record."""


class RunRecorder:
    """Writes one isolated run directory using atomic manifests and JSONL events."""

    def __init__(
        self,
        runs_root: Path,
        run_id: str,
        *,
        require_new: bool = False,
    ) -> None:
        if re.fullmatch(IDENTIFIER_PATTERN, run_id) is None:
            raise ValueError("run_id must be a portable identifier")
        self.run_id = run_id
        self.run_dir = runs_root / run_id
        execution_files = {
            "manifest.json",
            "events.jsonl",
            "request.json",
            "result.json",
            "agent.json",
        }
        if require_new and self.run_dir.exists() and any(
            (self.run_dir / name).exists() for name in execution_files
        ):
            raise RunCollisionError(f"run identifier already exists: {run_id}")
        self.run_dir.mkdir(parents=True, exist_ok=True)

    def write_manifest(self, manifest: dict[str, Any]) -> Path:
        path = self.run_dir / "manifest.json"
        temporary = self.run_dir / "manifest.json.tmp"
        temporary.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
        return path

    def write_json(self, name: str, value: Any) -> Path:
        if Path(name).name != name or not name.endswith(".json"):
            raise ValueError("run JSON names must be plain .json filenames")
        path = self.run_dir / name
        temporary = self.run_dir / f"{name}.tmp"
        temporary.write_text(
            json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
        return path

    def append_event(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        with (self.run_dir / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True, default=str) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
