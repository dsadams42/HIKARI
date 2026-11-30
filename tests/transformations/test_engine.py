from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.evidence.models import Observation
from hikari.transformations.engine import RuleExecutionError, ScientificRuleEngine
from hikari.transformations.models import DeclarativeRule, RuleApplicability, RuleOperator


def _observation(
    identifier: str,
    value: object,
    *,
    unit: str | None = None,
    attribute: str | None = None,
    evidence: tuple[str, ...] = (),
    missing_reason: str | None = None,
) -> Observation:
    return Observation(
        observation_id=identifier,
        entity_id="entity-001",
        attribute_id=attribute or identifier,
        value=value,
        unit=unit,
        evidence_fragment_ids=evidence,
        missing_reason=missing_reason,
    )


def _rule(
    operator: RuleOperator,
    *inputs: str,
    output_unit: str | None = None,
    parameters: dict[str, object] | None = None,
    condition: dict[str, object] | None = None,
) -> DeclarativeRule:
    return DeclarativeRule(
        rule_id=f"rule-{operator.value.replace('_', '-')}",
        version="1.0.0",
        operator=operator,
        input_observation_ids=inputs,
        output_attribute_id="derived-value",
        output_unit=output_unit,
        parameters=parameters or {},
        condition=condition,
        assumptions=("Synthetic rule for deterministic testing.",),
    )


def test_unit_conversion_preserves_original_value_and_lineage() -> None:
    source = _observation(
        "temperature-c", 0.0, unit="degC", evidence=("fragment-a",)
    )

    result = ScientificRuleEngine().execute(
        _rule(RuleOperator.UNIT_CONVERSION, source.observation_id, output_unit="degF"),
        {source.observation_id: source},
        output_observation_id="temperature-f",
    )

    assert result.applied is True
    assert result.output_observation is not None
    assert result.output_observation.value == pytest.approx(32.0)
    assert result.output_observation.unit == "degF"
    assert result.output_observation.extensions["original_values"] == {
        "temperature-c": 0.0
    }
    assert result.derivation is not None
    assert result.derivation.input_observation_ids == ("temperature-c",)
    assert result.derivation.evidence_fragment_ids == ("fragment-a",)


@pytest.mark.parametrize(("other_period", "other_population"), (
    (2023, "eligible-residents"),
    (2024, "visitors"),
    (None, "eligible-residents"),
))
def test_applicable_derivation_abstains_on_wrong_or_missing_context(other_period, other_population):
    counts = _observation("counts", 12).model_copy(update={
        "temporal_context": {"period": 2024},
        "scientific_context": {"population": "eligible-residents"},
    })
    base = _observation("base", 30).model_copy(update={
        "temporal_context": {"period": other_period},
        "scientific_context": {"population": other_population},
    })
    rule = _rule(RuleOperator.RATIO, "counts", "base").model_copy(update={
        "applicability": RuleApplicability(
            matching_fields=("temporal_context.period", "scientific_context.population"),
            required_context_by_input={"base": {"scientific_context.population": "eligible-residents"}},
        ),
    })
    result = ScientificRuleEngine().execute(
        rule, {"counts": counts, "base": base}, output_observation_id="ratio",
    )
    assert not result.applied
    assert result.output_observation is None and result.derivation is None
    assert any("applicability" in warning.lower() for warning in result.warnings)


def test_approved_unit_conversion_changes_magnitude_and_retains_quantity_lineage() -> None:
    source = _observation("reported", 3.0, unit="milligram/liter", evidence=("fragment-a",))
    result = ScientificRuleEngine().execute(
        _rule(RuleOperator.UNIT_CONVERSION, "reported", output_unit="gram/liter"),
        {"reported": source}, output_observation_id="normalized",
    )
    normalized = result.output_observation
    assert normalized is not None
    assert normalized.value == pytest.approx(0.003)
    assert normalized.unit == "gram/liter"
    assert normalized.extensions["original_values"] == {"reported": 3.0}
    assert normalized.extensions["input_units"] == {"reported": "milligram/liter"}
    assert normalized.extensions["output_quantity"] == {"value": 0.003, "unit": "gram/liter"}
    assert result.derivation is not None and result.derivation.input_observation_ids == ("reported",)


