"""Shared checks for credential-like fields and text in reasoning inputs."""

import re

_SENSITIVE_KEY = re.compile(r"(?:api[_-]?key|access[_-]?token|auth(?:orization)?|password|passwd|secret|credential)", re.IGNORECASE)



def is_sensitive_key(name: str) -> bool:
    return _SENSITIVE_KEY.search(name) is not None


def redact_text(value: str) -> str:
    assignment = re.compile(
        r"(?im)(\b(?:api[_-]?key|access[_-]?token|authorization|password|passwd|secret|credential)\b\s*[:=]\s*)([^\r\n]+)"
    )
    redacted = assignment.sub(lambda match: f"{match.group(1)}[REDACTED]", value)
    return re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "[REDACTED]", redacted)
