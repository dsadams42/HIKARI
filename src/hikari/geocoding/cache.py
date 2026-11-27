from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


class GeocodingCache:
    def __init__(self, root: Path) -> None:
        self.entries = root / "entries"
        self.entries.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(operation: str, payload: dict[str, Any]) -> str:
        material = json.dumps(
            {"operation": operation, "payload": payload},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    def get(self, key: str) -> dict[str, Any] | None:
        path = self.entries / f"{key}.json"
        if not path.is_file():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        destination = self.entries / f"{key}.json"
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(temporary, destination)

    def count(self) -> int:
        return sum(1 for _ in self.entries.glob("*.json"))


__all__ = ["GeocodingCache"]
