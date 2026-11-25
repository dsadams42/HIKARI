from __future__ import annotations

import json
import subprocess
from pathlib import Path

from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.backends.validation import validate_structured_output
from hikari.core.contracts import ReasoningRequest, ReasoningStatus


OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def request() -> ReasoningRequest:
    return ReasoningRequest(
        request_id="reason-001",
        task_instructions="Return the supplied integer as structured output.",
        context={"integer": 7},
        output_schema=OUTPUT_SCHEMA,
    )


def test_validator_reports_schema_paths() -> None:
    report = validate_structured_output({"value": "seven"}, OUTPUT_SCHEMA)

    assert report.valid is False
    assert "$.value" in report.errors[0]


def test_mock_uses_same_schema_validation_path() -> None:
    valid = MockReasoningBackend({"value": 7}).reason(request())
    invalid = MockReasoningBackend({"value": "seven"}).reason(request())

    assert valid.status is ReasoningStatus.SUCCEEDED
    assert valid.structured_output == {"value": 7}
    assert invalid.status is ReasoningStatus.FAILED
    assert invalid.validation.valid is False


def test_codex_backend_builds_bounded_command_and_parses_usage(tmp_path: Path) -> None:
    observed: dict[str, object] = {}

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        observed.update(args=args, input=input_text, timeout=timeout_seconds)
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps({"value": 7}), encoding="utf-8")
        events = [
            {"type": "thread.started", "thread_id": "thread-1"},
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 21,
                    "cached_input_tokens": 8,
                    "output_tokens": 4,
                },
            },
        ]
        return subprocess.CompletedProcess(
            args=args,
            returncode=0,
            stdout="\n".join(json.dumps(event) for event in events),
            stderr="",
        )

    backend = CodexCliBackend(
        CodexCliConfig(executable="codex", scratch_root=tmp_path), runner=runner
    )
    result = backend.reason(request())

    args = observed["args"]
    assert isinstance(args, list)
    assert args[:2] == ["codex", "exec"]
    assert "--ephemeral" in args
    assert ["--sandbox", "read-only"] == args[
        args.index("--sandbox") : args.index("--sandbox") + 2
    ]
    assert "--output-schema" in args
    assert args[-1] == "-"
    assert result.status is ReasoningStatus.SUCCEEDED
    assert result.usage is not None and result.usage.input_tokens == 21
    assert any(event.event_type == "turn.completed" for event in result.trace)


def test_codex_backend_rejects_nonzero_incomplete_empty_and_invalid_output(
    tmp_path: Path,
) -> None:
    cases = [
        (1, '{"type":"turn.completed"}', None),
        (0, '{"type":"thread.started"}', {"value": 7}),
        (0, '{"type":"turn.completed"}', None),
        (0, '{"type":"turn.completed"}', "not-json"),
        (0, '{"type":"turn.completed"}', {"value": "seven"}),
    ]

    for index, (returncode, stdout, output) in enumerate(cases):
        def runner(
            args: list[str], input_text: str, timeout_seconds: float
        ) -> subprocess.CompletedProcess[str]:
            output_path = Path(args[args.index("--output-last-message") + 1])
            if output is not None:
                serialized = output if isinstance(output, str) else json.dumps(output)
                output_path.write_text(serialized, encoding="utf-8")
            return subprocess.CompletedProcess(args, returncode, stdout, "failure")

        backend = CodexCliBackend(
            CodexCliConfig(
                executable="codex",
                scratch_root=tmp_path / str(index),
            ),
            runner=runner,
        )

        result = backend.reason(request())

        assert result.status is ReasoningStatus.FAILED
        assert result.errors


def test_codex_backend_maps_timeout_to_failed_result(tmp_path: Path) -> None:
    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, timeout_seconds)

    result = CodexCliBackend(
        CodexCliConfig(executable="codex", scratch_root=tmp_path), runner=runner
    ).reason(request())

    assert result.status is ReasoningStatus.FAILED
    assert "timed out" in result.errors[0]
