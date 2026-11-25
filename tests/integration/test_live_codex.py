from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.contracts import ReasoningRequest, ReasoningStatus


@pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_CODEX") != "1",
    reason="live Codex execution is opt-in",
)
def test_live_codex_returns_locally_validated_structured_output(tmp_path: Path) -> None:
    executable = shutil.which("codex")
    if executable is None:
        pytest.skip("Codex CLI is not on PATH")
    request = ReasoningRequest(
        request_id="live-smoke-001",
        task_instructions='Return exactly {"status":"ok"}.',
        output_schema={
            "type": "object",
            "properties": {"status": {"type": "string", "enum": ["ok"]}},
            "required": ["status"],
            "additionalProperties": False,
        },
    )

    result = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=tmp_path,
            timeout_seconds=120,
        )
    ).reason(request)

    assert result.status is ReasoningStatus.SUCCEEDED, result.errors
    assert result.structured_output == {"status": "ok"}
    assert result.usage is not None