@pytest.mark.parametrize(("operator", "value", "parameters"), (
    (RuleOperator.TYPE_CONVERSION, "3", {"target_type": "number"}),
    (RuleOperator.CATEGORICAL_MAPPING, "raw", {"mapping": {"raw": 3}}),
    (RuleOperator.COALESCE, 3, {}),
))
def test_non_unit_operation_cannot_relabel_an_unchanged_magnitude(operator, value, parameters):
    original = _observation("reported", value, unit="milligram/liter")
    with pytest.raises(RuleExecutionError, match="cannot change units"):
        ScientificRuleEngine().execute(
            _rule(operator, "reported", output_unit="gram/liter", parameters=parameters),
            {"reported": original}, output_observation_id="relabeled",
        )


def test_default_scope_conflict_requires_explicitly_bound_cross_period_rule() -> None:
    earlier = _observation("earlier", 2, unit="m").model_copy(update={"temporal_context": {"year": 2024}})
    later = _observation("later", 4, unit="km").model_copy(update={"temporal_context": {"year": 2025}})
    records = {"earlier": earlier, "later": later}
    engine = ScientificRuleEngine()
    base = _rule(RuleOperator.RATIO, "earlier", "later")
    assert not engine.execute(base, records, output_observation_id="ratio").applied
    scoped = base.model_copy(update={"applicability": RuleApplicability(required_context_by_input={
        "earlier": {"temporal_context.year": 2024}, "later": {"temporal_context.year": 2025},
    })})
    permitted = engine.execute(scoped, records, output_observation_id="ratio")
    assert permitted.output_observation is not None
    assert permitted.output_observation.value == pytest.approx(0.0005)
    assert permitted.output_observation.extensions["output_quantity"]["unit"] == "dimensionless"


@pytest.mark.parametrize(
    ("operator", "value", "parameters", "expected"),
    [
        (RuleOperator.TYPE_CONVERSION, "12", {"target_type": "integer"}, 12),
        (
            RuleOperator.DATE_NORMALIZATION,
            "2026-11-25T23:30:00-05:00",
            {"output_format": "utc_datetime"},
            "2026-11-26T04:30:00+00:00",
        ),
        (
            RuleOperator.CATEGORICAL_MAPPING,
            "operating",
            {"mapping": {"operating": "active", "closed": "inactive"}},
            "active",
        ),
        (
            RuleOperator.TEXT_NORMALIZATION,
            "  Mixed   CASE  ",
            {"case": "lower", "collapse_whitespace": True},
            "mixed case",
        ),
        (
            RuleOperator.IDENTIFIER_NORMALIZATION,
            " Station / Alpha 01 ",
            {"separator": "-"},
            "station-alpha-01",
        ),
    ],
)
def test_deterministic_single_value_transformations(
    operator: RuleOperator,
    value: object,
    parameters: dict[str, object],
    expected: object,
) -> None:
    source = _observation("source", value)

    result = ScientificRuleEngine().execute(
        _rule(operator, "source", parameters=parameters),
        {"source": source},
        output_observation_id="result",
    )

    assert result.output_observation is not None
    assert result.output_observation.value == expected


def test_coalesce_handles_explicit_missing_value_without_inventing_data() -> None:
    missing = _observation(
        "missing", None, missing_reason="not reported"
    )
    available = _observation("available", 4.5, unit="m")

    result = ScientificRuleEngine().execute(
        _rule(RuleOperator.COALESCE, "missing", "available", output_unit="m"),
        {"missing": missing, "available": available},
        output_observation_id="result",
    )

    assert result.output_observation is not None
    assert result.output_observation.value == 4.5
    assert result.output_observation.extensions["selected_input"] == "available"


