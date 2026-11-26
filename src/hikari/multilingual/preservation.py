"""Deterministic checks for scientific tokens that translation must preserve."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable

from hikari.multilingual.models import PreservationCheck


_NUMBER = re.compile(r"(?<![\w])[-+]?\d+(?:[.,]\d+)?")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_COORDINATE = re.compile(
    r"(?<![\w-])[-+]?\d{1,3}(?:\.\d+)?\s*[,/]\s*[-+]?\d{1,3}(?:\.\d+)?"
)
_URL = re.compile(r"https?://[^\s;,]+")
_UNIT = re.compile(
    r"(?<!\w)(?:mg/L|µg/L|ug/L|kg|g|mg|km²|km2|m²|m2|km|cm|mm|°C|degC|kW|MW|GW|kWh|MWh)(?!\w)",
    re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"\b(?=[A-Za-zА-Яа-я0-9-]*\d)[A-Za-zА-Яа-я]+-\d+\b")


def _values(pattern: re.Pattern[str], text: str) -> tuple[str, ...]:
    return tuple(sorted(match.group(0) for match in pattern.finditer(text)))


def _check(
    check_type: str,
    source: str,
    translated: str,
    extractor: Callable[[str], tuple[str, ...]],
) -> PreservationCheck:
    source_values = extractor(source)
    translated_values = extractor(translated)
    return PreservationCheck(
        check_type=check_type,
        passed=Counter(source_values) == Counter(translated_values),
        source_values=source_values,
        translated_values=translated_values,
    )


def validate_preservation(
    source: str,
    translated: str,
    *,
    protected_terms: tuple[str, ...] = (),
) -> tuple[PreservationCheck, ...]:
    checks = [
        _check("numbers", source, translated, lambda text: _values(_NUMBER, text)),
        _check("dates", source, translated, lambda text: _values(_DATE, text)),
        _check(
            "coordinates", source, translated, lambda text: _values(_COORDINATE, text)
        ),
        _check("urls", source, translated, lambda text: _values(_URL, text)),
        _check("units", source, translated, lambda text: _values(_UNIT, text)),
        _check(
            "identifiers", source, translated, lambda text: _values(_IDENTIFIER, text)
        ),
    ]
    source_terms = tuple(term for term in protected_terms if term in source)
    translated_terms = tuple(term for term in source_terms if term in translated)
    checks.append(
        PreservationCheck(
            check_type="protected_terms",
            passed=source_terms == translated_terms,
            source_values=source_terms,
            translated_values=translated_terms,
        )
    )
    return tuple(checks)


__all__ = ["validate_preservation"]
