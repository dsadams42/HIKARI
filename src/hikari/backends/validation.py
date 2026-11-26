"""Local JSON Schema validation shared by all reasoning backends."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from hikari.core.contracts import ValidationReport


def _path(error_path: Iterable[object]) -> str:
    parts = list(error_path)
    return "$" + "".join(
        f"[{part}]" if isinstance(part, int) else f".{part}" for part in parts
    )


def validate_structured_output(
    output: Any,
    schema: dict[str, Any],
) -> ValidationReport:
    """Validate output locally using JSON Schema Draft 2020-12."""

    try:
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
    except SchemaError as exc:
        return ValidationReport(valid=False, errors=(f"invalid output schema: {exc.message}",))

    errors = tuple(
        f"{_path(error.absolute_path)}: {error.message}"
        for error in sorted(
            validator.iter_errors(output),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        )
    )
    return ValidationReport(valid=not errors, errors=errors)