@pytest.mark.parametrize(
    ("operator", "values", "parameters", "expected"),
    [
        (RuleOperator.ADD, (3.0, 4.0), {}, 7.0),
        (RuleOperator.SUBTRACT, (7.0, 4.0), {}, 3.0),
        (RuleOperator.MULTIPLY, (3.0, 4.0), {}, 12.0),
        (RuleOperator.DIVIDE, (8.0, 4.0), {}, 2.0),
        (RuleOperator.RATIO, (8.0, 4.0), {}, 2.0),
        (RuleOperator.AGGREGATE_SUM, (2.0, 3.0, 5.0), {}, 10.0),
        (RuleOperator.AGGREGATE_MEAN, (2.0, 4.0, 6.0), {}, 4.0),
        (
            RuleOperator.WEIGHTED_SUM,
            (2.0, 8.0),
            {"weights": {"input-0": 0.25, "input-1": 0.75}},
            6.5,
        ),
    ],
)
def test_arithmetic_and_aggregation_operators(
    operator: RuleOperator,
    values: tuple[float, ...],
    parameters: dict[str, object],
    expected: float,
) -> None:
    observations = {
        f"input-{index}": _observation(f"input-{index}", value, unit="kW")
        for index, value in enumerate(values)
    }
    output_unit = {
        RuleOperator.MULTIPLY: "kW ** 2",
        RuleOperator.DIVIDE: None,
        RuleOperator.RATIO: None,
    }.get(operator, "kW")

    result = ScientificRuleEngine().execute(
        _rule(
            operator,
            *observations,
            output_unit=output_unit,
            parameters=parameters,
        ),
        observations,
        output_observation_id="result",
    )

    assert result.output_observation is not None
    assert result.output_observation.value == pytest.approx(expected)
    assert result.derivation is not None
    assert result.derivation.input_observation_ids == tuple(observations)


def test_false_condition_does_not_apply_rule() -> None:
    observation = _observation("source", 3)
    rule = _rule(
        RuleOperator.TYPE_CONVERSION,
        "source",
        parameters={"target_type": "number"},
        condition={"input_path": "entity_type", "operator": "equals", "value": "sensor"},
    )

    result = ScientificRuleEngine().execute(
        rule,
        {"source": observation},
        output_observation_id="result",
        context={"entity_type": "dataset"},
    )

    assert result.applied is False
    assert result.output_observation is None
    assert result.warnings == ("Rule condition did not apply.",)


def test_missing_dependency_is_explicit_and_produces_no_observation() -> None:
    result = ScientificRuleEngine().execute(
        _rule(RuleOperator.ADD, "left", "right", output_unit="m"),
        {"left": _observation("left", 1, unit="m")},
        output_observation_id="result",
    )

    assert result.applied is False
    assert result.missing_dependency_ids == ("right",)
    assert result.output_observation is None


def test_incompatible_units_and_division_by_zero_are_rejected() -> None:
    engine = ScientificRuleEngine()
    incompatible = {
        "power": _observation("power", 3, unit="kW"),
        "mass": _observation("mass", 4, unit="kg"),
    }
    with pytest.raises(RuleExecutionError, match="dimensional"):
        engine.execute(
            _rule(RuleOperator.ADD, "power", "mass", output_unit="kW"),
            incompatible,
            output_observation_id="result",
        )

    with pytest.raises(RuleExecutionError, match="zero"):
        engine.execute(
            _rule(RuleOperator.DIVIDE, "power", "zero"),
            {
                "power": incompatible["power"],
                "zero": _observation("zero", 0, unit="kW"),
            },
            output_observation_id="result",
        )


def test_arbitrary_generated_expression_is_not_part_of_rule_contract() -> None:
    with pytest.raises(ValidationError):
        DeclarativeRule.model_validate(
            {
                "rule_id": "unsafe",
                "version": "1.0.0",
                "operator": "python_eval",
                "input_observation_ids": ["source"],
                "output_attribute_id": "value",
                "parameters": {"expression": "__import__('os').system('whoami')"},
            }
        )
