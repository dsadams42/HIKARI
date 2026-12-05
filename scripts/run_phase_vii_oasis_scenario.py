"""Check the catalog's hypothetical hotel formula with HIKARI's standard rule engine."""

from __future__ import annotations

import argparse
import json
from math import isfinite
from pathlib import Path

from run_phase_vi_adaptation import write_summary

from hikari.evidence.models import Observation
from hikari.transformations.engine import ScientificRuleEngine
from hikari.transformations.models import DeclarativeRule, RuleOperator

_ASSUMPTIONS = {
    "guestsPerRoom": ("scenario_guestsPerRoom", "person/room"),
    "percentOccupancy": ("scenario_percentOccupancy", None),
    "empPerRoom": ("scenario_empPerRoom", "person/room"),
    "percentEmpNight": ("scenario_percentEmpNight", None),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--observation-drafts", type=Path, required=True)
    parser.add_argument("--room-observation-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(args.cases.read_bytes())
    case = next(item for item in cases if item["task"]["task_id"] == args.case_id)
    drafts = json.loads(args.observation_drafts.read_bytes())
    row = next(item for item in drafts["observations"]
               if item["observation"]["observation_id"] == args.room_observation_id)
    measured = Observation.model_validate(row["observation"])
    if type(measured.value) is not int or measured.value < 0 or not row["evidence"]:
        raise ValueError("Supply a nonnegative integral source-backed room observation.")
    if measured.unit not in {"room", "rooms"}:
        raise ValueError("The staged scientific input must carry room units.")
    parameters = case["task"]["parameters"]
    missing = tuple(name for name, (parameter, _) in _ASSUMPTIONS.items() if parameter not in parameters)
    result = {
        "task_id": args.case_id, "formula_id": "207283", "interpretation": "operator_wired_hypothetical_tool_check",
        "room_observation_id": measured.observation_id, "source_field_evidence": row["evidence"],
        "room_observation_authority": row["review_status"], "review_authority": "pending",
        "missing_scenario_arguments": missing, "estimate": None,
    }
    if missing:
        result["state"] = "abstained"
    else:
        if parameters.get("scenario_authority") != "developer_supplied_conditional_test_only":
            raise ValueError("This check requires a separately declared hypothetical scenario.")
        observations = {"TotalNumberRooms": measured}
        for name, (parameter, unit) in _ASSUMPTIONS.items():
            value = parameters[parameter]
            if type(value) not in {int, float} or not isfinite(value) or value < 0 or (unit is None and value > 1):
                raise ValueError(f"Invalid scenario value for {name}.")
            observations[name] = Observation(
                observation_id=name, entity_id=measured.entity_id, attribute_id=name, value=value, unit=unit,
                extensions={"authority": parameters["scenario_authority"], "parameter": parameter},
            )
        engine = ScientificRuleEngine()
        derivations = []
        for field, operator, arguments in (
            ("scenario-guests", RuleOperator.MULTIPLY, ("TotalNumberRooms", "guestsPerRoom", "percentOccupancy")),
            ("scenario-night-staff", RuleOperator.MULTIPLY,
             ("TotalNumberRooms", "empPerRoom", "percentOccupancy", "percentEmpNight")),
            ("scenario-night-persons", RuleOperator.ADD, ("scenario-guests", "scenario-night-staff")),
        ):
            selected = [observations[argument] for argument in arguments]
            rule = DeclarativeRule(
                rule_id=field, version="1.0.0", operator=operator,
                input_observation_ids=tuple(item.observation_id for item in selected),
                output_attribute_id=field, output_unit="person",
                assumptions=("Hypothetical scoped scenario. Do not infer actual occupancy from this value.",),
            )
            applied = engine.execute(
                rule, {item.observation_id: item for item in selected}, output_observation_id=field,
            )
            if applied.output_observation is None or applied.derivation is None:
                raise ValueError(f"Scenario step did not produce an evidenced result: {field}.")
            observations[field] = applied.output_observation
            derivations.append(applied.derivation.model_dump(mode="json"))
        result.update(
            state="conditional_draft", scenario_id=parameters["scenario_id"],
            scenario_arguments={name: observations[name].model_dump(mode="json") for name in _ASSUMPTIONS},
            estimate=observations["scenario-night-persons"].model_dump(mode="json"),
            derivations=derivations,
        )
    write_summary(args.output, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
