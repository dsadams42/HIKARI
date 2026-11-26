from __future__ import annotations

from hikari.multilingual.preservation import validate_preservation


def _by_type(
    source: str,
    translated: str,
    *,
    protected_terms: tuple[str, ...] = (),
) -> dict[str, bool]:
    return {
        item.check_type: item.passed
        for item in validate_preservation(
            source, translated, protected_terms=protected_terms
        )
    }


def test_preservation_accepts_scientific_tokens_retained_in_translation() -> None:
    source = "S-17: -12.5 mg/L on 2026-11-26 at 41.20,-73.10; https://example.org/a"
    translated = "Station S-17: -12.5 mg/L, 2026-11-26, 41.20,-73.10; https://example.org/a"
    checks = _by_type(source, translated, protected_terms=("S-17",))

    assert checks
    assert all(checks.values())


def test_preservation_rejects_dropped_or_changed_scientific_tokens() -> None:
    source = "S-17: -12.5 mg/L on 2026-11-26 at 41.20,-73.10; https://example.org/a"
    translated = "Station 17: 12 mg/L on 2026-11-25 at 41.20,-73.11; https://example.org/b"
    checks = _by_type(source, translated, protected_terms=("S-17",))

    assert not checks["numbers"]
    assert not checks["dates"]
    assert not checks["coordinates"]
    assert not checks["urls"]
    assert not checks["protected_terms"]


def test_preservation_keeps_original_script_protected_names() -> None:
    checks = _by_type(
        "Измерение выполнено на станции Байкал-1.",
        "The measurement was performed at station Baikal-1.",
        protected_terms=("Байкал-1",),
    )
    assert not checks["protected_terms"]


def test_preservation_is_deterministic() -> None:
    first = validate_preservation("Value 7 mg/L", "Value 7 mg/L")
    second = validate_preservation("Value 7 mg/L", "Value 7 mg/L")
    assert first == second

