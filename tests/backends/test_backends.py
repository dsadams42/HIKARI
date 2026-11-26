from __future__ import annotations

import json
import subprocess
from pathlib import Path

import hikari.backends.codex_cli as codex_cli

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


def test_default_codex_runner_encodes_unicode_prompt_as_utf8(monkeypatch) -> None:
    observed: dict[str, object] = {}

    def fake_run(args, **kwargs):  # type: ignore[no-untyped-def]
        observed.update(kwargs)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)

    codex_cli._default_runner(["codex", "exec"], "ratio = 2 × sequence", 10.0)

    assert observed["encoding"] == "utf-8"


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


def test_mock_defends_schema_from_response_callback_mutation() -> None:
    def mutate(request_value: ReasoningRequest) -> dict[str, object]:
        request_value.output_schema.clear()
        return {"value": "seven"}

    result = MockReasoningBackend(mutate).reason(request())

    assert result.status is ReasoningStatus.FAILED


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
        CodexCliConfig(
            executable="codex",
            scratch_root=tmp_path,
            external_transfer_authorized=True,
            backend_version="0.147.0-test",
        ),
        runner=runner,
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
    for disabled_feature in (
        "shell_tool",
        "unified_exec",
        "code_mode",
        "code_mode_host",
        "browser_use",
        "computer_use",
        "apps",
        "plugins",
        "hooks",
    ):
        assert ["--disable", disabled_feature] == args[
            args.index(disabled_feature) - 1 : args.index(disabled_feature) + 1
        ]
    assert args[-1] == "-"
    assert result.status is ReasoningStatus.SUCCEEDED
    assert result.backend_version == "0.147.0-test"
    assert result.usage is not None and result.usage.input_tokens == 21
    assert any(event.event_type == "turn.completed" for event in result.trace)


def test_codex_backend_normalizes_optional_properties_for_strict_output_schema(
    tmp_path: Path,
) -> None:
    observed_schema: dict[str, object] = {}

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        schema_path = Path(args[args.index("--output-schema") + 1])
        observed_schema.update(json.loads(schema_path.read_text(encoding="utf-8")))
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps({"value": 7, "label": None}), encoding="utf-8")
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps({"type": "turn.completed", "usage": {}}),
            "",
        )

    optional_request = ReasoningRequest(
        request_id="strict-schema-001",
        task_instructions="Return a value and optional label.",
        output_schema={
            "type": "object",
            "properties": {
                "value": {"type": "integer"},
                "label": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "default": None,
                },
            },
            "required": ["value"],
            "additionalProperties": False,
        },
    )
    result = CodexCliBackend(
        CodexCliConfig(
            executable="codex",
            scratch_root=tmp_path,
            external_transfer_authorized=True,
            backend_version="0.147.0-test",
        ),
        runner=runner,
    ).reason(optional_request)

    assert result.status is ReasoningStatus.SUCCEEDED
    assert observed_schema["required"] == ["value", "label"]
    label_schema = observed_schema["properties"]["label"]  # type: ignore[index]
    assert "default" not in label_schema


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
                external_transfer_authorized=True,
                backend_version="0.147.0-test",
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
        CodexCliConfig(
            executable="codex",
            scratch_root=tmp_path,
            external_transfer_authorized=True,
            backend_version="0.147.0-test",
        ),
        runner=runner,
    ).reason(request())

    assert result.status is ReasoningStatus.FAILED
    assert "timed out" in result.errors[0]


def test_codex_backend_requires_explicit_external_transfer_authorization(
    tmp_path: Path,
) -> None:
    invoked = False

    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        nonlocal invoked
        invoked = True
        raise AssertionError("runner must not be called")

    result = CodexCliBackend(
        CodexCliConfig(executable="codex", scratch_root=tmp_path), runner=runner
    ).reason(request())

    assert result.status is ReasoningStatus.BLOCKED
    assert "external transfer" in result.errors[0]
    assert invoked is False


def test_codex_backend_converts_malformed_usage_and_records_stderr(tmp_path: Path) -> None:
    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps({"value": 7}), encoding="utf-8")
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": "bad"}}
            ),
            "diagnostic warning",
        )

    result = CodexCliBackend(
        CodexCliConfig(
            executable="codex",
            scratch_root=tmp_path,
            external_transfer_authorized=True,
            backend_version="0.147.0-test",
        ),
        runner=runner,
    ).reason(request())

    assert result.status is ReasoningStatus.FAILED
    assert "malformed" in result.errors[0]
    assert any(event.event_type == "codex.stderr" for event in result.trace)
    assert "diagnostic warning" not in json.dumps(
        [event.model_dump(mode="json") for event in result.trace]
    )


def test_codex_stderr_trace_never_persists_raw_secret_text(tmp_path: Path) -> None:
    def runner(
        args: list[str], input_text: str, timeout_seconds: float
    ) -> subprocess.CompletedProcess[str]:
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps({"value": 7}), encoding="utf-8")
        return subprocess.CompletedProcess(
            args,
            0,
            json.dumps({"type": "turn.completed", "usage": {}}),
            "AUTH_TOKEN=sentinel-secret",
        )

    result = CodexCliBackend(
        CodexCliConfig(
            executable="codex",
            scratch_root=tmp_path,
            external_transfer_authorized=True,
            backend_version="0.147.0-test",
        ),
        runner=runner,
    ).reason(request())

    serialized = json.dumps([event.model_dump(mode="json") for event in result.trace])
    assert result.status is ReasoningStatus.SUCCEEDED
    assert "sentinel-secret" not in serialized
    assert "sha256" in serialized
