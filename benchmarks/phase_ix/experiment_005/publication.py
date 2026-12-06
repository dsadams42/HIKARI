"""Remove run-local diagnostics and source-first answer detail from publication tables."""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def publishable_error(message):
    lower = message.lower()
    if "budget" in lower or "ceiling" in lower:
        return "resource_limit"
    if "compil" in lower or "capabilit" in lower:
        return "compilation_or_capability"
    if "schema" in lower or "validation" in lower:
        return "schema_or_validation"
    if "timed out" in lower or "timeout" in lower:
        return "timeout"
    if "reconstruction" in lower:
        return "reconstruction_failure"
    if "codex" in lower:
        return "backend_error"
    return "other_recorded_locally"


def sanitize():
    path = HERE / "fixed-evidence-results.json"
    rows = json.loads(path.read_bytes())
    for row in rows:
        state = row["production"]
        if "reasons" in state:
            state["reason_classes"] = [publishable_error(text) for text in state.pop("reasons")]
        if "review_error" in row:
            row["review_error_class"] = publishable_error(row.pop("review_error"))
        if "review_errors" in row:
            row["review_error_classes"] = [publishable_error(text) for text in row.pop("review_errors")]
        for claim in row.get("claim_axes", []):
            claim.pop("rationale", None)
            claim.pop("finding_id", None)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sanitize()
